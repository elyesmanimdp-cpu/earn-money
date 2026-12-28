"""Earn Money (EM) - notifications sur le téléphone (Web Push : navigateur et appli Android).

Cinq notifications, chacune activable ou non par le client dans Mon compte (champ notif du compte, tout activé par défaut) :
  lettre   la clôture du jour : TUNINDEX et résultat du portefeuille ;
  alertes  les alertes du score : titres à vendre dans le portefeuille, meilleures opportunités d'achat ;
  div      un dividende détaché sur une action détenue ;
  var      une forte variation (5 % ou plus) d'une action détenue ;
  abo      la fin prochaine de l'essai ou de l'abonnement (3 jours avant, une seule fois par date de fin).
Une notification d'un type donné part au plus une fois par client et par référence (table push_log).

La paire de clés d'envoi (VAPID) est créée au premier passage : la clé privée reste dans la table push_cles
(lisible seulement avec la clé secrète du serveur), la clé publique va dans settings (clé push_pub) pour l'application.

Secret GitHub : SUPABASE_SECRET_KEY.   Paquets : pywebpush (installé par le workflow).
Usage : python scripts/push.py --init    crée les clés si elles n'existent pas encore
        python scripts/push.py --soir    après la mise à jour des cours (lettre, alertes, dividendes, variations, fin d'accès)
        python scripts/push.py --abo     fin d'accès seulement (passage quotidien, week-end compris)
        python scripts/push.py --test    notification d'essai aux appareils de l'administrateur
"""
import base64, datetime as dt, json, os, sys, urllib.error, urllib.parse, urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lettre as L

SB = L.SB_URL + '/rest/v1/'
CONTACT = 'mailto:contact@earnmoney.tn'
SEUIL_VAR = 0.05
ABO_JOURS = 3.5


def req(method, path, body=None, prefer=None):
    h = {'apikey': L.env('SUPABASE_SECRET_KEY'), 'Accept': 'application/json', 'User-Agent': L.UA}
    if body is not None:
        h['Content-Type'] = 'application/json'
    if prefer:
        h['Prefer'] = prefer
    r = urllib.request.Request(SB + path, data=None if body is None else json.dumps(body).encode(), method=method, headers=h)
    try:
        with urllib.request.urlopen(r, timeout=60) as x:
            t = x.read().decode()
            return json.loads(t) if t.strip() else None
    except urllib.error.HTTPError as e:
        raise SystemExit(f'Supabase a refusé {method} {path.split("?")[0]} (HTTP {e.code}) : ' + e.read().decode(errors='replace')[:400])


def b64u(b):
    return base64.urlsafe_b64encode(b).decode().rstrip('=')


def cles():
    """Clé privée PEM (créée au premier appel) ; publie la clé publique dans settings."""
    rows = req('GET', 'push_cles?select=prive,public&id=eq.1')
    if rows:
        k = rows[0]
    else:
        from cryptography.hazmat.primitives import serialization as S
        from cryptography.hazmat.primitives.asymmetric import ec
        p = ec.generate_private_key(ec.SECP256R1())
        k = {'id': 1,
             'prive': p.private_bytes(S.Encoding.PEM, S.PrivateFormat.PKCS8, S.NoEncryption()).decode(),
             'public': b64u(p.public_key().public_bytes(S.Encoding.X962, S.PublicFormat.UncompressedPoint))}
        req('POST', 'push_cles', k, 'resolution=ignore-duplicates,return=minimal')
        k = req('GET', 'push_cles?select=prive,public&id=eq.1')[0]   # en cas de création simultanée, la première gagne
        print('Clés d\'envoi créées.')
    cur = req('GET', 'settings?select=value&key=eq.push_pub')
    if not cur or cur[0].get('value') != k['public']:
        req('POST', 'settings', {'key': 'push_pub', 'value': k['public']}, 'resolution=merge-duplicates,return=minimal')
        print('Clé publique publiée pour l\'application.')
    return k['prive']


