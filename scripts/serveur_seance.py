"""Earn Money (EM) - cours pendant la seance, depuis le serveur « 9 h - 14 h ».

Lit sur ilboursa la page « Cotations de A a Z » toutes les 5 minutes, de 9 h a 14 h 20 (heure de Tunis),
et envoie chaque releve a la fonction Supabase « seance », qui le range dans la table cours_seance.

Fichiers a placer dans le meme dossier que ce script (C:\\EarnMoney) :
  - serveur.py   (le script des cours du soir : on reutilise sa lecture d'ilboursa)
  - cle_seance.txt : une seule ligne = le mot de passe partage SEANCE_KEY (jamais dans le depot)
Python 3.8 ou plus recent, bibliotheque standard uniquement.

Usage : python serveur_seance.py          boucle de la seance (a lancer a 8 h 55, s'arrete a 14 h 20)
        python serveur_seance.py --test   lit ilboursa et affiche le resultat, sans rien envoyer
        python serveur_seance.py --une    un seul envoi, puis fin
"""
import datetime as dt, json, os, sys, time, urllib.request, urllib.error

ICI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ICI)
import serveur  # noqa: E402  (lecture d'ilboursa et journal)

URL = 'https://ddlpozknvfrmnzvoloqv.supabase.co/functions/v1/seance'
CLE = os.path.join(ICI, 'cle_seance.txt')
PAS = 300  # secondes entre deux releves
DEBUT, FIN = (8, 58), (14, 20)


def tunis():
    return dt.datetime.utcnow() + dt.timedelta(hours=1)


def envoyer(jour, rows):
    cle = open(CLE, encoding='utf-8').read().strip()
    req = urllib.request.Request(URL, data=json.dumps({'jour': jour, 'rows': rows}).encode('utf-8'), method='POST',
                                 headers={'Content-Type': 'application/json', 'x-seance-key': cle})
    with urllib.request.urlopen(req, timeout=60, context=serveur.CTX) as r:
        return r.read().decode('utf-8', 'replace')


def un_releve(test=False):
    rows = serveur.cours()
    jour = tunis().date().isoformat()
    if test:
        serveur.log('Cours lus :', len(rows), 'lignes. BIAT :', next(r for r in rows if r[0] == 'BIAT'), '- rien envoye.')
        return
    rep = envoyer(jour, rows)
    serveur.log('Releve envoye :', len(rows), 'lignes ->', rep)


def main():
    if '--test' in sys.argv:
        un_releve(True); return
    if not os.path.exists(CLE):
        raise SystemExit('Fichier cle_seance.txt absent a cote du script.')
    if '--une' in sys.argv:
        un_releve(); return
    if tunis().weekday() >= 5:
        serveur.log('Week-end : pas de seance.'); return
    erreurs = 0
    while True:
        t = tunis(); hm = (t.hour, t.minute)
        if hm > FIN:
            serveur.log('Fin de la seance.'); return
        if hm >= DEBUT:
            try:
                un_releve(); erreurs = 0
            except Exception as e:
                erreurs += 1; serveur.log('Releve rate (%d) :' % erreurs, type(e).__name__, e)
        time.sleep(PAS - (time.time() % PAS))  # prochain multiple de 5 minutes


if __name__ == '__main__':
    try:
        main()
    except SystemExit as e:
        serveur.log('ECHEC :', e); sys.exit(1)
