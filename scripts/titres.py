#!/usr/bin/env python3
"""Earn Money (EM) - nombre de titres admis de chaque société (data/titres.json), mis à jour chaque mois depuis « La Lettre de la Bourse ».

Chaque mois (workflow « titres »), ce script :
  1. lit la page des éditions de la Bourse de Tunis et en relève les lettres mensuelles ;
  2. prend la plus récente DONT LE TABLEAU EST LISIBLE (certaines lettres ne sont que des images : elles sont sautées) ;
  3. si cette lettre est plus récente que celle déjà utilisée, lit le tableau « Activité et Indicateurs du mois par valeur » ;
  4. contrôle chaque nombre : capitalisation / titres doit redonner le cours de la fin du mois (à 15 % près), sinon l'ancienne valeur est gardée ;
  5. écrit data/titres.json et décrit ce qui a changé dans data/titres_rapport.txt (le workflow prévient alors l'administrateur sur son téléphone).
Aucune valeur n'est jamais remplacée par un chiffre non contrôlé.

Usage : python scripts/titres.py              (cherche la lettre la plus récente et lisible)
        python scripts/titres.py --pdf f.pdf  (lit un fichier donné : essai)
Dépendance : pypdf (installé par le workflow).
"""
import datetime as dt, io, json, os, re, sys, urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'scripts'))
from update import M  # code (mnémonique) -> nom de la valeur dans raw.json

OUT = os.path.join(ROOT, 'data', 'titres.json')
RAPPORT = os.path.join(ROOT, 'data', 'titres_rapport.txt')
ALERTE = os.path.join(ROOT, 'data', 'titres_alerte.flag')   # présent seulement si l'administrateur doit être prévenu (non versionné)
RAW = os.path.join(ROOT, 'data', 'raw.json')
BASE = 'https://tunis-stockexchange.com'
PAGE = BASE + '/editions-statistique'
UA = 'Mozilla/5.0 (EarnMoney titres)'
MOIS = ['janvier', 'fevrier', 'mars', 'avril', 'mai', 'juin', 'juillet', 'aout', 'septembre', 'octobre', 'novembre', 'decembre']
TOLERANCE = 0.15   # écart toléré entre capitalisation / titres et cours de fin de mois
LIGNE = re.compile(r'^(?P<nom>.+?)\s+(?P<isin>TN[0-9A-Z]{10})\s+[ABS]\s+\d+\s+(?P<mn>\S+)\s+(?:Continu|Fixing)\s+(?P<reste>.+)$')


def telecharger(url, delai=120):
    req = urllib.request.Request(url, headers={'User-Agent': UA})
    with urllib.request.urlopen(req, timeout=delai) as r:
        return r.read()


def sans_accents(s):
    return s.lower().replace('é', 'e').replace('è', 'e').replace('û', 'u').replace('ê', 'e').replace('ô', 'o')


def date_lettre(chemin):
    """(année, mois) d'une lettre d'après son adresse, ou None."""
    s = sans_accents(chemin.replace('%C3%A9', 'e').replace('%C3%BB', 'u').replace('%20', ' ').replace('_', ' ').replace('-', ' '))
    a = re.search(r'(20\d\d)', s.split('/')[-1]) or re.search(r'(20\d\d)', s)
    m = next((i + 1 for i, n in enumerate(MOIS) if n in s.split('/')[-1]), None)
    return (int(a.group(1)), m) if a and m else None


def lettres(html):
    liens = set(re.findall(r'/sites/default/files/[^"\' <>]*\.pdf', html))
    out = []
    for l in liens:
        nom = sans_accents(l.split('/')[-1].replace('%20', ' ').replace('%C3%A9', 'e').replace('%C3%BB', 'u'))
        # une lettre mensuelle : « …lettre_mensuelle… » ou un nom du type « Avril 2026_0.pdf » (rien d'autre : ni bulletin, ni semaine boursière, ni étude)
        if ('lettre' in nom or re.match(r'^(%s)[ _-]*20\d\d(_\d)?\.pdf$' % '|'.join(MOIS), nom)) and 'semaine' not in nom and 'bull' not in nom:
            d = date_lettre(l)
            if d:
                out.append((d, l))
    return sorted(out, reverse=True)


