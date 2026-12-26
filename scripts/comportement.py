#!/usr/bin/env python3
"""Earn Money (EM) - Apprenti : comportement des intervenants d'après le carnet d'ordres de Tunisie Valeurs.

Chaque soir, après l'ajout de la séance du jour à data/raw.json :
  1. lit les relevés du carnet de la séance (table carnet_seance, clé de service) et en tire, pour chaque valeur, des SIGNAUX :
       - pression achat / vente : (quantité à l'achat - quantité à la vente) / (somme), moyenne sur la séance ;
       - gros ordre : quantité au meilleur prix >= 2 fois le volume médian quotidien de la valeur, présent dans au moins 30 % des relevés ;
       - titre collé au seuil haut ou bas à la fin de la séance ;
  2. garde ces signaux dans data/comportement.json (un jour = une entrée, jamais effacée) ;
  3. REFAIT l'évaluation sur TOUT l'historique : pour chaque signal, le cours a-t-il monté ou baissé à la séance suivante ?
     (taux de réussite dans le sens du signal, et dans le sens inverse, rendement moyen).
Rien ne modifie le score de l'application : c'est une mesure, qui devient fiable avec les semaines de relevés.

Usage : python scripts/comportement.py                          (séance du jour, relevés lus dans Supabase)
        python scripts/comportement.py --jour 2026-12-25        (une autre séance)
        python scripts/comportement.py --releves fichier.json   (test : relevés lus dans un fichier [{"at":..., "rows":[...]}])
Aucune dépendance. Simulateur pédagogique, pas un conseil en investissement.
"""
import datetime as dt, json, os, statistics, sys, urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RAW = os.path.join(ROOT, 'data', 'raw.json')
OUT = os.path.join(ROOT, 'data', 'comportement.json')
TITRES = os.path.join(ROOT, 'data', 'titres.json')   # nombre de titres admis de chaque valeur (lettre mensuelle de la Bourse de Tunis)
SB_URL = 'https://ddlpozknvfrmnzvoloqv.supabase.co'

try:
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from lettre import INDICES as EXCLUS
except Exception:
    EXCLUS = ()
SEUIL_PRESSION = 0.30     # pression moyenne à partir de laquelle on parle d'acheteurs (ou de vendeurs) dominants
MIN_RELEVES = 5           # relevés valides minimum dans la séance
RATIO_GROS = 2.0          # un « gros ordre » : au moins 2 fois le volume médian quotidien
PART_GROS = 0.30          # ... présent dans au moins 30 % des relevés
PROCHE_SEUIL = 0.01       # collé au seuil : à moins de 1 %
LISTE_MAX = 300           # détail des cas gardé dans le fichier : les 300 plus récents par signal et par segment
ECART_PRUDENT = 0.005     # profil « prudent » : son ordre est placé à 0,5 % ou plus du dernier cours (il attend un meilleur prix)
STABLE = 0.003            # variation inférieure à 0,3 % : séance suivante jugée « stable »
SIGNAUX = {
    'P+': 'Acheteurs dominants dans le carnet', 'P-': 'Vendeurs dominants dans le carnet',
    'G+': 'Gros ordre à l’achat', 'G-': 'Gros ordre à la vente',
    'H': 'Titre collé au seuil haut', 'B': 'Titre collé au seuil bas',
}
# Segmentation : chaque valeur est rangée chaque soir dans UN segment de comportement (du plus fort au plus faible signal)
SEGMENTS = [
    ('bloque_haut', 'Collées au seuil haut', 1), ('bloque_bas', 'Collées au seuil bas', -1),
    ('accum', 'Accumulation : acheteurs et gros ordres', 1), ('achat', 'Acheteurs en tête', 1),
    ('distrib', 'Distribution : vendeurs et gros ordres', -1), ('vente', 'Vendeurs en tête', -1),
    ('gros', 'Gros ordre isolé', 0), ('equilibre', 'Équilibrées', 0),
]
NOM_SEG = {k: n for k, n, _ in SEGMENTS}
SENS_SEG = {k: s for k, _, s in SEGMENTS}


def segment(sig):
    if 'H' in sig: return 'bloque_haut'
    if 'B' in sig: return 'bloque_bas'
    if 'P+' in sig and 'G+' in sig: return 'accum'
    if 'P-' in sig and 'G-' in sig: return 'distrib'
    if 'P+' in sig: return 'achat'
    if 'P-' in sig: return 'vente'
    if 'G+' in sig or 'G-' in sig: return 'gros'
    return 'equilibre'


