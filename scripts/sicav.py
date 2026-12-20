#!/usr/bin/env python3
"""Cours de SICAV PRO (SICAV PROSPERITY) et SICAV OPP (SICAV OPPORTUNITY) : valeurs liquidatives officielles du CMF.

Ces deux SICAV n'ont pas de vrai cours en séance : la source des cours reste figée. Le CMF publie chaque jour de séance un fichier Excel
(page https://www.cmf.tn/valeurs-liquidatives-des-titres-opcvm). Ce script, lancé chaque soir par la mise à jour automatique :
  1. lit la page du CMF et repère les fichiers des dernières séances ;
  2. lit dans chaque fichier la ligne des deux SICAV (dernière colonne = valeur liquidative de la date du fichier) ;
  3. corrige data/raw.json pour les 10 dernières séances SANS échange (volume nul) : cours, plus haut et plus bas = valeur liquidative.
Il est sans risque à relancer (même résultat). Si le CMF n'a pas encore publié le fichier du jour, le cours reste celui de la veille
et le script le dira ; la séance suivante le rattrape. Sortie 1 si la dernière séance n'a pas pu être mise à jour.
Option --essai : lit et affiche tout, n'écrit rien (test depuis le serveur de GitHub).
Bibliothèque standard seulement.
"""
import json, os, re, sys, zipfile, io, urllib.request
import xml.etree.ElementTree as ET
from decimal import Decimal, ROUND_HALF_UP

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RAW = os.path.join(ROOT, 'data', 'raw.json')
PAGE = 'https://www.cmf.tn/valeurs-liquidatives-des-titres-opcvm'
SICAV = {'SICAV PRO': 'SICAV PROSPERITY', 'SICAV OPP': 'SICAV OPPORTUNITY'}
MOIS = {'janvier': 1, 'fevrier': 2, 'mars': 3, 'avril': 4, 'mai': 5, 'juin': 6, 'juillet': 7, 'aout': 8, 'septembre': 9, 'octobre': 10, 'novembre': 11, 'decembre': 12}
DERNIERES = 10          # nombre de dernières séances revérifiées à chaque passage
ECART_MAX = 0.05        # variation maximale plausible d'une séance à l'autre (5 %) : au-delà, on n'écrit rien


def lire(url, binaire=False):
    rq = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0 (compatible; EM-mise-a-jour)'})
    with urllib.request.urlopen(rq, timeout=40) as r:
        b = r.read()
    return b if binaire else b.decode('utf-8', 'replace')


def sans_accent(s):
    import unicodedata
    return ''.join(c for c in unicodedata.normalize('NFD', s.lower()) if unicodedata.category(c) != 'Mn')


def liens(html):
    """{date ISO: url du fichier} d'après les liens « vl_du_<jour>_<mois>_<année>.xlsx » de la page."""
    out = {}
    for m in re.finditer(r'href="([^"]*?vl_du_(\d+|1er)_([a-zA-Z\u00c0-\u017f]+)_(\d{4})\.xlsx)"', html):
        u, j, mo, a = m.groups()
        mo = MOIS.get(sans_accent(mo))
        if not mo:
            continue
        j = 1 if j == '1er' else int(j)
        url = u if u.startswith('http') else 'https://www.cmf.tn' + (u if u.startswith('/') else '/' + u)
        out[f'{int(a):04d}-{mo:02d}-{j:02d}'] = url
    return out


NOMS_MOIS = ['janvier', 'fevrier', 'mars', 'avril', 'mai', 'juin', 'juillet', 'aout', 'septembre', 'octobre', 'novembre', 'decembre']


def url_directe(dt):
    """Adresse du fichier d'une séance, construite d'après le modèle observé : vl_du_18_decembre_2026.xlsx (« 1er » pour le premier du mois)."""
    a, m, j = int(dt[:4]), int(dt[5:7]), int(dt[8:])
    return f'https://www.cmf.tn/sites/default/files/pdfs/epargne/vl/vl_du_{"1er" if j == 1 else j}_{NOMS_MOIS[m - 1]}_{a}.xlsx'