def nombre(x):
    return int(re.sub(r'[^\d]', '', x))


DERNIER = {}  # octets du dernier PDF lu avec succès
EXTRA2 = {}  # nom -> capitalisation flottante (millions de dinars)
EXTRA = {}   # nom -> (titres émis, part de la capitalisation en %, flottant en %)


def lire_tableau(pdf_octets):
    """{nom de la valeur dans raw.json: (titres admis, capitalisation en MD)} ; None si le PDF n'a pas de texte lisible."""
    from pypdf import PdfReader
    r = PdfReader(io.BytesIO(pdf_octets))
    DERNIER['pdf'] = pdf_octets
    lignes = []
    for p in r.pages:
        t = (p.extract_text() or '').replace('\xa0', '\u00a0')
        lignes += [l for l in t.split('\n') if re.search(r'\sTN[0-9A-Z]{10}\s', l)]
    if len(lignes) < 40:
        return lire_nouveau_format(r)
    if '--debug' in sys.argv:
        for l in lignes:
            if 'MAGHREBIA' in l.upper() or ' AMV ' in l: print('DEBUG', repr(l[:170]))
    par_isin = {}
    for l in lignes:
        m = LIGNE.match(l.strip())
        if not m or m['nom'].strip().lower() == 'total':
            continue
        jet = m['reste'].replace('\u00a0', '').split()   # séparateur des milliers retiré : chaque nombre devient un seul mot
        try:
            emis, admis, cap = nombre(jet[0]), nombre(jet[1]), float(jet[3].replace(',', '.'))
            part = float(jet[4].replace(',', '.'))
            flot = float(jet[6]) if len(jet) > 6 and jet[5] == '%' and jet[6].isdigit() else None
        except (IndexError, ValueError):
            continue
        # une ligne de secteur (BANQUES, ASSURANCE...) reprend le code de sa première valeur avec les totaux du secteur :
        # pour un même code, la vraie valeur est la ligne qui a le plus petit nombre de titres
        if m['mn'] not in par_isin or admis < par_isin[m['mn']][1]:
            par_isin[m['mn']] = (m['mn'], admis, cap, emis, part, flot)
    res = {}
    for mn, admis, cap, emis, part, flot in par_isin.values():
        if mn not in M and '--debug' in sys.argv: print('DEBUG code inconnu', mn, admis)
        nom = M.get(mn)
        if nom:
            res[nom] = (admis, cap)
            EXTRA[nom] = (emis, part, flot)
    return res


LIGNE2 = re.compile(r'^(?P<isin>TN[0-9A-Z]{10})\s+(?P<mn>\S+)\s+[ABS]\s+\d+\s+(?:Continu|Fixing)\s+(?P<reste>.+)$')


def lire_nouveau_format(r):
    """Lettres récentes (à partir de mai 2026) : le texte existe mais la mise en page change.
    Chaque ligne : ISIN, mnémonique, compartiment, groupe, mode, titres admis, capitalisation (MD), part en %, ... puis le nom collé à la fin.
    None si on ne reconnaît pas assez de lignes."""
    par_mn = {}
    for p in r.pages:
        for l in (p.extract_text() or '').replace('\xa0', ' ').split('\n'):
            m = LIGNE2.match(l.strip())
            if not m:
                continue
            jet = m['reste'].split()
            try:
                i, adm = 1, jet[0]
                while i < len(jet) and re.fullmatch(r'\d{3}', jet[i]):
                    adm += jet[i]
                    i += 1
                cap = ''
                while ',' not in jet[i]:
                    cap += jet[i]
                    i += 1
                cap += jet[i]
                part = float(jet[i + 1].replace('%', '').replace(',', '.'))
                admis, capi = int(adm), float(cap.replace(',', '.'))
                mf = re.search(r'\b\d+,\d{3}\s+(\d{2,3})\s+(\d[\d ]*,\d{2})\s', ' '.join(jet))   # cours de clôture, flottant en %, capitalisation flottante
                flot = float(mf[1]) if mf and int(mf[1]) % 10 == 0 and 10 <= int(mf[1]) <= 100 else None
                capfl = float(mf[2].replace(' ', '').replace(',', '.')) if flot is not None else None
            except (IndexError, ValueError):
                continue
            if admis > 0 and (m['mn'] not in par_mn or admis < par_mn[m['mn']][1]):
                par_mn[m['mn']] = (m['mn'], admis, capi, part, flot, capfl)
    res = {}
    for mn, admis, capi, part, flot, capfl in par_mn.values():
        nom = M.get(mn)
        if nom:
            res[nom] = (admis, capi)
            EXTRA[nom] = (None, part, flot)
            if capfl is not None: EXTRA2[nom] = capfl
    return res if len(res) >= 40 else None


