"""Earn Money (EM) - envoi quotidien des cours depuis le serveur personnel de l'administrateur.

Remplace la tache programmee sur le PC : lit sur ilboursa
  1. les cours de cloture du jour (page « Cotations de A a Z ») -> data/jour.json
  2. le BPA et le dividende de chaque valeur (pages « Societe ») et le calendrier des dividendes -> data/fond.json
puis depose les deux fichiers sur GitHub en un seul commit. Le workflow « Mise a jour et publication »
fait ensuite le reste (cours, fondamentaux, publication, lettre de cloture).

Python 3.8 ou plus recent, bibliotheque standard uniquement (compatible Windows 7 / Server 2008 R2).
Le jeton GitHub est lu dans le fichier jeton.txt place a cote de ce script (jamais dans le depot).

Usage : python serveur.py            envoi normal (jours ouvrables)
        python serveur.py --test     lit ilboursa et affiche le resultat, sans rien envoyer
"""
import base64, datetime as dt, html, json, os, re, ssl, sys, time, urllib.request, urllib.error
from html.parser import HTMLParser

DEPOT = 'elyesmanimdp-cpu/earn-money'
ICI = os.path.dirname(os.path.abspath(__file__))
JETON = os.path.join(ICI, 'jeton.txt')
JOURNAL = os.path.join(ICI, 'journal.txt')
IB = 'https://www.ilboursa.com'
# Windows 7 / 2008 R2 : les certificats racine du systeme sont trop anciens -> on utilise ceux de certifi
try:
    import certifi
    CTX = ssl.create_default_context(cafile=certifi.where())
except ImportError:
    CTX = ssl.create_default_context()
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


class Texte(HTMLParser):
    """Texte visible de la page, un morceau par ligne (equivalent de innerText.split('\\n'))."""
    BLOCS = {'div', 'p', 'tr', 'td', 'th', 'li', 'br', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'table', 'tbody', 'thead', 'section', 'span', 'a', 'option'}

    def __init__(self):
        super().__init__(); self.cache = 0; self.morceaux = ['']

    def handle_starttag(self, tag, attrs):
        if tag in ('script', 'style', 'noscript'): self.cache += 1
        elif tag in self.BLOCS: self.morceaux.append('')

    def handle_endtag(self, tag):
        if tag in ('script', 'style', 'noscript'): self.cache = max(0, self.cache - 1)
        elif tag in self.BLOCS: self.morceaux.append('')

    def handle_data(self, d):
        if not self.cache: self.morceaux[-1] += d

    def lignes(self):
        out = []
        for m in self.morceaux:
            for s in html.unescape(m).split('\n'):
                s = s.strip()
                if s: out.append(s)
        return out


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


def societe(t):
    p = Texte(); p.feed(get('/marches/societe/' + t))
    L = p.lignes()
    try:
        k = L.index('Les chiffres sont en milliers de dinars')
    except ValueError:
        return None
    ans = []; j = k + 1
    while j < len(L) and re.fullmatch(r'\d{4}', L[j]):
        ans.append(L[j]); j += 1

    def ligne(nom):
        try:
            q = L.index(nom, j)
        except ValueError:
            return []
        return [num(x) for x in L[q + 1:q + 1 + len(ans)]]
    return {'y': ans, 'bpa': ligne('BNPA'), 'dpa': ligne('Dividende')}


class Dividendes(HTMLParser):
    def __init__(self):
        super().__init__(); self.ligne = None; self.cell = None; self.code = ''; self.rows = []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == 'tr': self.ligne = []; self.code = ''
        elif tag in ('td', 'th') and self.ligne is not None: self.cell = ''
        elif tag == 'a' and self.ligne is not None and 'cotation_' in (a.get('href') or '') and not self.code:
            self.code = a['href'].split('_')[-1].split('?')[0].split('/')[0]

    def handle_endtag(self, tag):
        if tag in ('td', 'th') and self.cell is not None and self.ligne is not None:
            self.ligne.append(html.unescape(self.cell).strip()); self.cell = None
        elif tag == 'tr' and self.ligne is not None:
            if self.code: self.rows.append([self.code, self.ligne])
            self.ligne = None

    def handle_data(self, d):
        if self.cell is not None: self.cell += d


def fondamentaux(rows):
    out = {}
    for t in [r[0] for r in rows if r[0] not in ('PX1', 'TBIDX')]:
        try:
            out[t] = societe(t)
        except Exception as e:
            out[t] = {'err': str(e)}
    try:
        d = Dividendes(); d.feed(get('/marches/dividendes')); out['_div'] = d.rows
    except Exception as e:
        log('Calendrier des dividendes illisible :', e)
    return out


