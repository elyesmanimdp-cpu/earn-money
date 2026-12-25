"""Earn Money (EM) - envoi de la lettre de clôture par e-mail (Brevo d'abord, puis Mailjet si Brevo échoue).

Chaque jour de bourse, juste après l'ajout des cours de clôture, envoie à chaque abonné (lettre de clôture demandée, accès actif)
le résumé de la dernière séance et l'état de son portefeuille fictif.

Secrets GitHub lus dans l'environnement :
  BREVO_API_KEY (ou, à défaut, MJ_APIKEY_PUBLIC et MJ_APIKEY_PRIVATE), SUPABASE_SECRET_KEY,
  MAIL_FROM et ADMIN_EMAIL sont facultatifs : par défaut, l'adresse du compte administrateur.
Usage : python scripts/lettre.py [--test]   (--test : envoi uniquement à l'administrateur)
"""
import base64, datetime as dt, html, json, os, sys, time, urllib.error, urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SB_URL = 'https://ddlpozknvfrmnzvoloqv.supabase.co'
SITE = 'https://earnmoney.tn/'
SENDER_NAME = 'Earn Money'
CAPITAL = 40000.0
INDICES = {'TUNINDEX', 'TUNINDEX 20'}
UA = 'EarnMoney-lettre/1.0 (+https://github.com/elyesmanimdp-cpu/earn-money)'


def scf(v):
    v = round(float(v), 1)
    t = ('%g' % abs(v)).replace('.', ',')
    return ('+' if v > 0 else '−' if v < 0 else '') + t


def env(k):
    v = os.environ.get(k, '').strip()
    if not v:
        raise SystemExit(f'Secret {k} manquant dans GitHub (Settings > Secrets and variables > Actions).')
    return v


NB = '\u00a0'  # espace insecable : un nombre ne se coupe jamais en deux


def fr(x, d=3):
    return f'{x:,.{d}f}'.replace(',', NB).replace('.', ',')


def pct(x):
    return ('+' if x >= 0 else '') + fr(100 * x, 2) + NB + '%'


def color(x):
    return '#0a7a3e' if x > 0 else '#c0392b' if x < 0 else '#555'


def accounts():
    key = env('SUPABASE_SECRET_KEY')
    req = urllib.request.Request(SB_URL + '/rest/v1/accounts?select=email,data',
                                 headers={'apikey': key, 'Accept': 'application/json', 'User-Agent': UA})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        raise SystemExit(f'Supabase a refusé la lecture des comptes (HTTP {e.code}) : ' + e.read().decode(errors='replace')[:400])


def market(raw):
    D, st = raw['dates'], raw['stocks']
    i = len(D) - 1
    rows = []
    for n, s in st.items():
        if n in INDICES:
            continue
        c, p, v = s['c'][i], s['c'][i - 1], s['v'][i]
        if c is None or p in (None, 0):
            continue
        rows.append({'n': n, 'c': c, 'ch': c / p - 1, 'v': v or 0, 'cap': (v or 0) * c})
    traded = [r for r in rows if r['v'] > 0]
    ti = st['TUNINDEX']['c']
    return {
        'date': D[i], 'i': i, 'idx': ti[i], 'idxch': ti[i] / ti[i - 1] - 1,
        'up': sum(1 for r in traded if r['ch'] > 0), 'down': sum(1 for r in traded if r['ch'] < 0),
        'cap': sum(r['cap'] for r in traded),
        'top': sorted(traded, key=lambda r: -r['ch'])[:5],
        'flop': sorted(traded, key=lambda r: r['ch'])[:5],
    }