SECTEURS = {'CHIMIE', 'DISTRIBUTION', 'BANQUES', 'SERVICES FINANCIERS', 'MATIERES PREMIERES', 'BATIMENT ET MATERIAUX DE CONSTRUCTION',
            'ASSURANCE', 'SANTE', 'AGRO ALIMENTAIRE ET BOISSONS', 'PETROLE ET GAZ', 'BIENS ET SERVICES INDUSTRIELS', 'TELECOMMUNICATIONS',
            'PRODUITS MENAGERS ET DE SOIN PERSONNEL', 'AUTOMOBILES ET EQUIPEMENTIERS', 'TECHNOLOGIE', 'VOYAGE ET LOISIRS'}


def _decouper(tokens):
    """Toutes les façons de lire une suite de mots comme un seul nombre avec séparateur de milliers ; renvoie la valeur ou None."""
    if not tokens or not re.fullmatch(r'\d{1,3}', tokens[0]) or any(not re.fullmatch(r'\d{3}', x) for x in tokens[1:]):
        return None
    return int(''.join(tokens))


def lire_etrangers(pdf_octets, titres, cours):
    """Page « Participation étrangère » : {nom: (titres détenus par les étrangers au 30/11, part en %)} pour les valeurs reconnues.
    titres : {nom: titres admis} ; cours : {nom: cours de fin de mois}. Une ligne = nom, 31/12, part, acquisitions, cessions, titres admis,
    titres détenus, capitalisation, détenue par les étrangers, part. Le nombre de titres admis sert à reconnaître la valeur."""
    from pypdf import PdfReader
    r = PdfReader(io.BytesIO(pdf_octets))
    res = {}
    actif = False
    for p in r.pages:
        t = (p.extract_text() or '')
        debut = t.split('\n')[0] if t else ''
        if 'Participation' in debut:
            actif = True
        elif debut.startswith('Instruments') or debut.startswith('Marché'):
            actif = False
        if not actif:
            continue
        for l in t.split('\n'):
            mots = l.replace('\xa0', ' ').split()
            if len(mots) < 6 or sum(1 for x in mots if x == '%' or x.endswith('%')) < 1 and '–' not in mots:
                continue
            nom_l = ' '.join(x for x in mots[:6] if not re.search(r'\d|–', x)).upper()
            if nom_l.strip() in SECTEURS:
                continue
            fin = ' '.join(mots)
            for nom, admis in titres.items():
                g = f'{admis:,}'.replace(',', ' ')
                i = fin.find(' ' + g + ' ')
                if i < 0 or not cours.get(nom):
                    continue
                suite = fin[i + len(g) + 2:].split()
                # suite = titres détenus, capitalisation, capitalisation détenue, part
                if suite and (suite[-1] == '%' or suite[-1] == '–'):
                    part = suite[-2] if suite[-1] == '%' else None
                    corps = suite[:-2] if suite[-1] == '%' else suite[:-1]
                else:
                    continue
                best, ecart = None, 0.3   # tolérance large : le cours de fin de mois de nos valeurs très peu échangées peut être ancien
                # la capitalisation vaut admis x cours de fin de mois : on repère les mots qui la forment
                for a in range(0, len(corps) + 1):
                    for b in range(a + 1, len(corps) + 1):
                        capi = _decouper(corps[a:b])
                        if capi and abs(capi / (admis * cours[nom]) - 1) < ecart:
                            gauche, droite = corps[:a], corps[b:]
                            g_ = 0 if gauche in ([], ['–']) else _decouper(gauche)
                            d_ = 0 if droite in ([], ['–']) else _decouper(droite)
                            if g_ is not None and d_ is not None and g_ <= admis:
                                best, ecart = g_, abs(capi / (admis * cours[nom]) - 1)
                if best is not None:
                    pc = float(part.replace(',', '.')) if part else 0.0
                    if best == 0 or abs(best / admis * 100 - pc) < 0.06 or pc == 0.0:
                        res[nom] = (best, pc)
                    break
    return res


