"""Earn Money (EM) - mise à jour quotidienne des cours de la Bourse de Tunis.

1. Lit la page « Cotations de A à Z » (dernière séance) ;
2. ajoute la séance du jour à data/raw.json (sauf week-end, jour férié ou séance déjà présente) ;
3. reconstruit index.html à partir de data/template.html.

Usage : python scripts/update.py [--build-only] [--date AAAA-MM-JJ]
"""
import datetime as dt, html, json, os, re, sys, urllib.request
from html.parser import HTMLParser

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RAW = os.path.join(ROOT, 'data', 'raw.json')
TPL = os.path.join(ROOT, 'data', 'template.html')
OUT = os.path.join(ROOT, 'index.html')
URL = 'https://www.ilboursa.com/marches/aaz'

# mnémonique -> nom utilisé dans l'application
M = {'DH':'Delice Holding','LNDOR':'LAND`OR','PGH':'POULINA G H','SFBT':'SFBT','AMV':'Maghrebia Vie','ASSMA':'ASSURANCES MAGHREBIA','AST':'ASTREE','BHASS':'BH ASSURANCE','BNASS':'BNA ASSURANCES','STAR':'STAR','TRE':'TUNIS RE','ASSAD':'ASSAD','STIP':'STIP',
 'AB':'AMEN BANK','ATB':'ATB','TJARI':'ATTIJARI BANK','BH':'BH','BIAT':'BIAT','BNA':'BNA','BT':'BT','BTE':'BTE','STB':'STB','UBCI':'UBCI','UIB':'UIB','WIFAK':'WIFACK INTERNATIONAL BANK',
 'CC':'Carthage Cement','SCB':'CIMENTS DE BIZERTE','SOKNA':'ESSOUKNA','MPBS':'MPBS','SMD':'SANIMED','SIMPA':'SIMPAR','SITS':'SITS','SOMOC':'SOMOCER','SOTEM':'SOTEMAIL','OTH':'ONE TECH HOLDING','SIAME':'SIAME','SOTUV':'SOTUVER',
 'AL':'AIR LIQUIDE TUNISIE','ALKIM':'ALKIMIA','ICF':'I.C.F.','ARTES':'ARTES','CELL':'CELLCOM','CITY':'CITY CARS','NAKL':'ENNAKL AUTOMOBILES','MAG':'MAGASIN GENERAL','MNP':'MONOPRIX','SMART':'SMART TUNISIE','MGR':'SOTUMAG','STA':'STA','UADH':'UADH',
 'STPAP':'SOTIPAPIER','TPR':'TPR','STPIL':'SOTRAPIL','SAM':'SAM','ECYCL':'EURO-CYCLES','NBL':'NEW BODY LINE','PLAST':'OFFICEPLAST','SAH':'SAH LILAS','SIPHA':'SIPHAT','UMED':'UNIMED',
 'ATL':'ATL','TJL':'ATTIJARI LEASING','BL':'BEST LEASE','BHL':'BH LEASING','CIL':'CIL','HL':'HANNIBAL LEASE','PLTU':'PLACEM. DE TUNISIE','SPDIT':'SPDIT SICAF','TINV':'TUNINVEST-SICAR','TLS':'TUNISIE LEASING ET FACTORING',
 'AETEC':'AETECH','TLNET':'TELNET HOLDING','SOTET':'SOTETEL','TGH':'TAWASOL GH','TAIR':'TUNISAIR','PX1':'TUNINDEX'}
INDICES = {'TUNINDEX', 'TUNINDEX 20'}


class Quotes(HTMLParser):
    """Lit le tableau id="tabQuotes" : Nom, Ouverture, +Haut, +Bas, Volume (titres), Volume (DT), Dernier, Variation."""
    def __init__(self):
        super().__init__(); self.inside = False; self.depth = 0; self.row = None; self.cell = None; self.code = None; self.rows = []
    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == 'table' and a.get('id') == 'tabQuotes': self.inside = True; self.depth = 1; return
        if not self.inside: return
        if tag == 'table': self.depth += 1
        elif tag == 'tr': self.row = []; self.code = None
        elif tag in ('td', 'th') and self.row is not None: self.cell = ''
        elif tag == 'a' and self.row is not None and 'cotation_' in (a.get('href') or ''):
            self.code = a['href'].split('cotation_')[-1].split('?')[0].split('/')[0]
    def handle_endtag(self, tag):
        if not self.inside: return
        if tag == 'table':
            self.depth -= 1
            if self.depth == 0: self.inside = False
        elif tag in ('td', 'th') and self.cell is not None and self.row is not None:
            self.row.append(html.unescape(self.cell).strip()); self.cell = None
        elif tag == 'tr' and self.row is not None:
            if self.code and len(self.row) >= 7: self.rows.append((self.code, self.row))
            self.row = None
    def handle_data(self, d):
        if self.cell is not None: self.cell += d