class Envoi:
    def __init__(self, pem):
        from py_vapid import Vapid
        self.v = Vapid.from_pem(pem.encode())
        self.ok = self.ko = self.morts = 0

    def __call__(self, sub, titre, corps, url, tag):
        from pywebpush import webpush, WebPushException
        data = json.dumps({'title': titre, 'body': corps, 'url': url, 'tag': tag}, ensure_ascii=False)
        try:
            webpush({'endpoint': sub['endpoint'], 'keys': {'p256dh': sub['p256dh'], 'auth': sub['auth']}}, data=data,
                    vapid_private_key=self.v, vapid_claims={'sub': CONTACT}, ttl=12 * 3600, timeout=20)
            self.ok += 1
        except WebPushException as e:
            code = getattr(e.response, 'status_code', 0)
            if code in (404, 410):   # appareil désabonné ou appli désinstallée : on oublie cet abonnement
                req('DELETE', 'push_subs?endpoint=eq.' + urllib.parse.quote(sub['endpoint'], safe=''))
                self.morts += 1
            else:
                self.ko += 1
                print('Échec d\'envoi', code, str(e)[:200])
        except Exception as e:
            self.ko += 1
            print('Échec d\'envoi', str(e)[:200])


def deja(log, em, kind, ref):
    return (em, kind, ref) in log


def noter(log, em, kind, ref):
    log.add((em, kind, ref))
    req('POST', 'push_log', {'email': em, 'kind': kind, 'ref': ref}, 'resolution=ignore-duplicates,return=minimal')


def fin_acces(a, now):
    """(référence, texte) si l'accès se termine dans les 3,5 prochains jours, sinon None."""
    e = a.get('expires') or ''
    if not e or a.get('role') == 'admin':
        return None
    try:
        fin = dt.datetime.fromisoformat(e.replace('Z', '+00:00')).astimezone(dt.timezone.utc).replace(tzinfo=None)
    except ValueError:
        return None
    reste = (fin - now).total_seconds() / 86400
    if not 0 < reste <= ABO_JOURS:
        return None
    quoi = 'Votre essai Pro' if a.get('trialPro') else 'Votre abonnement ' + ('Pro' if a.get('plan') == 'pro' else 'Standard')
    j = max(1, round(reste))
    jour = (fin + dt.timedelta(hours=1)).strftime('%d/%m/%Y')
    return e[:10], f'{quoi} se termine le {jour} (dans {j} jour{"s" if j > 1 else ""}). Renouvelez-le pour garder vos alertes et votre portefeuille.'


def pc(x, d=1):
    return ('+' if x > 0 else '−' if x < 0 else '') + L.fr(abs(100 * x), d) + L.NB + '%'


