"""Actualités des sociétés cotées (Google Actualités), une fois par jour de bourse.

Pour chaque valeur : articles des 30 derniers jours qui citent la société, ton de chaque titre
(+1 plutôt bonne, -1 plutôt mauvaise, 0 neutre) et ton global (signe de bonnes - mauvaises).
Écrit data/news.json (dernier relevé) et ajoute le ton du jour à data/news_hist.json (historique,
pour pouvoir tester plus tard le critère « actualités » dans les scénarios).
"""
import json, os, re, time, unicodedata, urllib.parse, urllib.request, datetime as dt
from email.utils import parsedate_to_datetime
from html import unescape

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RAW = os.path.join(ROOT, 'data', 'raw.json')
OUT = os.path.join(ROOT, 'data', 'news.json')
HIST = os.path.join(ROOT, 'data', 'news_hist.json')
EXCLUS = {'TUNINDEX', 'TUNINDEX 20', 'SICAV PRO', 'SICAV OPP', 'PLACEM. DE TUNISIE', 'SPDIT SICAF', 'TUNINVEST-SICAR'}
ALIAS = {'BH': ['BH Bank'], 'BT': ['Banque de Tunisie'], 'STB': ['STB Bank'], 'STAR': ['STAR Assurances'], 'SAM': ['Société Atelier du Meuble'],
         'TPR': ['Tunisie Profilés Aluminium'], 'STA': ["Société Tunisienne d'Automobiles"], 'SFBT': ['Société Frigorifique et Brasserie'],
         'ATB': ['Arab Tunisian Bank'], 'BNA': ['Banque Nationale Agricole'], 'UIB': ['Union Internationale de Banques'], 'UBCI': ['UBCI banque'],
         'ATL': ['Arab Tunisian Lease'], 'SOTUVER': ['Sotuver'], 'ASSAD': ['Assad accumulateurs'], 'ARTES': ['Artes Renault'], 'SIAME': ['Siame'],
         'MPBS': ['MPBS'], 'STIP': ['STIP pneumatiques'], 'SITS': ['SITS immobilière'], 'UADH': ['UADH'], 'STS': ['Société Tunisienne du Sucre'],
         'CIL': ['Compagnie Internationale de Leasing'], 'BTE': ['Banque de Tunisie et des Emirats'], 'I.C.F.': ['ICF engrais'],
         'Delice Holding': ['Délice Holding', 'Délice'], 'POULINA G H': ['Poulina Group Holding', 'PGH'], 'SAH LILAS': ['SAH Lilas'],
         'LAND`OR': ["Land'Or"], 'TUNISIE LEASING ET FACTORING': ['Tunisie Leasing'], 'ONE TECH HOLDING': ['One Tech'], 'TELNET HOLDING': ['Telnet'],
         'ASSURANCES MAGHREBIA': ['Assurances Maghrebia']}
BON = re.compile(r"hausse|progress|croissance|amelior|record|bond|augment|dividende|distribu|solide|performan|succes|contrat|acquisition|expansion")
MAUVAIS = re.compile(r"baisse|recul|perte|deficit|chute|repli|degrad|difficult|sanction|suspens|litige|endettement|declin|crise|amende|retard")


def sans_accent(s):
    return ''.join(c for c in unicodedata.normalize('NFD', s) if unicodedata.category(c) != 'Mn').lower()


def ton(t):
    t = sans_accent(t); b, m = bool(BON.search(t)), bool(MAUVAIS.search(t))
    return 1 if b and not m else -1 if m and not b else 0


def lire(q):
    u = 'https://news.google.com/rss/search?' + urllib.parse.urlencode({'q': q, 'hl': 'fr', 'gl': 'TN', 'ceid': 'TN:fr'})
    req = urllib.request.Request(u, headers={'User-Agent': 'Mozilla/5.0 (EarnMoney actus)'})
    with urllib.request.urlopen(req, timeout=15) as r:
        xml = r.read().decode('utf-8', 'replace')
    out = []
    for it in re.findall(r'<item>(.*?)</item>', xml, re.S):
        g = lambda tag: unescape(re.sub(r'<!\[CDATA\[(.*?)\]\]>', r'\1', (re.search(rf'<{tag}[^>]*>(.*?)</{tag}>', it, re.S) or [None, ''])[1], flags=re.S)).strip()
        t, src = g('title'), g('source')
        if src and t.endswith(' - ' + src): t = t[:-(len(src) + 3)]
        try: d = int(parsedate_to_datetime(g('pubDate')).timestamp() * 1000)
        except Exception: d = 0
        out.append({'t': t, 'u': g('link'), 's': src, 'd': d})
    return out


def societe(nom):
    noms = [nom] + ALIAS.get(nom, [])
    cles = [re.sub(r'[^a-z0-9 ]+', ' ', sans_accent(n)).strip() for n in noms]
    limite = (time.time() - 30 * 86400) * 1000
    vus, items = set(), []
    for n in noms[:2]:
        lot = []
        for essai in range(3):  # Google limite le rythme (erreur 429) : on attend puis on réessaie
            try: lot = lire(f'"{n}" Tunisie'); break
            except Exception as e:
                print('  erreur', nom, e)
                if '429' not in str(e): break
                time.sleep(30 * (essai + 1))
        for x in lot:
            tt = ' ' + re.sub(r'[^a-z0-9 ]+', ' ', sans_accent(x['t'])) + ' '
            k = tt.strip()[:70]
            if not x['t'] or k in vus or x['d'] < limite: continue
            if not any(re.search(rf'(^|\s){re.escape(c)}(\s|$)', tt) for c in cles if len(c) >= 2): continue
            vus.add(k); items.append({**x, 'ton': ton(x['t'])})
        time.sleep(3)
    items.sort(key=lambda x: -x['d'])
    pos = sum(1 for x in items if x['ton'] > 0); neg = sum(1 for x in items if x['ton'] < 0)
    return {'ton': (pos > neg) - (neg > pos), 'n': len(items), 'pos': pos, 'neg': neg, 'top': items[:6]}


def main():
    raw = json.load(open(RAW, encoding='utf-8'))
    jour = raw['dates'][-1]
    res = {}
    for nom in raw['stocks']:
        if nom in EXCLUS: continue
        res[nom] = societe(nom)
        print(f"{nom}: {res[nom]['n']} articles, ton {res[nom]['ton']}")
    if sum(r['n'] for r in res.values()) == 0:
        raise SystemExit('Aucun article lu : Google Actualités ne répond pas, rien n’est enregistré.')
    json.dump({'date': jour, 't': int(time.time() * 1000), 'items': res}, open(OUT, 'w', encoding='utf-8'), ensure_ascii=False, separators=(',', ':'))
    h = json.load(open(HIST, encoding='utf-8')) if os.path.exists(HIST) else {}
    h[jour] = {n: r['ton'] for n, r in res.items() if r['ton']}
    json.dump(h, open(HIST, 'w', encoding='utf-8'), ensure_ascii=False, separators=(',', ':'), sort_keys=True)
    print('Enregistré pour la séance du', jour)


if __name__ == '__main__':
    main()