def portfolio(a, raw, i):
    st = raw['stocks']
    pos = {}
    for t in a.get('tx', []) or []:
        p = pos.setdefault(t.get('n'), {'q': 0, 'cost': 0.0})
        q, px = t.get('q') or 0, t.get('p') or 0
        if t.get('s') == 'A':
            p['cost'] += q * px + (t.get('f') or 0)
            p['q'] += q
        else:
            pru = p['cost'] / p['q'] if p['q'] else 0
            p['cost'] -= pru * q
            p['q'] -= q
    lines = []
    for n, p in pos.items():
        if p['q'] <= 0 or n not in st:
            continue
        c = st[n]['c'][i]
        if c is None:
            continue
        prev = st[n]['c'][i - 1] or c
        val = p['q'] * c
        lines.append({'n': n, 'c': c, 'day': c / prev - 1 if prev else 0, 'val': val, 'pv': val - p['cost']})
    inv = sum(l['val'] for l in lines)
    cash = float(a.get('cash') if a.get('cash') is not None else CAPITAL)
    tot = inv + cash
    cap = float(a.get('capital') or CAPITAL)
    return {'lines': sorted(lines, key=lambda l: -l['val']), 'inv': inv, 'cash': cash, 'tot': tot, 'tx': a.get('tx', []) or [],
            'perf': tot / cap - 1 if cap else 0, 'gain': tot - cap}


def prenom(a):
    """Prénom pour saluer (« Bonjour Elyes »), jamais le nom de famille : champ Prénom, sinon le premier mot
    de l'ancien nom complet qui n'est ni le champ Nom ni un mot en MAJUSCULES (« MANI Elyes » -> « Elyes »)."""
    nom = (a.get('nom') or '').strip().lower()
    caps = lambda w: len(w) > 1 and w == w.upper() and any(c.isalpha() for c in w)
    p = (a.get('prenom') or '').strip()
    if p and p.lower() != nom:
        return ' '.join(w for w in p.split() if not caps(w)) or p
    mots = [w for w in (a.get('name') or '').split() if w.lower() != nom]
    return next((w for w in mots if not caps(w)), mots[0] if mots else '')


def signaux(date):
    """Lecture technique du jour calculée par scripts/signaux.js (même code que la page Analyse)."""
    f = os.path.join(ROOT, 'signaux.json')
    try:
        s = json.load(open(f, encoding='utf-8'))
        return s['rows'] if s.get('date') == date else {}
    except Exception:
        return {}


RAS = 0.10  # retenue à la source sur les dividendes


def alertes(pf, sig, raw, date):
    """Bloc « Vos alertes du jour » : dividende détaché, titres à vendre, opportunités d'achat."""
    held = {l['n'] for l in pf['lines']}
    li = lambda icone, txt, sous='': (f'<tr><td style="padding:7px 8px;border-bottom:1px solid #eee;width:26px;vertical-align:top;font-size:16px">{icone}</td>'
                                       f'<td style="padding:7px 8px;border-bottom:1px solid #eee;font-size:14px">{txt}'
                                       + (f'<br><span style="font-size:12px;color:#333333">{html.escape(sous)}</span>' if sous else '') + '</td></tr>')
    rows = []
    for n, evs in (raw.get('divh') or {}).items():
        for e in evs:
            if e.get('d') != date or e.get('m') is None:
                continue
            q = sum((t.get('q') or 0) * (1 if t.get('s') == 'A' else -1) for t in pf['tx'] if t.get('n') == n and (t.get('d') or '') < date)
            if q > 0:
                b = q * e['m']
                rows.append(li('💰', f'<b>{html.escape(n)}</b> : dividende de {fr(e["m"])}&nbsp;DT par action détaché aujourd\'hui sur vos {fr(q, 0)} titres, '
                                   f'soit <b style="color:#0a7a3e">{fr(b * (1 - RAS))}&nbsp;DT net</b> (retenue à la source 10&nbsp;%), crédités sur vos liquidités à votre prochaine connexion.'))
    vente = sorted((n for n in held if (sig.get(n) or {}).get('concl') == 'Vente'), key=lambda n: sig[n]['score'])
    if vente:
        rows.append('<tr><td colspan="2" style="padding:10px 8px 2px;font-size:12px;font-weight:bold;color:#3a3a3a">À VENDRE DANS VOTRE PORTEFEUILLE</td></tr>')
    for n in vente:
        rows.append(li('<span style="color:#c0392b">▼</span>', f'<b>{html.escape(n)}</b> · Vente · <span style="white-space:nowrap">score {scf(sig[n]["score"])}</span> · <span style="white-space:nowrap">{fr(sig[n]["c"])}&nbsp;DT</span>'))
    achat = sorted((n for n, x in sig.items() if n not in held and x.get('concl') in ('Achat', 'Achat prudent')), key=lambda n: -sig[n]['score'])[:5]
    if achat:
        rows.append('<tr><td colspan="2" style="padding:10px 8px 2px;font-size:12px;font-weight:bold;color:#3a3a3a">OPPORTUNITÉS D\'ACHAT</td></tr>')
    for n in achat:
        rows.append(li('<span style="color:#0a7a3e">▲</span>', f'<b>{html.escape(n)}</b> · {sig[n]["concl"]} · <span style="white-space:nowrap">score {scf(sig[n]["score"])}</span> · <span style="white-space:nowrap">{fr(sig[n]["c"])}&nbsp;DT</span>'))
    if not sig and not rows:
        return ''
    corps = (f'<table style="width:100%;border-collapse:collapse">{"".join(rows)}</table>' if rows
             else '<p style="color:#222222;margin:0">Aucune alerte aujourd\'hui : rien à vendre dans votre portefeuille et pas de nouvelle opportunité d\'achat.</p>')
    return f'<h3 style="margin:18px 0 6px">🔔 Vos alertes du jour</h3>{corps}<p style="font-size:12px;color:#3a3a3a;margin:4px 0 0">D\'après la lecture technique de la page Analyse. Simulateur pédagogique, pas un conseil en investissement.</p>'


