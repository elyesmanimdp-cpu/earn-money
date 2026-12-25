"""Earn Money (EM) - e-mail de relance des clients inactifs.

Un client dont l'abonnement est valable mais qui ne s'est pas connecte depuis 14 jours (ou jamais, depuis 14 jours
apres son inscription) recoit un court e-mail : le marche a bouge, voici votre portefeuille, revenez.
  - jamais plus d'un e-mail de relance par client et par mois ;
  - envoyé aussi aux clients qui ont décoché la lettre de clôture (décision de l'administrateur) ; chaque mail contient un lien « Ne plus recevoir ces messages » (fonction Supabase desabo) :
    le clic pose relanceStop = true dans le compte du client, qui n'est plus jamais relancé ;
  - envoi par la boîte du domaine (OVH), puis Brevo si ses clés existent (comme la lettre de clôture).
Usage : python scripts/relance.py --test    envoi d'ESSAI à l'administrateur seul (rien n'est écrit dans la base)
        python scripts/relance.py           envoi réel aux clients inactifs
"""
import datetime as dt, html, json, os, secrets, sys, urllib.parse, urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lettre as L

INACTIF_JOURS = 14
ESPACEMENT_JOURS = 30


def dernier_passage(a):
    """Date de la dernière connexion (fin de la dernière session), sinon de l'inscription."""
    ss = a.get('sessions') or []
    if ss and ss[-1].get('e'):
        return dt.datetime.fromtimestamp(ss[-1]['e'] / 1000, dt.timezone.utc).replace(tzinfo=None)
    c = a.get('createdAt')
    if c:
        try:
            return dt.datetime.fromisoformat(c.replace('Z', '+00:00')).replace(tzinfo=None)
        except ValueError:
            return None
    return None


def lien_desabo(jeton):
    return L.SB_URL + '/functions/v1/desabo?t=' + jeton


def message(name, jours, m, pf, pro=False, jeton=''):
    NB = L.NB
    # abonnés Pro : en-tête et bouton dorés (comme la lettre de clôture)
    if pro:
        entete = ('<div style="background:#a87a0c;background-image:linear-gradient(135deg,#c9961a,#a87a0c 55%,#7d5a06);color:#ffffff;padding:16px 20px;border-radius:10px 10px 0 0">'
                  '<b style="font-size:20px;color:#ffffff">EM</b><span style="display:inline-block;margin:0 8px 0 6px;padding:1px 8px;border-radius:6px;font-size:11px;font-weight:800;letter-spacing:.06em;background:#3d2c00;color:#ffffff">PRO</span>'
                  '<b style="font-size:20px;color:#ffffff">Earn Money</b></div>')
        bouton = '#946a08'
    else:
        entete = '<div style="background:#0f4c3a;color:#fff;padding:16px 20px;border-radius:10px 10px 0 0"><b style="font-size:20px;color:#ffffff">EM · Earn Money</b></div>'
        bouton = '#0f4c3a'
    return f'''<div style="font-family:Arial,Helvetica,sans-serif;max-width:640px;margin:auto;color:#000000">
{entete}
<div style="border:1px solid #e5e5e5;border-top:0;padding:18px 20px;border-radius:0 0 10px 10px">
<p>Bonjour {html.escape(name)},</p>
<p>Cela fait {jours}{NB}jours que vous ne vous êtes pas connecté(e) à Earn Money. Le marché, lui, n'a pas attendu :
le <b>TUNINDEX</b> est à <b>{L.fr(m['idx'], 2)}</b> points (<span style="color:{L.color(m['idxch'])}"><b>{L.pct(m['idxch'])}</b></span> à la dernière séance).</p>
<p style="margin:0 0 8px">Votre portefeuille fictif vaut <b style="white-space:nowrap">{L.fr(pf['tot'])}{NB}DT</b>,
soit <b style="color:{L.color(pf['perf'])}">{L.pct(pf['perf'])}</b> depuis le départ.</p>
<p>Quelques minutes suffisent pour regarder les cours, relire une fiche et vous entraîner un peu.</p>
<p style="margin-top:20px"><a href="{L.SITE}?utm_source=email&amp;utm_campaign=relance" style="background:{bouton};color:#ffffff;padding:10px 16px;border-radius:8px;text-decoration:none;font-weight:bold">Reprendre là où j'en étais</a></p>
<p style="font-size:12px;color:#3a3a3a;margin-top:20px">Simulateur de formation : portefeuille fictif, aucun conseil en investissement. Vous recevez ce message parce que votre abonnement Earn Money est actif. Nous ne vous écrivons pas plus d'une fois par mois .</p>
<p style="text-align:center;margin:14px 0 0"><a href="{lien_desabo(jeton)}" style="display:inline-block;border:1px solid #888888;color:#222222;padding:8px 14px;border-radius:8px;text-decoration:none;font-size:13px">Ne plus recevoir ces messages</a></p>
</div></div>'''