def num(s):
    s = re.sub(r'[\s  ]', '', s).replace(',', '.').replace('%', '')
    try: return float(s)
    except ValueError: return None


def fetch():
    req = urllib.request.Request(URL, headers={'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36',
                                               'Accept-Language': 'fr-FR,fr;q=0.9'})
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read().decode('utf-8', 'replace')


def session(page):
    p = Quotes(); p.feed(page)
    out = {}
    for code, cells in p.rows:
        name = M.get(code)
        if not name: continue
        o, h, l, v, c = num(cells[1]), num(cells[2]), num(cells[3]), num(cells[4]), num(cells[6])
        if c is None or c <= 0: continue
        out[name] = {'c': c, 'h': h or c, 'l': l or c, 'v': v or 0.0}
    return out


def session_rows(rows):
    """rows : [[mnémonique, ouverture, plus haut, plus bas, volume, dernier], ...] (lus depuis la page dans Chrome)"""
    out = {}
    for r in rows:
        name = M.get(str(r[0]))
        if not name: continue
        h, l, v, c = (num(str(x)) for x in r[2:6])
        if c is None or c <= 0: continue
        out[name] = {'c': c, 'h': h or c, 'l': l or c, 'v': v or 0.0}
    return out


def add_day(raw, day, q):
    dates, st = raw['dates'], raw['stocks']
    if day in dates:
        print('Séance', day, 'déjà présente.'); return False
    if day < dates[-1]:
        print('Date', day, 'antérieure à la dernière séance', dates[-1]); return False
    traded = [n for n, x in q.items() if n not in INDICES]
    if len(traded) < 30:
        raise SystemExit(f'Seulement {len(traded)} valeurs lues : la page a peut-être changé. Mise à jour annulée.')
    # jour férié / pas de séance : la page montre encore la séance précédente
    same = sum(1 for n in traded if n in st and st[n]['c'][-1] == q[n]['c'] and st[n]['v'][-1] == q[n]['v'])
    if same >= 0.9 * len(traded):
        print('Les cours sont identiques à la séance du', dates[-1], ': pas de nouvelle séance.'); return False
    # une valeur non échangée du jour reste affichée avec une ancienne transaction (volume, haut, bas, cours) :
    # si tout est identique à l'une de ses 15 dernières séances avec échange, ce n'est pas une transaction du jour.
    # (cas BEST LEASE 25/12/2026 : la page répétait la ligne du 23/12 alors que la séance du 24/12 avait eu des échanges)
    # Une ligne identique à la plus récente séance avec échange est toujours écartée ; une plus ancienne ne l'est
    # que si elle ferait bouger le cours, sinon on garde le volume (petites valeurs à prix fixe).
    def stale(name, x):
        s = st.get(name)
        if not s or name in INDICES or not x['v']: return False
        vus = 0
        for k in range(len(s['v']) - 1, -1, -1):
            if not s['v'][k]: continue
            vus += 1
            if s['v'][k] == x['v'] and s['c'][k] == x['c'] and s['h'][k] == max(x['h'], x['c']) and s['l'][k] == min(x['l'], x['c']):
                return vus == 1 or x['c'] != s['c'][-1]
            if vus >= 15: break
        return False
    rep = [n for n in traded if stale(n, q[n])]
    for n in rep: q[n] = {**q[n], 'v': 0.0}
    if len(rep) >= 0.9 * len(traded):  # la page montre encore la séance précédente (lecture trop tôt, jour férié)
        print('Presque toutes les transactions sont celles de la séance précédente : pas de nouvelle séance.'); return False
    if rep: print('Sans échange ce jour (dernière transaction répétée par la page) :', ', '.join(rep))
    dates.append(day)
    for name, s in st.items():
        x = q.get(name)
        prev = s['c'][-1]
        if x and (x['v'] > 0 or name in INDICES):
            s['c'].append(x['c']); s['h'].append(max(x['h'], x['c'])); s['l'].append(min(x['l'], x['c'])); s['v'].append(x['v'])
        else:  # pas d'échange : on reprend le dernier cours, volume nul
            s['c'].append(prev); s['h'].append(prev); s['l'].append(prev); s['v'].append(0.0)
    print('Séance', day, 'ajoutée :', len(traded), 'valeurs lues,', sum(1 for n in traded if q[n]['v'] > 0), 'échangées.')
    return True