def tr(cells):
    return '<tr>' + ''.join(f'<td style="padding:6px 8px;border-bottom:1px solid #eee;{s}">{v}</td>' for v, s in cells) + '</tr>'


def letter(name, m, pf, al='', pro=False):
    d = dt.date.fromisoformat(m['date'])
    jours = ['lundi', 'mardi', 'mercredi', 'jeudi', 'vendredi', 'samedi', 'dimanche']
    mois = ['janvier', 'février', 'mars', 'avril', 'mai', 'juin', 'juillet', 'août', 'septembre', 'octobre', 'novembre', 'décembre']
    ds = f'{jours[d.weekday()]} {d.day} {mois[d.month - 1]} {d.year}'
    R = 'text-align:right'
    mv = lambda rows: ''.join(tr([(html.escape(r['n']), ''), (fr(r['c']), R + ';white-space:nowrap'), (pct(r['ch']), f'{R};white-space:nowrap;color:{color(r["ch"])}')]) for r in rows)
    if pf['lines']:
        NW = 'text-align:right;white-space:nowrap;vertical-align:top'
        pfh = ('<table style="width:100%;border-collapse:collapse;font-size:14px;table-layout:fixed">'
               '<colgroup><col style="width:48%"><col style="width:26%"><col style="width:26%"></colgroup>'
               + tr([('<b>Valeur</b>', ''), ('<b>Montant</b><br><span style="font-size:11px;color:#3a3a3a">(DT)</span>', NW), ('<b>+/\u2011' + NB + 'value</b><br><span style="font-size:11px;color:#3a3a3a">(DT)</span>', NW)])
               + ''.join(tr([(f'<b>{html.escape(l["n"])}</b><br><span style="font-size:12px;color:#333333;white-space:nowrap">cours {fr(l["c"])} · <span style="color:{color(l["day"])}">{pct(l["day"])}</span></span>', ''),
                             (fr(l['val'], 0), NW),
                             (('+' if l['pv'] >= 0 else '') + fr(l['pv'], 0), f'{NW};color:{color(l["pv"])}')])
                         for l in pf['lines'])
               + '</table><p style="font-size:12px;color:#3a3a3a;margin:4px 0 0">Montant et +/- value arrondis au dinar.</p>')
    else:
        pfh = '<p style="color:#222222">Aucune position pour le moment. Rendez-vous dans l\'onglet Marché pour passer votre premier ordre.</p>'
    if pro:  # abonnés Pro : en-tête doré
        entete = ('<div style="background:#d4a017;background-image:linear-gradient(135deg,#f9e27a,#d4a017 55%,#b8860b);color:#4a3300;padding:16px 20px;border-radius:10px 10px 0 0">'
                  '<b style="font-size:20px">EM</b><span style="display:inline-block;margin:0 8px 0 6px;padding:1px 8px;border-radius:6px;font-size:11px;font-weight:800;letter-spacing:.08em;background:#4a3300;color:#f9e27a;vertical-align:3px">PRO</span><b style="font-size:20px">· Earn Money</b>'
                  f'<br><span style="opacity:1;font-weight:bold">Lettre de clôture · séance du {ds}</span></div>')
    else:
        entete = f'<div style="background:#0f4c3a;color:#fff;padding:16px 20px;border-radius:10px 10px 0 0"><b style="font-size:20px">EM · Earn Money</b><br><span style="opacity:1;font-weight:bold">Lettre de clôture · séance du {ds}</span></div>'
    return f'''<div style="font-family:Arial,Helvetica,sans-serif;max-width:640px;margin:auto;color:#000000">
{entete}
<div style="border:1px solid #e5e5e5;border-top:0;padding:18px 20px;border-radius:0 0 10px 10px">
<p>Bonjour {html.escape(name)},</p>
<p>Le <b>TUNINDEX</b> a clôturé à <b>{fr(m['idx'], 2)}</b> points (<span style="color:{color(m['idxch'])}"><b>{pct(m['idxch'])}</b></span>).
{m['up']} valeurs en hausse, {m['down']} en baisse, {fr(m['cap'], 0)}&nbsp;DT échangés.</p>
<h3 style="margin:18px 0 6px">Votre portefeuille fictif</h3>
<p style="margin:0 0 8px">Valeur totale <b style="white-space:nowrap">{fr(pf['tot'])}&nbsp;DT</b><br>Titres <span style="white-space:nowrap">{fr(pf['inv'])}&nbsp;DT</span> · liquidités <span style="white-space:nowrap">{fr(pf['cash'])}&nbsp;DT</span><br>
Performance depuis le départ : <b style="color:{color(pf['perf'])}">{pct(pf['perf'])}</b> <span style="white-space:nowrap">({'+' if pf['gain'] >= 0 else ''}{fr(pf['gain'], 0)}&nbsp;DT)</span></p>
{pfh}
<h3 style="margin:18px 0 6px">Plus fortes hausses</h3><table style="width:100%;border-collapse:collapse;font-size:14px">{mv(m['top'])}</table>
<h3 style="margin:18px 0 6px">Plus fortes baisses</h3><table style="width:100%;border-collapse:collapse;font-size:14px">{mv(m['flop'])}</table>
{al}
<p style="margin-top:20px"><a href="{SITE}" style="background:#0f4c3a;color:#fff;padding:10px 16px;border-radius:8px;text-decoration:none">Ouvrir Earn Money</a></p>
<p style="font-size:12px;color:#3a3a3a;margin-top:20px">Simulateur de formation : portefeuille fictif, aucun conseil en investissement. Vous recevez cette lettre parce que vous l'avez demandée dans « Mon compte » ; décochez la case pour ne plus la recevoir.</p>
</div></div>'''