def cours_fin(raw, annee, mois):
    fin = f'{annee:04d}-{mois:02d}-31'
    k = max((i for i, d in enumerate(raw['dates']) if d <= fin), default=None)
    return k


def main():
    cur = json.load(open(OUT, encoding='utf-8')) if os.path.exists(OUT) else {'titres': {}}
    raw = json.load(open(RAW, encoding='utf-8'))
    deja = tuple(cur.get('lettre_date') or (0, 0))
    rapport = []
    aujourdhui = dt.datetime.now(dt.timezone.utc).strftime('%Y-%m-%d')
    notifier = False
    top = None
    if os.path.exists(ALERTE):
        os.remove(ALERTE)
    if '--pdf' in sys.argv:
        choix = [((0, 0), None)]
        pdf = open(sys.argv[sys.argv.index('--pdf') + 1], 'rb').read()
        dl = tuple(map(int, sys.argv[sys.argv.index('--date') + 1].split('-'))) if '--date' in sys.argv else (2026, 4)
        tab = lire_tableau(pdf)
        trouve = (dl, 'fichier local', tab)
    else:
        html = telecharger(PAGE).decode('utf-8', 'replace')
        trouve = None
        for d, l in lettres(html):
            top = top or d
            if d <= deja:
                break
            try:
                tab = lire_tableau(telecharger(BASE + l))
            except Exception as e:
                rapport.append(f'Lettre {d[1]:02d}/{d[0]} : téléchargement ou lecture impossible ({str(e)[:80]}).')
                continue
            if tab is None or len(tab) < 40:
                rapport.append(f'Lettre {d[1]:02d}/{d[0]} : je n’ai pas pu la lire (image sans texte, ou mise en page que le script ne connaît pas) : elle est sautée.')
                continue
            trouve = (d, BASE + l, tab)
            break
    if not trouve:
        if top and top > deja and cur.get('dernier_illisible') != list(top):
            # une nouvelle lettre est parue mais ne se lit pas : on prévient une seule fois pour cette lettre
            notifier = True
            cur['dernier_illisible'] = list(top)
            json.dump(cur, open(OUT, 'w', encoding='utf-8'), ensure_ascii=False, indent=0)
            rapport.append(f'La lettre {top[1]:02d}/{top[0]} est parue mais je n’ai pas pu la lire (image, ou mise en page nouvelle) : les nombres de titres ne sont pas mis à jour. Envoie-moi le PDF si tu veux que je les relève.')
        cur['verif'] = aujourdhui   # dernière vérification (affichée dans la page Apprenti)
        json.dump(cur, open(OUT, 'w', encoding='utf-8'), ensure_ascii=False, indent=0)
        rapport.append('Aucune lettre plus récente et lisible : les nombres de titres restent ceux de la lettre du %02d/%d.' % (deja[1], deja[0]) if deja != (0, 0) else 'Aucune lettre lisible.')
        open(RAPPORT, 'w', encoding='utf-8').write('\n'.join(rapport) + '\n')
        if notifier:
            open(ALERTE, 'w').write('1')
        print('\n'.join(rapport))
        return
    d, url, tab = trouve
    k = cours_fin(raw, *d)
    titres = dict(cur.get('titres', {}))
    emis_d, part_d, flot_d = dict(cur.get('emis', {})), dict(cur.get('part_cap', {})), dict(cur.get('flottant', {}))
    changes, refuses = [], []
    for nom, (admis, cap) in sorted(tab.items()):
        if nom not in raw['stocks'] or k is None:
            continue
        px = raw['stocks'][nom]['c'][k]
        if not px or abs((cap * 1e6 / admis) / px - 1) > TOLERANCE:
            # capitalisation / titres ne redonne pas le cours : on n'accepte pas ce chiffre
            if titres.get(nom) != admis:
                refuses.append(f'{nom} : {admis:,} titres lus, mais capitalisation / titres = {cap * 1e6 / admis:.2f} DT contre un cours de {px} : non retenu.'.replace(',', ' '))
            continue
        if nom not in titres:
            changes.append(f'{nom} : nouvelle valeur, {admis:,} titres.'.replace(',', ' '))
        elif titres[nom] != admis:
            changes.append(f'{nom} : {titres[nom]:,} → {admis:,} titres.'.replace(',', ' '))
        ancien = titres.get(nom)
        titres[nom] = admis
        e, pt, fl = EXTRA.get(nom, (None, None, None))
        if e:
            emis_d[nom] = e
        elif ancien is not None and ancien != admis:
            # cette mise en page ne donne pas les titres émis : si on les croyait égaux aux admis, ils suivent ; sinon ils sont à vérifier
            if emis_d.get(nom) == ancien:
                emis_d[nom] = admis
            else:
                emis_d.pop(nom, None)
                changes.append(f'{nom} : titres émis à vérifier (cette lettre ne les donne pas).')
        if pt is not None: part_d[nom] = pt
        if fl is not None: flot_d[nom] = fl
    capfl_d, etr_d = dict(cur.get('cap_flottante', {})), dict(cur.get('etrangers', {}))
    for nom in titres:
        if nom in EXTRA2 and nom in tab and titres[nom] == tab[nom][0]:
            capfl_d[nom] = EXTRA2[nom]
    try:
        cours = {n: raw['stocks'][n]['c'][k] for n in titres if n in raw['stocks'] and k is not None}
        for nom, (det, pc) in lire_etrangers(DERNIER['pdf'], titres, cours).items():
            etr_d[nom] = {'titres': det, 'part': pc}
    except Exception as e:
        rapport.append(f'Participation des étrangers non relevée ({str(e)[:80]}).')
    cur.update({'cap_flottante': dict(sorted(capfl_d.items())), 'etrangers': dict(sorted(etr_d.items())), 'etrangers_date': list(d), 'emis': dict(sorted(emis_d.items())), 'part_cap': dict(sorted(part_d.items())), 'flottant': dict(sorted(flot_d.items())), 'source': f'La Lettre de la Bourse {d[1]:02d}/{d[0]} (colonne Titres admis du tableau « Activité et Indicateurs du mois par valeur »)',
                'lettre_date': list(d), 'titres': dict(sorted(titres.items())),
                'verifie': 'capitalisation / titres = cours de fin de mois, à 15 % près, pour chaque valeur retenue',
                'maj': aujourdhui, 'verif': aujourdhui})
    rapport.append(f'Lettre {d[1]:02d}/{d[0]} lue : {len(tab)} valeurs, {len(changes)} changement(s), {len(refuses)} chiffre(s) non retenu(s).')
    rapport += changes + refuses
    if '--pdf' in sys.argv and '--ecrire' not in sys.argv:
        print('\n'.join(rapport))
        print('valeurs retenues :', len(titres))
        return
    cur.pop('dernier_illisible', None)
    json.dump(cur, open(OUT, 'w', encoding='utf-8'), ensure_ascii=False, indent=0)
    open(RAPPORT, 'w', encoding='utf-8').write('\n'.join(rapport) + '\n')
    if changes or refuses:
        open(ALERTE, 'w').write('1')
    print('\n'.join(rapport))


if __name__ == '__main__':
    main()
