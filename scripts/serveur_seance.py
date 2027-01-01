"""Earn Money (EM) - cours pendant la seance, depuis le serveur « 9 h - 14 h ».

Lit sur ilboursa la page « Cotations de A a Z » toutes les 3 minutes (180 s), de 9 h a 15 h (heure de Tunis),
et envoie chaque releve a la fonction Supabase « seance », qui le range dans la table cours_seance.

Ce script est autonome. A placer dans C:\\EarnMoney, avec :
  - cle_seance.txt : une seule ligne = le mot de passe partage SEANCE_KEY (jamais dans le depot)
Python 3.8 ou plus recent, bibliotheque standard uniquement.

Usage : python serveur_seance.py          boucle de la seance (a lancer a 8 h 55, s'arrete a 15 h)
        python serveur_seance.py --test   lit ilboursa et affiche le resultat, sans rien envoyer
        python serveur_seance.py --une    un seul envoi, puis fin
"""
import base64, datetime as dt, html, json, os, re, ssl, sys, time, urllib.request, urllib.error
from html.parser import HTMLParser

ICI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ICI)

IB = 'https://www.ilboursa.com'
JOURNAL = os.path.join(ICI, 'journal_seance.txt')
URL = 'https://ddlpozknvfrmnzvoloqv.supabase.co/functions/v1/seance'
CLE = os.path.join(ICI, 'cle_seance.txt')
PAS = 120
DEBUT, FIN = (8, 58), (15, 0)


# --- lecture d'ilboursa (meme code que serveur.py) ---
# Windows 7 / 2008 R2 : les certificats racine du systeme sont trop anciens -> on utilise ceux de certifi
try:
    import certifi
    CTX = ssl.create_default_context(cafile=certifi.where())
except ImportError:
    CTX = ssl.create_default_context()
UA = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36',
      'Accept-Language': 'fr-FR,fr;q=0.9'}


UA = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36',
      'Accept-Language': 'fr-FR,fr;q=0.9'}


def log(*a):
    s = dt.datetime.now().strftime('%Y-%m-%d %H:%M:%S ') + ' '.join(str(x) for x in a)
    print(s)
    try:
        with open(JOURNAL, 'a', encoding='utf-8') as f:
            f.write(s + '\n')
    except OSError:
        pass


def get(path, essais=3):
    for k in range(essais):
        try:
            req = urllib.request.Request(IB + path, headers=UA)
            with urllib.request.urlopen(req, timeout=60, context=CTX) as r:
                return r.read().decode('utf-8', 'replace')
        except Exception as e:
            if k == essais - 1:
                raise
            time.sleep(5)


class Cotations(HTMLParser):
    """Tableau id="tabQuotes" : Nom, Ouverture, +Haut, +Bas, Volume (titres), Volume (DT), Dernier, Variation."""
    def __init__(self):
        super().__init__(); self.dedans = False; self.prof = 0; self.ligne = None; self.cell = None; self.code = None; self.lignes = []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == 'table' and a.get('id') == 'tabQuotes':
            self.dedans = True; self.prof = 1; return
        if not self.dedans: return
        if tag == 'table': self.prof += 1
        elif tag == 'tr': self.ligne = []; self.code = None
        elif tag in ('td', 'th') and self.ligne is not None: self.cell = ''
        elif tag == 'a' and self.ligne is not None and 'cotation_' in (a.get('href') or ''):
            self.code = a['href'].split('_')[-1].split('?')[0].split('/')[0]

    def handle_endtag(self, tag):
        if not self.dedans: return
        if tag == 'table':
            self.prof -= 1
            if self.prof == 0: self.dedans = False
        elif tag in ('td', 'th') and self.cell is not None and self.ligne is not None:
            self.ligne.append(html.unescape(self.cell).strip()); self.cell = None
        elif tag == 'tr' and self.ligne is not None:
            if self.code and len(self.ligne) >= 7: self.lignes.append((self.code, self.ligne))
            self.ligne = None

    def handle_data(self, d):
        if self.cell is not None: self.cell += d


def num(s):
    s = re.sub(r'\s', '', s or '').replace(',', '.')
    try:
        v = float(s)
        return v if v == v else None
    except ValueError:
        return None


def cours():
    p = Cotations(); p.feed(get('/marches/aaz'))
    rows = [[c, l[1], l[2], l[3], re.sub(r'\s', '', l[4]), l[6]] for c, l in p.lignes]
    noms = {r[0] for r in rows}
    if len(rows) < 30 or not {'BIAT', 'SFBT'} <= noms:
        raise SystemExit('Page des cours illisible (%d lignes) : rien n\'est envoye.' % len(rows))
    return rows


def tunis():
    return dt.datetime.utcnow() + dt.timedelta(hours=1)


def envoyer(jour, rows):
    cle = open(CLE, encoding='utf-8').read().strip()
    req = urllib.request.Request(URL, data=json.dumps({'jour': jour, 'rows': rows}).encode('utf-8'), method='POST',
                                 headers={'Content-Type': 'application/json', 'x-seance-key': cle})
    with urllib.request.urlopen(req, timeout=60, context=CTX) as r:
        return r.read().decode('utf-8', 'replace')


def un_releve(test=False):
    rows = cours()
    jour = tunis().date().isoformat()
    if test:
        log('Cours lus :', len(rows), 'lignes. BIAT :', next(r for r in rows if r[0] == 'BIAT'), '- rien envoye.')
        return
    rep = envoyer(jour, rows)
    log('Releve envoye :', len(rows), 'lignes ->', rep)


def main():
    if '--test' in sys.argv:
        un_releve(True); return
    if not os.path.exists(CLE):
        raise SystemExit('Fichier cle_seance.txt absent a cote du script.')
    if '--une' in sys.argv:
        un_releve(); return
    if tunis().weekday() >= 5:
        log('Week-end : pas de seance.'); return
    try:   # jours fériés : liste data/feries.json du dépôt (si le dossier du dépôt n'est pas à côté du script, seul le week-end est sauté)
        sys.path.insert(0, ICI)
        from ferie import est_ferie
        f = est_ferie(tunis().date().isoformat())
        if f:
            log('Jour ferie (%s) : pas de seance.' % f); return
    except Exception:
        pass
    erreurs = 0
    while True:
        t = tunis(); hm = (t.hour, t.minute)
        if hm > FIN:
            log('Fin de la seance.'); return
        if hm >= DEBUT:
            try:
                un_releve(); erreurs = 0
            except Exception as e:
                erreurs += 1; log('Releve rate (%d) :' % erreurs, type(e).__name__, e)
        time.sleep(PAS - (time.time() % PAS))  # prochain multiple de 2 minutes (9:00, 9:02, 9:04, ...)


if __name__ == '__main__':
    try:
        main()
    except SystemExit as e:
        log('ECHEC :', e); sys.exit(1)