# Profils d'intervenants ESTIMÉS à partir du carnet (on ne voit pas qui passe l'ordre, seulement comment il est placé) :
#   prudent : ordre placé loin du cours (patient), quantité normale ; décidé : ordre collé au cours (il veut être exécuté) ;
#   risqué : gros ordre (>= 2 fois le volume médian) ou ordre au seuil (haut côté achat, bas côté vente).
PROFILS = {'prudent': 'prudents', 'decide': 'décidés', 'risque': 'risqués'}
NOM_PROFIL = {f'{c}:{k}': f"{'Acheteurs' if c == 'A' else 'Vendeurs'} {n}" for c in 'AV' for k, n in PROFILS.items()}


def profil(cote, qte, prix, dernier, med, seuil):
    """Profil d'un ordre du carnet (cote 'A' achat ou 'V' vente) : prudent, decide ou risque."""
    gros = med > 0 and qte >= RATIO_GROS * med
    if cote == 'A':
        if gros or (seuil > 0 and dernier >= seuil * (1 - PROCHE_SEUIL)): return 'risque'
        return 'prudent' if prix <= dernier * (1 - ECART_PRUDENT) else 'decide'
    if gros or (seuil > 0 and dernier <= seuil * (1 + PROCHE_SEUIL)): return 'risque'
    return 'prudent' if prix >= dernier * (1 + ECART_PRUDENT) else 'decide'


def dominant(L):
    return max(set(L), key=L.count) if L else None


SENS = {'P+': 1, 'P-': -1, 'G+': 1, 'G-': -1, 'H': 1, 'B': -1}   # sens annoncé par le signal


def num(x):
    try:
        return float(str(x if x is not None else '').replace('\u202f', '').replace('\xa0', '').replace(' ', '').replace(',', '.'))
    except ValueError:
        return 0.0


def lire_releves(jour):
    key = os.environ.get('SUPABASE_SECRET_KEY', '').strip()
    if not key:
        raise SystemExit('Secret SUPABASE_SECRET_KEY manquant.')
    out, debut = [], 0
    while True:
        url = f'{SB_URL}/rest/v1/carnet_seance?select=at,rows&jour=eq.{jour}&order=at.asc&limit=200&offset={debut}'
        req = urllib.request.Request(url, headers={'apikey': key, 'Authorization': 'Bearer ' + key, 'Accept': 'application/json', 'User-Agent': 'EarnMoney-comportement/1.0'})
        with urllib.request.urlopen(req, timeout=120) as r:
            lot = json.loads(r.read().decode())
        out += lot
        if len(lot) < 200:
            return out
        debut += 200