def _brevo(messages):
    """Brevo (clé BREVO_API_KEY). Renvoie (nombre envoyé, messages non envoyés, erreur)."""
    key = os.environ['BREVO_API_KEY'].strip()
    ok, rest, err = 0, [], ''
    for msg in messages:
        to = [{'email': t['Email'], **({'name': t['Name']} if t.get('Name') else {})} for t in msg['To']]
        body = json.dumps({'sender': {'email': msg['From']['Email'], 'name': msg['From'].get('Name', SENDER_NAME)},
                           'to': to, 'subject': msg['Subject'], 'htmlContent': msg['HTMLPart']}).encode()
        req = urllib.request.Request('https://api.brevo.com/v3/smtp/email', data=body,
                                     headers={'api-key': key, 'Content-Type': 'application/json', 'Accept': 'application/json', 'User-Agent': UA})
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                r.read()
            ok += 1
        except urllib.error.HTTPError as e:
            rest.append(msg); err = e.read().decode()[:300]
        except Exception as e:  # réseau, délai dépassé...
            rest.append(msg); err = str(e)[:300]
    return ok, rest, err


def _mailjet(messages):
    """Mailjet (clés MJ_APIKEY_PUBLIC / MJ_APIKEY_PRIVATE). Renvoie (nombre envoyé, messages non envoyés, erreur)."""
    auth = base64.b64encode(f"{os.environ['MJ_APIKEY_PUBLIC'].strip()}:{os.environ['MJ_APIKEY_PRIVATE'].strip()}".encode()).decode()
    ok, rest, err = 0, [], ''
    for k in range(0, len(messages), 50):
        lot = messages[k:k + 50]
        body = json.dumps({'Messages': lot}).encode()
        req = urllib.request.Request('https://api.mailjet.com/v3.1/send', data=body,
                                     headers={'Authorization': 'Basic ' + auth, 'Content-Type': 'application/json', 'User-Agent': UA})
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                res = json.loads(r.read().decode())
        except urllib.error.HTTPError as e:
            rest += lot; err = e.read().decode()[:300]; continue
        except Exception as e:
            rest += lot; err = str(e)[:300]; continue
        sts = res.get('Messages', [])
        for i, msg in enumerate(lot):
            if i < len(sts) and sts[i].get('Status') == 'success':
                ok += 1
            else:
                rest.append(msg); err = err or 'statut non « success »'
    return ok, rest, err