def build(raw):
    """index.html (code de l'application) + data.js (cours, mis en cache séparément par le navigateur)."""
    import hashlib

    def compact(a):  # 59.0 -> 59 : fichier plus léger et plus rapide à lire
        return [int(v) if isinstance(v, float) and v.is_integer() else v for v in a]
    stocks = {n: {k: compact(a) for k, a in s.items()} for n, s in raw['stocks'].items()}
    def rotation_marche(raw_, tj):
        try:
            sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
            from rotation import calcul
            return calcul(raw_, tj)
        except Exception as e:  # l'analyse du marché ne doit jamais bloquer la publication
            print('Rotation du marché non calculée :', e)
            return {}

    def lire_json(nom, defaut):  # actualités des sociétés (scripts/actus_societes.py)
        f = os.path.join(ROOT, 'data', nom)
        return json.load(open(f, encoding='utf-8')) if os.path.exists(f) else defaut
    data = 'const DATA=' + json.dumps({'dates': raw['dates'], 'stocks': stocks, 'fund': raw.get('fund', {}), 'div': raw.get('div', {}),
                                       'divh': raw.get('divh', {}), 'maj': raw.get('maj', ''), 'codes': M, 'news': lire_json('news.json', {}), 'newsh': lire_json('news_hist.json', {}), 'apprenti': lire_json('apprenti.json', {}), 'comportement': lire_json('comportement.json', {}), 'titresInfo': {k: v for k, v in lire_json('titres.json', {}).items() if k != 'titres'} | {'nb': len(lire_json('titres.json', {}).get('titres', {})), 'total': sum(lire_json('titres.json', {}).get('titres', {}).values())}, 'purge': lire_json('purge.json', {}), 'rotation': rotation_marche(raw, lire_json('titres.json', {}))},
                                      separators=(',', ':'), ensure_ascii=False) + ';'
    open(os.path.join(ROOT, 'data.js'), 'w', encoding='utf-8').write(data)
    v = hashlib.sha1(data.encode('utf-8')).hexdigest()[:10]
    t = open(TPL, encoding='utf-8').read()
    k = t.index('/*DATA*/')
    s = t.rfind('<script', 0, k)
    page = t[:s] + f'<script src="data.js?v={v}"></script>\n' + t[s:k] + t[k + len('/*DATA*/'):]
    open(OUT, 'w', encoding='utf-8').write(page)
    print('index.html reconstruit :', len(page), 'caractères ; data.js :', len(data), 'caractères, dernière séance', raw['dates'][-1])


def main():
    raw = json.load(open(RAW, encoding='utf-8'))
    if '--check' in sys.argv:  # test de lecture seulement, rien n'est enregistré
        q = session(fetch()); print('Lecture OK :', len(q), 'valeurs reconnues sur', len(M)); 
        for n in ('BIAT', 'SFBT', 'TUNINDEX'): print(' ', n, q.get(n))
        if len(q) < 30: raise SystemExit('Lecture insuffisante.')
        return
    jour = os.path.join(ROOT, 'data', 'jour.json')
    if '--jour' in sys.argv:  # séance envoyée par la tâche programmée sur le PC
        if os.path.exists(jour):
            j = json.load(open(jour, encoding='utf-8'))
            if add_day(raw, j['date'], session_rows(j['rows'])):
                raw['maj'] = (dt.datetime.utcnow() + dt.timedelta(hours=1)).strftime('%Y-%m-%dT%H:%M')
                json.dump(raw, open(RAW, 'w', encoding='utf-8'), separators=(',', ':'), ensure_ascii=False)
            os.remove(jour)
        build(raw); return
    if '--build-only' not in sys.argv:
        day = (dt.datetime.utcnow() + dt.timedelta(hours=1)).date()  # heure de Tunis
        if '--date' in sys.argv: day = dt.date.fromisoformat(sys.argv[sys.argv.index('--date') + 1])
        if day.weekday() >= 5:
            print('Week-end : pas de séance.')
        elif add_day(raw, day.isoformat(), session(fetch())):
            raw['maj'] = (dt.datetime.utcnow() + dt.timedelta(hours=1)).strftime('%Y-%m-%dT%H:%M')  # heure exacte de la mise à jour (Tunis)
            json.dump(raw, open(RAW, 'w', encoding='utf-8'), separators=(',', ':'), ensure_ascii=False)
    build(raw)


if __name__ == '__main__':
    main()