def signaux_du_jour(releves, raw, i):
    """Signaux par valeur pour la séance d'indice i de raw.json. Ligne de carnet :
    [nom, marché, QtéA, achat, vente, QtéV, dernier, QtéE, var %, CQtéE, seuilBas, seuilHaut, veille, cmp, min, max]."""
    stocks = raw['stocks']
    try:
        titres = json.load(open(TITRES, encoding='utf-8')).get('titres', {})
    except (OSError, ValueError):
        titres = {}
    par = {}
    for rel in releves:
        for t in rel.get('rows') or []:
            nom = str(t[0]).strip()
            if nom not in stocks or nom in EXCLUS or nom.startswith(('TUNINDEX', 'SICAV')) or len(t) < 12 or str(t[1]) == 'Indice':
                continue
            qa, a, v, qv = num(t[2]), num(t[3]), num(t[4]), num(t[5])
            if qa > 0 and qv > 0 and a > 0 and v > 0:
                par.setdefault(nom, []).append((qa, a, v, qv, num(t[6]), num(t[10]), num(t[11])))
    res = {}
    for nom, L in par.items():
        if len(L) < MIN_RELEVES:
            continue
        pres = [(qa - qv) / (qa + qv) for qa, a, v, qv, *_ in L]
        pm = sum(pres) / len(pres)
        ecart = sum((v - a) / a for qa, a, v, qv, *_ in L) / len(L)
        vols = [x for x in stocks[nom]['v'][max(0, i - 20):i] if x and x > 0]
        med = statistics.median(vols) if vols else 0
        gros_a = sum(1 for qa, a, v, qv, *_ in L if med > 0 and qa >= RATIO_GROS * med and qa > qv)
        gros_v = sum(1 for qa, a, v, qv, *_ in L if med > 0 and qv >= RATIO_GROS * med and qv > qa)
        dernier, bas, haut = L[-1][4], L[-1][5], L[-1][6]
        pa = dominant([profil('A', qa, a, d_, med, h_) for qa, a, v, qv, d_, b_, h_ in L if d_ > 0])
        pv = dominant([profil('V', qv, v, d_, med, b_) for qa, a, v, qv, d_, b_, h_ in L if d_ > 0])
        qmax = max(max(qa, qv) for qa, a, v, qv, *_ in L)
        cote = 'A' if max(qa for qa, a, v, qv, *_ in L) >= max(qv for qa, a, v, qv, *_ in L) else 'V'
        sig = []
        if pm >= SEUIL_PRESSION: sig.append('P+')
        if pm <= -SEUIL_PRESSION: sig.append('P-')
        if gros_a / len(L) >= PART_GROS and gros_a >= gros_v: sig.append('G+')
        if gros_v / len(L) >= PART_GROS and gros_v > gros_a: sig.append('G-')
        if dernier > 0 and haut > 0 and dernier >= haut * (1 - PROCHE_SEUIL): sig.append('H')
        if dernier > 0 and bas > 0 and dernier <= bas * (1 + PROCHE_SEUIL): sig.append('B')
        nt = titres.get(nom)
        pc = round(qmax / nt, 5) if nt else None                 # plus gros ordre en part du capital
        capi = nt * dernier / 1e6 if nt and dernier > 0 else None  # capitalisation en millions de dinars
        taille = None if capi is None else 'G' if capi >= 1000 else 'M' if capi >= 200 else 'P'
        res[nom] = {'pc': pc, 'tl': taille, 'p': round(pm, 3), 'e': round(ecart, 4), 'n': len(L), 'ga': round(gros_a / len(L), 2), 'gv': round(gros_v / len(L), 2), 's': sig, 'g': segment(sig), 'pa': pa, 'pv': pv, 'q': int(qmax), 'sq': cote, 'm': int(med)}
    return res


def profils_volume(releves, raw, i):
    """Profils prudent / décidé / risqué de CHAQUE valeur pour la séance, pondérés par le volume échangé entre deux relevés.
    Seuils propres à la valeur : prudent = ordre éloigné du dernier cours d'au moins 2 fois son écart habituel (au moins 1 pas de cotation) ;
    risqué = quantité en attente >= 2 fois sa quantité habituelle, ou prix collé au seuil (1 %). Résultat : {nom: {'A':{...},'V':{...},'vol':int,'stable':{...}}}."""
    stocks = raw['stocks']
    par = {}
    for rel in releves:
        for t in rel.get('rows') or []:
            nom = str(t[0]).strip()
            if nom not in stocks or nom in EXCLUS or nom.startswith(('TUNINDEX', 'SICAV')) or len(t) < 12 or str(t[1]) == 'Indice':
                continue
            par.setdefault(nom, []).append((rel.get('at'), num(t[2]), num(t[3]), num(t[4]), num(t[5]), num(t[6]), num(t[9]), num(t[10]), num(t[11])))
    res = {}
    for nom, pts in par.items():
        pts.sort(key=lambda x: str(x[0]))
        if len(pts) < MIN_RELEVES:
            continue
        vol = [0.0] + [max(0.0, pts[k][6] - pts[k - 1][6]) for k in range(1, len(pts))]
        chg = 0
        for k in range(1, len(pts)):
            if pts[k][5] and pts[k][5] != pts[k - 1][5]:
                chg = k
        dA = [(q[5] - q[2]) / q[5] for q in pts if q[5] and q[2]]
        dV = [(q[3] - q[5]) / q[5] for q in pts if q[5] and q[3]]
        px = [q[5] for q in pts if q[5]]
        if not px:
            continue
        pas = 0.05 / statistics.median(px)
        seuil = {'A': max(pas, 2 * statistics.median(dA)) if dA else ECART_PRUDENT, 'V': max(pas, 2 * statistics.median(dV)) if dV else ECART_PRUDENT}
        medq = {'A': statistics.median([q[1] for q in pts if q[1]] or [0]), 'V': statistics.median([q[4] for q in pts if q[4]] or [0])}

        def prof(c, k):
            at, qa, bid, ask, qv, last, cum, sb, sh = pts[k]
            if not last:
                return None
            if c == 'A':
                if not bid:
                    return None
                if (medq['A'] and qa >= RATIO_GROS * medq['A']) or (sh and bid >= sh * (1 - PROCHE_SEUIL)):
                    return 'risque'
                return 'prudent' if bid <= last * (1 - seuil['A']) else 'decide'
            if not ask:
                return None
            if (medq['V'] and qv >= RATIO_GROS * medq['V']) or (sb and ask <= sb * (1 + PROCHE_SEUIL)):
                return 'risque'
            return 'prudent' if ask >= last * (1 + seuil['V']) else 'decide'

        def parts(c, debut):
            w, n, tw, tn = {}, {}, 0.0, 0
            for k in range(max(1, debut), len(pts)):
                pr = prof(c, k)
                if pr:
                    w[pr] = w.get(pr, 0) + vol[k]; n[pr] = n.get(pr, 0) + 1; tw += vol[k]; tn += 1
            if not tn:
                return None
            base, tot = (w, tw) if tw > 0 else (n, tn)
            return [round(base.get(c_, 0) / tot, 3) for c_ in ('prudent', 'decide', 'risque')]

        pj = {'A': parts('A', 0), 'V': parts('V', 0)}
        if not pj['A'] and not pj['V']:
            continue
        res[nom] = {'A': pj['A'], 'V': pj['V'], 'stA': parts('A', chg), 'stV': parts('V', chg), 'vol': int(sum(vol)), 'nr': len(pts)}
    return res