def main():
    mode = next((m for m in ('--init', '--soir', '--abo', '--test') if m in sys.argv), '--soir')
    pem = cles()
    if mode == '--init':
        return
    subs = req('GET', 'push_subs?select=endpoint,user_id,p256dh,auth')
    print(len(subs), 'appareil(s) abonné(s) aux notifications')
    if not subs:
        return
    par_user = {}
    for s in subs:
        par_user.setdefault(s['user_id'], []).append(s)
    accs = req('GET', 'accounts?select=email,user_id,data')
    envoi = Envoi(pem)
    now = dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)
    nowiso = now.isoformat()

    if mode == '--test':
        for r in accs:
            if (r.get('data') or {}).get('role') == 'admin':
                for s in par_user.get(r.get('user_id'), []):
                    envoi(s, 'Earn Money · essai', 'Les notifications fonctionnent sur cet appareil.', '#compte', 'essai')
        print(envoi.ok, 'envoyée(s),', envoi.ko, 'échec(s),', envoi.morts, 'appareil(s) retiré(s)')
        return

    log = {(x['email'], x['kind'], x['ref']) for x in req('GET', 'push_log?select=email,kind,ref&t=gte.' + (now - dt.timedelta(days=40)).strftime('%Y-%m-%d'))}
    soir = mode == '--soir'
    if soir:
        raw = json.load(open(os.path.join(L.ROOT, 'data', 'raw.json'), encoding='utf-8'))
        m = L.market(raw)
        date = m['date']
        age = ((now + dt.timedelta(hours=1)).date() - dt.date.fromisoformat(date)).days
        if age > 4:
            print(f'Dernière séance {date} ({age} jours) : pas de notification de séance.')
            soir = False
        else:
            sig = L.signaux(date)
            jj = dt.date.fromisoformat(date).strftime('%d/%m')

    for r in accs:
        a, em = r.get('data') or {}, (r.get('email') or '').lower()
        appareils = par_user.get(r.get('user_id'))
        if not appareils or a.get('blocked') or a.get('enAttente'):
            continue
        pref = a.get('notif') or {}
        on = lambda k: pref.get(k, True) is not False
        actif = a.get('role') == 'admin' or (a.get('expires') or '') >= nowiso
        envois = []

        f = fin_acces(a, now) if on('abo') else None
        if f and not deja(log, em, 'abo', f[0]):
            envois.append(('abo', f[0], 'Earn Money · fin d\'accès proche', f[1], '#abonnements'))

        if soir and actif:
            pf = L.portfolio(a, raw, m['i'])
            if on('lettre') and not deja(log, em, 'lettre', date):
                jour = sum(l['val'] - l['val'] / (1 + l['day']) for l in pf['lines'] if l['day'] > -1)
                base = pf['tot'] - jour
                corps = f"Votre portefeuille : {L.fr(pf['tot'])} DT, {pc(pf['perf'], 2)} depuis le début"
                if pf['lines'] and base:
                    corps += f", {pc(jour / base, 2)} aujourd'hui"
                envois.append(('lettre', date, f"Clôture du {jj} · TUNINDEX {pc(m['idxch'], 2)}", corps + '.', '#lettre'))
            held = {l['n'] for l in pf['lines']}
            if on('alertes') and sig and not deja(log, em, 'alertes', date):
                vente = sorted((n for n in held if (sig.get(n) or {}).get('concl') == 'Vente'), key=lambda n: sig[n]['score'])
                achat = sorted((n for n, x in sig.items() if n not in held and x.get('concl') in ('Achat', 'Achat prudent')), key=lambda n: -sig[n]['score'])[:3]
                parts = ([f"À vendre dans votre portefeuille : {', '.join(vente)}"] if vente else []) + ([f"Achat : {', '.join(achat)}"] if achat else [])
                if parts:
                    envois.append(('alertes', date, '🔔 Alertes du jour', ' · '.join(parts) + '.', '#portefeuille'))
            if on('div') and not deja(log, em, 'div', date):
                ds = []
                for n, evs in (raw.get('divh') or {}).items():
                    for e in evs:
                        if e.get('d') != date or e.get('m') is None:
                            continue
                        q = sum((t.get('q') or 0) * (1 if t.get('s') == 'A' else -1) for t in pf['tx'] if t.get('n') == n and (t.get('d') or '') < date)
                        if q > 0:
                            ds.append(f"{n} : {L.fr(q * e['m'] * (1 - L.RAS))} DT net sur vos {L.fr(q, 0)} titres")
                if ds:
                    envois.append(('div', date, '💰 Dividende détaché', ' · '.join(ds) + '.', '#portefeuille'))
            if on('var') and not deja(log, em, 'var', date):
                fortes = sorted((l for l in pf['lines'] if abs(l['day']) >= SEUIL_VAR), key=lambda l: -abs(l['day']))
                if fortes:
                    titre = ('📉' if fortes[0]['day'] < 0 else '📈') + ' Forte variation dans votre portefeuille'
                    corps = ' · '.join(f"{l['n']} {pc(l['day'])} ({L.fr(l['c'])} DT)" for l in fortes[:4])
                    url = '#action/' + urllib.parse.quote(fortes[0]['n']) if len(fortes) == 1 else '#portefeuille'
                    envois.append(('var', date, titre, corps + '.', url))

        for kind, ref, titre, corps, url in envois:
            for s in appareils:
                envoi(s, titre, corps, url, kind)
            noter(log, em, kind, ref)
    print(envoi.ok, 'notification(s) envoyée(s),', envoi.ko, 'échec(s),', envoi.morts, 'appareil(s) retiré(s)')


if __name__ == '__main__':
    main()