def ecrire(email, a, **champs):
    """Écrit des champs dans le compte du client (jeton de désabonnement, date du dernier envoi)."""
    a = dict(a); a.update(champs)
    email = email.strip()  # adresse telle qu'elle est enregistrée (majuscules comprises)
    key = L.env('SUPABASE_SECRET_KEY')
    req = urllib.request.Request(L.SB_URL + '/rest/v1/accounts?email=eq.' + urllib.request.quote(email), method='PATCH',
                                 data=json.dumps({'data': a}).encode(),
                                 headers={'apikey': key, 'Authorization': 'Bearer ' + key, 'Content-Type': 'application/json', 'Prefer': 'return=representation', 'User-Agent': L.UA})
    try:
        corps = urllib.request.urlopen(req, timeout=60).read()
    except urllib.error.HTTPError as e:
        raise RuntimeError('HTTP %s %s' % (e.code, e.read().decode(errors='replace')[:200]))
    if not json.loads(corps.decode() or '[]'):
        raise RuntimeError('aucun compte modifié pour ' + email)
    return a


def main():
    test = '--test' in sys.argv
    accs = L.accounts()
    admin = (os.environ.get('ADMIN_EMAIL') or next((r['email'] for r in accs if (r.get('data') or {}).get('role') == 'admin'), '')).strip().lower()
    if not admin:
        raise SystemExit('Aucun compte administrateur trouvé dans la base.')
    sender = {'Email': (os.environ.get('MAIL_FROM') or admin).strip(), 'Name': L.SENDER_NAME}
    raw = json.load(open(os.path.join(L.ROOT, 'data', 'raw.json'), encoding='utf-8'))
    m = L.market(raw)
    now = dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)
    msgs, notes = [], []
    for r in accs:
        em, a = (r.get('email') or '').lower(), r.get('data') or {}
        if test:
            if em != admin: continue
            jours = INACTIF_JOURS  # essai : on simule un client absent depuis 14 jours
        else:
            if a.get('role') == 'admin' or a.get('blocked') or a.get('relanceStop'): continue
            if (a.get('expires') or '') < now.isoformat(): continue
            d = dernier_passage(a)
            if not d: continue
            jours = (now - d).days
            if jours < INACTIF_JOURS: continue
            ra = a.get('relanceAt')
            if ra:
                try:
                    if (now - dt.datetime.fromisoformat(ra)).days < ESPACEMENT_JOURS: continue
                except ValueError:
                    pass
        name = L.prenom(a) or 'cher client'
        pf = L.portfolio(a, raw, m['i'])
        jeton = a.get('relanceToken') or ''
        if not jeton:  # jeton propre au client, écrit AVANT l'envoi : sans lui, le lien de désabonnement ne marcherait pas
            jeton = secrets.token_urlsafe(24)
            try:
                a = ecrire(r['email'], a, relanceToken=jeton)
            except Exception as e:
                print('  Jeton non enregistré, client ignoré :', str(e)[:120]); continue
        msgs.append({'From': sender, 'To': [{'Email': em, 'Name': name}],
                     'Subject': 'Earn Money · Votre portefeuille vous attend' + (' (essai)' if test else ''),
                     'Headers': {'List-Unsubscribe': '<' + lien_desabo(jeton) + '>'},
                     'HTMLPart': message(name, jours, m, pf, a.get('role') == 'admin' or a.get('plan') == 'pro', jeton)})
        notes.append((r['email'], a))
    print(len(msgs), 'e-mail(s) de relance' + (' (essai)' if test else ''))
    if not msgs:
        return
    L.send(msgs)
    if not test:
        for em, a in notes:
            try:
                ecrire(em, a, relanceAt=now.isoformat())
            except Exception as e:
                print('  Date d\'envoi non enregistrée pour un client :', str(e)[:120])


if __name__ == '__main__':
    main()