def cas(d, nom, r, v, c0):
    """Un cas pour la liste détaillée : séance, valeur, variation du lendemain, cours, pression, plus gros ordre (quantité, côté), volume médian."""
    return [d, nom, round(r, 4), c0, v.get('p'), v.get('q'), v.get('sq'), v.get('m'), v.get('pc'), v.get('tl')]


def evaluer(jours, raw):
    """Bilan de chaque signal sur TOUT l'historique conservé (séance suivante connue seulement)."""
    D, st = raw['dates'], raw['stocks']
    pos = {d: k for k, d in enumerate(D)}
    bilan = {k: {'n': 0, 'hausse': 0, 'baisse': 0, 'stable': 0, 'somme': 0.0} for k in SIGNAUX}
    cas_s = {k: [] for k in SIGNAUX}    # détail des cas : [séance, valeur, variation du lendemain, pression, quantité max, volume médian, cours]
    cas_g = {k: [] for k in NOM_SEG}
    cas_p = {k: [] for k in NOM_PROFIL}
    jours_evalues = 0
    for d, vals in sorted(jours.items()):
        k = pos.get(d)
        if k is None or k + 1 >= len(D):
            continue
        jours_evalues += 1
        for nom, v in vals.items():
            c0, c1 = st[nom]['c'][k], st[nom]['c'][k + 1]
            if not (c0 and c1):
                continue
            r = c1 / c0 - 1
            for s in v.get('s', []):
                b = bilan[s]
                cas_s[s].append(cas(d, nom, r, v, c0))
                b['n'] += 1
                b['somme'] += r
                if r > STABLE: b['hausse'] += 1
                elif r < -STABLE: b['baisse'] += 1
                else: b['stable'] += 1
    seg = {k: {'n': 0, 'hausse': 0, 'baisse': 0, 'stable': 0, 'somme': 0.0} for k in NOM_SEG}
    for d, vals in sorted(jours.items()):
        k = pos.get(d)
        if k is None or k + 1 >= len(D):
            continue
        for nom, v in vals.items():
            c0, c1 = st[nom]['c'][k], st[nom]['c'][k + 1]
            if not (c0 and c1):
                continue
            r = c1 / c0 - 1
            for cle in ('A:' + str(v.get('pa')), 'V:' + str(v.get('pv'))):
                if cle in cas_p:
                    cas_p[cle].append(cas(d, nom, r, v, c0))
            gk = v.get('g') or segment(v.get('s', []))
            b = seg[gk]
            cas_g[gk].append(cas(d, nom, r, v, c0))
            b['n'] += 1
            b['somme'] += r
            b['hausse' if r > STABLE else 'baisse' if r < -STABLE else 'stable'] += 1
    out = {}
    for s, b in bilan.items():
        sens = SENS[s]
        bon = b['hausse'] if sens > 0 else b['baisse']
        inv = b['baisse'] if sens > 0 else b['hausse']
        out[s] = {'nom': SIGNAUX[s], 'n': b['n'], 'hausse': b['hausse'], 'baisse': b['baisse'], 'stable': b['stable'],
                  'reussi': round(bon / b['n'], 3) if b['n'] else None, 'inverse': round(inv / b['n'], 3) if b['n'] else None,
                  'rdt': round(b['somme'] / b['n'], 4) if b['n'] else None, 'cas': cas_s[s][::-1][:LISTE_MAX]}
    segs = {k: {'nom': NOM_SEG[k], 'n': b['n'], 'hausse': b['hausse'], 'baisse': b['baisse'], 'stable': b['stable'],
                'rdt': round(b['somme'] / b['n'], 4) if b['n'] else None, 'cas': cas_g[k][::-1][:LISTE_MAX]} for k, b in seg.items()}
    profils = {}
    for k, L in cas_p.items():
        n = len(L)
        profils[k] = {'nom': NOM_PROFIL[k], 'n': n, 'hausse': sum(1 for x in L if x[2] > STABLE), 'baisse': sum(1 for x in L if x[2] < -STABLE),
                      'stable': sum(1 for x in L if abs(x[2]) <= STABLE), 'rdt': round(sum(x[2] for x in L) / n, 4) if n else None, 'cas': L[::-1][:LISTE_MAX]}
    return out, segs, profils, jours_evalues