def valeurs_fichier(octets):
    """{nom SICAV: valeur liquidative de la date du fichier} : dernier nombre de la ligne de la SICAV."""
    z = zipfile.ZipFile(io.BytesIO(octets))
    ns = {'m': 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'}
    ss = []
    if 'xl/sharedStrings.xml' in z.namelist():
        for si in ET.fromstring(z.read('xl/sharedStrings.xml')).findall('m:si', ns):
            ss.append(''.join(t.text or '' for t in si.iter('{%s}t' % ns['m'])))
    out = {}
    for nom in sorted(n for n in z.namelist() if re.match(r'xl/worksheets/sheet\d+\.xml', n)):
        for row in ET.fromstring(z.read(nom)).iter('{%s}row' % ns['m']):
            cells = []
            for c in row.findall('m:c', ns):
                v = c.find('m:v', ns)
                if v is None or v.text is None:
                    continue
                cells.append(ss[int(v.text)] if c.get('t') == 's' else v.text)
            txt = ' '.join(x for x in cells if not re.fullmatch(r'-?[\d.]+(E-?\d+)?', x))
            for cle, long in SICAV.items():
                if long in txt.upper() and cle not in out:
                    nb = [x for x in cells if re.fullmatch(r'-?\d+(\.\d+)?', x)]
                    if nb:
                        out[cle] = Decimal(nb[-1])
    return out


def main():
    brut = open(RAW, encoding='utf-8').read(); raw = json.loads(brut); d = raw['dates']
    L = len(d) - 1
    cibles = d[-DERNIERES:]
    L_ = {}
    try:
        html = lire(PAGE)
        L_ = liens(html)
        if not L_:
            print('SICAV : page du CMF lue (', len(html), 'caractères) mais aucun lien repéré ; début :', re.sub(r'\s+', ' ', html[:200]))
    except Exception as e:
        print('SICAV : page du CMF illisible :', e, '; essai direct des adresses des fichiers')
    print('SICAV : fichiers du CMF repérés sur la page :', len(L_), '(dernier :', max(L_) if L_ else '-', ')')
    changes = 0; manque = []
    for dt in cibles:
        i = d.index(dt)
        todo = [n for n in SICAV if n in raw['stocks'] and not (raw['stocks'][n]['v'][i] or 0)]
        if not todo:
            continue
        try:
            vals = None
            for u in ([L_[dt]] if dt in L_ else []) + [url_directe(dt)]:
                try:
                    vals = valeurs_fichier(lire(u, True)); break
                except Exception as e:
                    err = e
            if vals is None:
                print('SICAV :', dt, 'fichier introuvable :', err); manque.append(dt); continue
        except Exception as e:
            print('SICAV :', dt, 'fichier illisible :', e); manque.append(dt); continue
        for n in todo:
            if n not in vals:
                print('SICAV :', dt, n, 'absente du fichier'); continue
            nouv = float(vals[n].quantize(Decimal('0.001'), rounding=ROUND_HALF_UP))
            s = raw['stocks'][n]
            prec = next((s['c'][k] for k in range(i - 1, -1, -1) if s['c'][k] is not None), None)
            if prec and abs(nouv / prec - 1) > ECART_MAX:
                print('SICAV :', dt, n, f'valeur {nouv} trop éloignée de {prec} : ignorée'); continue
            if s['c'][i] != nouv or s['h'][i] != nouv or s['l'][i] != nouv:
                print('SICAV :', dt, n, s['c'][i], '->', nouv); changes += 1
                s['c'][i] = s['h'][i] = s['l'][i] = nouv
    if changes and '--essai' not in sys.argv:
        txt = json.dumps(raw, separators=(',', ':'), ensure_ascii=False)
        open(RAW, 'w', encoding='utf-8').write(txt + ('\n' if brut.endswith('\n') else ''))
    print('SICAV :', changes, 'valeur(s) mise(s) à jour' + (' ; fichier du CMF pas encore publié pour : ' + ', '.join(manque) if manque else ''))
    if d[L] in manque:
        print('::warning::SICAV : la dernière séance n’a pas pu être mise à jour (le cours reste celui de la veille) ; elle sera rattrapée à la séance suivante.')
        sys.exit(1)


if __name__ == '__main__':
    main()
