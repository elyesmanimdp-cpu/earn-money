"""Earn Money (EM) - e-mail envoye au client quand l'administrateur active son essai gratuit
(compte mis en attente par la verification de securite, puis active a la main dans la fiche client).

Le bouton « Activer ses 14 jours d'essai Pro » ecrit activeLe (date d'activation) dans le compte.
Ce script, lance toutes les 10 minutes, envoie UN e-mail par activation : il note mailActiv = activeLe dans le compte
avant l'envoi (jamais deux fois le meme message ; en cas d'echec d'envoi la note est retiree et le message sera retente).
Usage : python scripts/activation.py --test     un e-mail d'ESSAI a l'administrateur seul (rien n'est ecrit dans la base)
        python scripts/activation.py --apercu   ecrit l'e-mail dans apercu-activation.html (rien n'est envoye)
        python scripts/activation.py            envoi reel aux clients actives
"""
import datetime as dt, html, json, os, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lettre as L
import relance as R


def jour(iso):
    try:
        return dt.datetime.fromisoformat(iso.replace('Z', '+00:00')).strftime('%d/%m/%Y')
    except Exception:
        return ''


def message(name, fin):
    NB = L.NB
    entete = ('<div style="background:#a87a0c;background-image:linear-gradient(135deg,#c9961a,#a87a0c 55%,#7d5a06);color:#ffffff;padding:16px 20px;border-radius:10px 10px 0 0">'
              '<b style="font-size:20px;color:#ffffff">EM</b><span style="display:inline-block;margin:0 8px 0 6px;padding:1px 8px;border-radius:6px;font-size:11px;font-weight:800;letter-spacing:.06em;background:#3d2c00;color:#ffffff">PRO</span>'
              '<b style="font-size:20px;color:#ffffff">Earn Money</b></div>')
    jusqu = f' (jusqu\'au <b>{fin}</b>)' if fin else ''
    return f'''<div style="font-family:Arial,Helvetica,sans-serif;max-width:640px;margin:auto;color:#000000">
{entete}
<div style="border:1px solid #e5e5e5;border-top:0;padding:18px 20px;border-radius:0 0 10px 10px">
<p>Bonjour {html.escape(name)},</p>
<p>Votre inscription a bien été vérifiée : votre <b>essai gratuit Pro est maintenant activé</b>.</p>
<p>Vous disposez de <b>14{NB}jours</b>{jusqu} pour découvrir Earn Money : suivre le marché de la Bourse de Tunis, analyser les titres et vous entraîner avec votre portefeuille fictif.</p>
<p style="margin-top:20px"><a href="{L.SITE}?utm_source=email&amp;utm_campaign=activation" style="background:#946a08;color:#ffffff;padding:10px 16px;border-radius:8px;text-decoration:none;font-weight:bold">Me connecter à Earn Money</a></p>
<p style="font-size:12px;color:#3a3a3a;margin-top:20px">Simulateur de formation : portefeuille fictif, aucun conseil en investissement. Vous recevez ce message parce que votre essai gratuit vient d'être activé. Une question : +216{NB}23{NB}868{NB}993.</p>
</div></div>'''


def main():
    test, apercu = '--test' in sys.argv, '--apercu' in sys.argv
    if apercu:
        open('apercu-activation.html', 'w', encoding='utf-8').write(message('Sami', jour('2027-01-09T00:00:00Z')))
        print('apercu-activation.html ecrit'); return
    accs = L.accounts()
    admin = (os.environ.get('ADMIN_EMAIL') or next((r['email'] for r in accs if (r.get('data') or {}).get('role') == 'admin'), '')).strip().lower()
    if not admin:
        raise SystemExit('Aucun compte administrateur trouvé dans la base.')
    sender = {'Email': (os.environ.get('MAIL_FROM') or admin).strip(), 'Name': L.SENDER_NAME}
    now = dt.datetime.now(dt.timezone.utc).replace(tzinfo=None).isoformat()
    todo = []
    for r in accs:
        em, a = (r.get('email') or '').strip().lower(), r.get('data') or {}
        if test:
            if em != admin: continue
            fin = jour((dt.datetime.utcnow() + dt.timedelta(days=14)).isoformat() + 'Z')
        else:
            if a.get('role') == 'admin' or a.get('blocked') or a.get('enAttente'): continue
            if not a.get('activeLe') or a.get('mailActiv') == a.get('activeLe'): continue
            if (a.get('expires') or '') < now: continue  # plus d'essai en cours : rien a annoncer
            fin = jour(a.get('expires') or '')
        todo.append((r['email'], a, em, fin))
    print(len(todo), 'e-mail(s) d\'activation' + (' (essai)' if test else ''))
    for email, a, em, fin in todo:
        msg = {'From': sender, 'To': [{'Email': em, 'Name': L.prenom(a) or 'cher client'}],
               'Subject': 'Earn Money · Votre essai gratuit est activé' + (' (essai)' if test else ''),
               'HTMLPart': message(L.prenom(a) or 'cher client', fin)}
        if test:
            L.send([msg]); continue
        try:  # on note l'envoi AVANT : jamais deux fois le meme message
            R.ecrire(email, a, mailActiv=a['activeLe'])
        except Exception as e:
            print('  Envoi non noté, client ignoré :', str(e)[:120]); continue
        try:
            L.send([msg])
        except BaseException as e:
            try:
                R.ecrire(email, dict(a), mailActiv=a.get('mailActiv') or '')
            except Exception:
                pass
            print('  Envoi échoué, sera retenté :', str(e)[:120])


if __name__ == '__main__':
    main()