def moyenne_marche(jours):
    """Profils moyens de tout le marché : moyenne simple (chaque valeur pèse pareil) et moyenne pondérée par le volume couvert par les relevés,
    pour le dernier jour et en cumul sur tous les jours. Chaque ligne : [prudent, décidé, risqué] (parts de 0 à 1) + nombre de valeurs."""
    def agg(liste, c):
        L = [(v['pf'][c], v['pf']['vol']) for v in liste if v.get('pf') and v['pf'].get(c)]
        if not L:
            return None
        n = len(L)
        simple = [round(sum(x[0][k] for x in L) / n, 3) for k in range(3)]
        tv = sum(x[1] for x in L)
        pond = [round(sum(x[0][k] * x[1] for x in L) / tv, 3) for k in range(3)] if tv else simple
        return {'n': n, 'simple': simple, 'pondere': pond}
    if not jours:
        return {}
    der = max(jours)
    tout = [v for j in jours.values() for v in j.values()]
    return {'dernier': {c: agg(list(jours[der].values()), c) for c in 'AV'}, 'cumul': {c: agg(tout, c) for c in 'AV'}, 'jour': der}


def main():
    raw = json.load(open(RAW, encoding='utf-8'))
    D = raw['dates']
    jour = sys.argv[sys.argv.index('--jour') + 1] if '--jour' in sys.argv else D[-1]
    if jour not in D:
        raise SystemExit(f'La séance {jour} n’est pas dans les cours : rien à faire.')
    i = D.index(jour)
    if '--releves' in sys.argv:
        releves = json.load(open(sys.argv[sys.argv.index('--releves') + 1], encoding='utf-8'))
    else:
        releves = lire_releves(jour)
    base = json.load(open(OUT, encoding='utf-8')) if os.path.exists(OUT) else {}
    jours = base.get('jours', {})
    if releves:
        sj = signaux_du_jour(releves, raw, i)
        pvol = profils_volume(releves, raw, i)
        NP = ('prudent', 'decide', 'risque')
        for nom, v in sj.items():
            q = pvol.get(nom)
            if q:
                v['pf'] = {'A': q['A'], 'V': q['V'], 'sA': q['stA'], 'sV': q['stV'], 'vol': q['vol']}
                if q['A']: v['pa'] = NP[q['A'].index(max(q['A']))]
                if q['V']: v['pv'] = NP[q['V'].index(max(q['V']))]
        jours[jour] = sj
        print(f'{jour} : {len(releves)} relevés, {len(sj)} valeurs, {sum(len(v["s"]) for v in sj.values())} signaux')
    else:
        print(f'{jour} : aucun relevé du carnet pour cette séance (le journal reste inchangé).')
    bilan, segs, profils, evalues = evaluer(jours, raw)
    der = max(jours) if jours else None
    marche = moyenne_marche(jours)
    out = {'depuis': min(jours) if jours else None, 'dernier': der, 'jours': dict(sorted(jours.items())), 'bilan': bilan, 'segments': segs, 'profils': profils, 'ordre': [[k, n] for k, n, _ in SEGMENTS], 'jours_evalues': evalues, 'marche': marche,
           'maj': dt.datetime.now(dt.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')}
    json.dump(out, open(OUT, 'w', encoding='utf-8'), ensure_ascii=False, separators=(',', ':'))


if __name__ == '__main__':
    main()