def _smtp(messages):
    """Boîte e-mail du domaine (OVH par défaut), secrets SMTP_USER / SMTP_PASSWORD [/ SMTP_HOST]. Renvoie (envoyés, non envoyés, erreur)."""
    import smtplib, ssl
    from email.message import EmailMessage
    user = os.environ['SMTP_USER'].strip()
    pwd = os.environ['SMTP_PASSWORD'].strip()
    host = (os.environ.get('SMTP_HOST') or 'ssl0.ovh.net').strip()
    ok, rest, err = 0, [], ''
    try:
        srv = smtplib.SMTP_SSL(host, 465, timeout=60, context=ssl.create_default_context())
        srv.login(user, pwd)
    except Exception as e:
        return 0, list(messages), str(e)[:300]
    with srv:
        for msg in messages:
            try:
                m = EmailMessage()
                m['From'] = f"{msg['From'].get('Name', SENDER_NAME)} <{user}>"
                m['To'] = ', '.join(t['Email'] for t in msg['To'])
                m['Subject'] = msg['Subject']
                m.set_content('Ce message est au format HTML.')
                m.add_alternative(msg['HTMLPart'], subtype='html')
                srv.send_message(m)
                ok += 1
                time.sleep(1.5)  # reste sous la limite d'envoi par heure
            except Exception as e:
                rest.append(msg); err = str(e)[:300]
    return ok, rest, err


def send(messages):
    """Envoie par Brevo d'abord ; ce que Brevo n'a pas pu envoyer repart par Mailjet (chaque service n'est utilisé que si ses clés existent)."""
    fournisseurs = []
    if os.environ.get('BREVO_API_KEY', '').strip():
        fournisseurs.append(('Brevo', _brevo))
    if os.environ.get('MJ_APIKEY_PUBLIC', '').strip() and os.environ.get('MJ_APIKEY_PRIVATE', '').strip():
        fournisseurs.append(('Mailjet', _mailjet))
    if os.environ.get('SMTP_USER', '').strip() and os.environ.get('SMTP_PASSWORD', '').strip():
        fournisseurs.insert(0, ('Boîte du domaine', _smtp))
    if not fournisseurs:
        raise SystemExit('Aucun service d\'e-mail configuré : secret BREVO_API_KEY (ou MJ_APIKEY_PUBLIC et MJ_APIKEY_PRIVATE) manquant dans GitHub (Settings > Secrets and variables > Actions).')
    reste, erreurs = list(messages), []
    for nom, fn in fournisseurs:
        ok, reste, err = fn(reste)
        print(f'  {nom} : {ok} envoyé(s)' + (f', {len(reste)} échec(s)' if reste else ''))
        if err and reste:
            erreurs.append(f'{nom} : {err}')
        if not reste:
            return
    raise SystemExit(f"{len(reste)} message(s) non envoyé(s) : " + ' | '.join(erreurs))


