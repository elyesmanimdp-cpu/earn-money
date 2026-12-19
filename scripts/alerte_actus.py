"""Earn Money (EM) - surveille le fil d'actualité et prévient l'administrateur par e-mail (Mailjet) s'il ne répond plus.

Appelle la fonction Supabase « actus » (3 essais, avec une attente entre chacun).
Si les 3 essais échouent ou ne renvoient aucun titre : un e-mail d'alerte est envoyé à l'administrateur.
Secrets GitHub lus : MJ_APIKEY_PUBLIC, MJ_APIKEY_PRIVATE, SUPABASE_SECRET_KEY (comme la lettre de clôture),
MAIL_FROM et ADMIN_EMAIL facultatifs.
Usage : python scripts/alerte_actus.py [--test]   (--test : envoie l'e-mail même si tout va bien, pour vérifier l'envoi)
"""
import datetime as dt, json, os, sys, time, urllib.request
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lettre as L

URL = L.SB_URL + '/functions/v1/actus'
KEY = 'sb_publishable_gbGcuHVJLrwxa7GAizv9bg_iXs0eIsN'   # clé publique du site (déjà visible dans la page)


def essai():
    req = urllib.request.Request(URL, data=b'{}', method='POST',
                                 headers={'apikey': KEY, 'Authorization': 'Bearer ' + KEY, 'Content-Type': 'application/json', 'User-Agent': L.UA})
    with urllib.request.urlopen(req, timeout=40) as r:
        return len(json.loads(r.read().decode()).get('items') or [])


def main():
    test = '--test' in sys.argv
    nb, erreur = 0, ''
    for k in range(3):
        if k:
            time.sleep(k * 10)
        try:
            nb = essai()
            if nb:
                break
            erreur = 'la liste de titres est vide'
        except Exception as e:
            erreur = str(e)[:300]
        print(f'essai {k + 1} : échec ({erreur})')
    if nb and not test:
        print(f'Fil d\'actualité en bon état : {nb} titres.')
        return
    accs = L.accounts()
    admin = (os.environ.get('ADMIN_EMAIL') or next((r['email'] for r in accs if (r.get('data') or {}).get('role') == 'admin'), '')).strip().lower()
    if not admin:
        raise SystemExit('Aucun compte administrateur trouvé dans la base.')
    heure = (dt.datetime.now(dt.timezone.utc) + dt.timedelta(hours=1)).strftime('%d/%m/%Y à %H h %M')
    if nb:
        sujet, corps = 'Earn Money : e-mail d\'essai (alerte actualité)', f'<p>Ceci est un essai : le fil d\'actualité fonctionne ({nb} titres). L\'envoi d\'alerte marche.</p>'
    else:
        sujet = 'Earn Money : l\'actualité n\'a pas été mise à jour'
        corps = (f'<p>Bonjour,</p><p>Le {heure}, le fil d\'actualité n\'a pas pu être mis à jour : <b>3 essais ont échoué</b> ({L.html.escape(erreur)}).</p>'
                 '<p>Le site affiche pour l\'instant les titres de la dernière mise à jour du soir, et réessaie tout seul.</p>'
                 '<p>À vérifier : Supabase &gt; Edge Functions &gt; <b>actus</b> &gt; Logs.</p>')
    msg = {'From': {'Email': (os.environ.get('MAIL_FROM') or admin).strip(), 'Name': L.SENDER_NAME}, 'To': [{'Email': admin}],
           'Subject': sujet, 'HTMLPart': f'<div style="font-family:Arial,sans-serif;font-size:15px">{corps}</div>'}
    L.send([msg])
    print('E-mail d\'alerte envoyé à l\'administrateur.')


if __name__ == '__main__':
    main()