def gh(methode, chemin, donnees=None):
    jeton = open(JETON, encoding='utf-8').read().strip()
    req = urllib.request.Request('https://api.github.com/repos/' + DEPOT + chemin, method=methode,
                                 data=json.dumps(donnees).encode() if donnees is not None else None,
                                 headers={'Authorization': 'Bearer ' + jeton, 'Accept': 'application/vnd.github+json',
                                          'User-Agent': 'EarnMoney-serveur/1.0', 'Content-Type': 'application/json'})
    with urllib.request.urlopen(req, timeout=60, context=CTX) as r:
        b = r.read().decode()
        return json.loads(b) if b.strip() else {}


def envoyer(fichiers, message):
    """Un seul commit sur main contenant tous les fichiers {chemin: texte}."""
    ref = gh('GET', '/git/ref/heads/main')['object']['sha']
    base = gh('GET', '/git/commits/' + ref)['tree']['sha']
    arbre = []
    for chemin, texte in fichiers.items():
        b = gh('POST', '/git/blobs', {'content': base64.b64encode(texte.encode('utf-8')).decode(), 'encoding': 'base64'})
        arbre.append({'path': chemin, 'mode': '100644', 'type': 'blob', 'sha': b['sha']})
    t = gh('POST', '/git/trees', {'base_tree': base, 'tree': arbre})
    c = gh('POST', '/git/commits', {'message': message, 'tree': t['sha'], 'parents': [ref]})
    gh('PATCH', '/git/refs/heads/main', {'sha': c['sha']})
    return c['sha']


def main():
    test = '--test' in sys.argv
    jour = (dt.datetime.utcnow() + dt.timedelta(hours=1)).date()  # heure de Tunis
    heure = (dt.datetime.utcnow() + dt.timedelta(hours=1)).hour
    if jour.weekday() >= 5 and not test:
        log('Week-end : pas de seance.'); return
    if heure < 15 and not test and '--force' not in sys.argv:  # la seance du jour n'est pas encore cloturee
        log('Trop tot (avant 15 h) : la page montre encore la seance precedente, rien n\'est envoye.'); return
    if not test and not os.path.exists(JETON):
        raise SystemExit('Fichier jeton.txt absent a cote du script : impossible d\'envoyer sur GitHub.')
    # ilboursa coupe parfois la connexion a l'heure de la cloture : on reessaie toutes les 5 minutes jusqu'a 16 h 30 (7 essais)
    for essai in range(1, 8):
        try:
            rows = cours(); break
        except Exception as e:
            if test: raise
            if essai == 7:
                # plan de secours : ilboursa reste injoignable -> GitHub cloture le jour d'apres le dernier releve Tunisie Valeurs
                try:
                    gh('POST', '/actions/workflows/mise-a-jour.yml/dispatches', {'ref': 'main', 'inputs': {'secours': True}})
                    log('ilboursa injoignable jusqu a 16 h 30 (7 essais) : plan de secours lance sur GitHub (cloture d\'apres le dernier releve Tunisie Valeurs).')
                except Exception as e2:
                    log('Plan de secours non lance :', type(e2).__name__, e2)
                raise
            log('Lecture des cours impossible (essai', essai, 'sur 7) :', type(e).__name__, e, '- nouvel essai dans 5 minutes.')
            time.sleep(300)
    log('Cours lus :', len(rows), 'lignes. BIAT :', next(r for r in rows if r[0] == 'BIAT'))
    fond = fondamentaux(rows)
    ok = sum(1 for k, v in fond.items() if k != '_div' and v and v.get('bpa'))
    log('Fondamentaux lus :', ok, 'valeurs ; dividendes annonces :', len(fond.get('_div') or []))
    if test:
        log('BIAT :', fond.get('BIAT')); log('Test termine, rien n\'a ete envoye.'); return
    fichiers = {'data/jour.json': json.dumps({'date': jour.isoformat(), 'rows': rows}, ensure_ascii=False)}
    if ok >= 30:
        fichiers['data/fond.json'] = json.dumps(fond, ensure_ascii=False)
    sha = envoyer(fichiers, 'Cours du ' + jour.strftime('%d/%m/%Y') + ' (serveur)')
    log('Envoye sur GitHub : commit', sha[:7], '-', ', '.join(fichiers))


if __name__ == '__main__':
    try:
        main()
    except SystemExit as e:
        log('ECHEC :', e); sys.exit(1)
    except Exception as e:
        log('ECHEC :', type(e).__name__, e); sys.exit(1)