def main():
    test = '--test' in sys.argv
    # --seul ADRESSE [--ancien ADRESSE] : renvoi a un seul client (compte trouve sous l'une ou l'autre adresse)
    seul = sys.argv[sys.argv.index('--seul') + 1].strip().lower() if '--seul' in sys.argv else ''
    ancien = sys.argv[sys.argv.index('--ancien') + 1].strip().lower() if '--ancien' in sys.argv else ''
    accs = accounts()
    admin = (os.environ.get('ADMIN_EMAIL') or next((r['email'] for r in accs if (r.get('data') or {}).get('role') == 'admin'), '')).strip().lower()
    if not admin:
        raise SystemExit("Aucun compte administrateur trouvé dans la base.")
    sender = {'Email': (os.environ.get('MAIL_FROM') or admin).strip(), 'Name': SENDER_NAME}
    raw = json.load(open(os.path.join(ROOT, 'data', 'raw.json'), encoding='utf-8'))
    m = market(raw)
    today = (dt.datetime.now(dt.timezone.utc).replace(tzinfo=None) + dt.timedelta(hours=1)).date()
    age = (today - dt.date.fromisoformat(m['date'])).days
    if not test and age > 4:
        raise SystemExit(f"Dernière séance enregistrée : {m['date']} ({age} jours). Cours pas à jour : lettre non envoyée.")
    now = dt.datetime.now(dt.timezone.utc).replace(tzinfo=None).isoformat()
    sig = signaux(m['date'])
    print('Signaux techniques :', len(sig), 'valeurs' if sig else '(absents : lettre sans alertes techniques)')
    msgs = []
    for r in accs:
        em, a = (r.get('email') or '').lower(), r.get('data') or {}
        is_admin = em == admin
        if seul:
            if em not in (seul, ancien):
                continue
            em = seul
        elif test and not is_admin:
            continue
        if not test and not seul and not is_admin:
            if not a.get('newsletter') or a.get('blocked'):
                continue
            if (a.get('expires') or '') < now:
                continue
        name = prenom(a) or 'cher client'
        msgs.append({'From': sender, 'To': [{'Email': em, 'Name': name}],
                     'Subject': f"Earn Money · Lettre de clôture du {dt.date.fromisoformat(m['date']).strftime('%d/%m/%Y')}" + (' (test)' if test else ''),
                     'HTMLPart': (lambda pf: letter(name, m, pf, alertes(pf, sig, raw, m['date']), a.get('role') == 'admin' or a.get('plan') == 'pro'))(portfolio(a, raw, m['i']))})
    if seul:
        msgs = msgs[:1]
    print(len(msgs), 'lettre(s) à envoyer, séance du', m['date'])
    if msgs:
        send(msgs)
    # Première séance d'un nouveau mois : relevé mensuel du mois écoulé, dans un e-mail séparé, aux mêmes destinataires
    D = raw['dates']
    if not test and not seul and msgs and len(D) > 1 and D[-1][:7] != D[-2][:7]:
        import releve
        dest = [x['To'][0]['Email'] for x in msgs]
        rel = releve.messages(accs, raw, D[-2][:7], sender, dest)
        print(len(rel), 'relevé(s) mensuel(s) de', releve.mois_nom(D[-2][:7]), 'à envoyer')
        if rel:
            send(rel)


if __name__ == '__main__':
    main()
