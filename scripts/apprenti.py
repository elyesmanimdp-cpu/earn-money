#!/usr/bin/env python3
"""Scénario « apprenant » (page admin « Apprenti ») : il suit LE MÊME SCORE QUE L'APPLICATION.

Les 20 mesures du score, leurs poids, les seuils d'achat / de vente, le filtre de marché (pas d'achat quand le TUNINDEX est à plus de 2 % sous sa MM 50, depuis le 29/12/2026 ; testé lui aussi : achats bloqués suivis à part)
et la règle des titres peu liquides sont relevés avec le code même de l'application (scripts/mesures.js, qui ouvre index.html).

Chaque soir, après l'ajout de la séance du jour à data/raw.json, ce script :
  1. évalue les alertes de la veille avec ce qui s'est vraiment passé (réussie / ratée / stable) ;
  2. fait apprendre le modèle « apprenant » (un petit pas par valeur, avec un rappel vers les poids officiels) ;
  3. relève les alertes d'achat et de vente de la séance, avec les deux modèles :
       - « officiel » : exactement le score de l'application ;
       - « apprenant » : mêmes poids au départ, puis il les change un peu chaque soir ;
  4. écrit data/apprenti.json (journal, taux de réussite par côté, bilan de chaque mesure, propositions).

Les poids officiels ne changent JAMAIS tout seuls : le script ne fait que PROPOSER (adopter l'apprenant, retirer une mesure inutile ou nuisible),
et seul l'administrateur décide.

Usage :  python scripts/apprenti.py                         (soir : évalue, apprend, relève les alertes)
         python scripts/apprenti.py --rejeu                 (test à blanc sur 2026, ne touche pas au journal)
         python scripts/apprenti.py --mesures hist.json     (lit les mesures dans un fichier au lieu de lancer node)
Aucune dépendance Python ; node + playwright pour relever les mesures. Simulateur pédagogique, pas un conseil en investissement.
"""
import json, math, os, subprocess, sys, datetime as dt

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RAW = os.path.join(ROOT, 'data', 'raw.json')
OUT = os.path.join(ROOT, 'data', 'apprenti.json')
CLES = ['mm200', 'x50200', 'adx', 'mm50', 'x2050', 'macd', 'obv', 'div', 'per', 'rdt', 'rr', 'rsi', 'stoch', 'vol', 'alerte', 'cycle', 'actu', 'reb', 'clo', 'uni']
NOMS = {'actu': 'Actualités de la société', 'mm200': 'MM 200', 'x50200': 'Croisement MM 50 / MM 200', 'adx': 'ADX', 'mm50': 'MM 50',
        'x2050': 'Croisement MM 20 / MM 50', 'macd': 'MACD', 'obv': 'OBV', 'div': 'Divergence RSI', 'per': 'PER', 'rdt': 'Rendement du dividende',
        'rr': 'Ratio gain / risque', 'rsi': 'RSI', 'stoch': 'Stochastique', 'vol': 'Volume du jour', 'alerte': 'Alertes de séance',
        'cycle': 'Cycles de hausse / baisse', 'reb': 'Rebond après forte baisse',
        'clo': 'Clôture dans la fourchette du jour', 'uni': 'Séance à un seul prix (peu de titres)'}
NF = len(CLES)
A_SC = 0.15            # sensibilité : chaque point de score vaut 0,15 en « log-cote » pour juger l'erreur de l'apprenant
LR = float(os.environ.get('APP_LR', 0.0005))              # pas d'apprentissage (en points de poids) par valeur ayant bougé
RAPPEL = float(os.environ.get('APP_RAPPEL', 0.2))          # rappel vers les poids officiels (empêche la dérive)
MIN_JOURS = 30         # jours minimum avant de proposer une adoption ou la suppression d'une mesure
MIN_ALERTES = 30       # alertes minimum où la mesure joue, pour juger une mesure
ECART_MIN = 0.03       # écart minimal de taux de réussite (3 points) pour proposer d'adopter l'apprenant
GARDE = 250


def nan(x):
    return x is None or (isinstance(x, float) and math.isnan(x))


def sig(z):
    return 1 / (1 + math.exp(-max(-30, min(30, z))))


# ---------- relevé des mesures (avec le code de l'application) ----------
_CACHE = {}


def mesures(dates, fichier=None):
    """{date: {'mkt', 'tun', 'mm50', 'rows': {valeur: {'u', 'c', 'il', 's'}}}} + le réglage du score de l'application."""
    if fichier:
        if 'f' not in _CACHE:
            _CACHE['f'] = json.load(open(fichier, encoding='utf-8'))
        M = _CACHE['f']
    else:
        sortie = os.path.join(ROOT, 'mesures.json')
        r = subprocess.run(['node', os.path.join(ROOT, 'scripts', 'mesures.js'), '--dates', ','.join(dates)], cwd=ROOT, capture_output=True, text=True)
        print(r.stdout.strip())
        if r.returncode:
            raise RuntimeError('mesures non relevées : ' + (r.stderr or r.stdout)[-300:])
        M = json.load(open(sortie, encoding='utf-8'))
        if M.get('ecarts'):
            raise RuntimeError(f"contrôle de cohérence raté : {M['ecarts']} écart(s) avec le score de l'application")
    return M


def reglage(M):
    W = [float(M['W'].get(k, 0)) for k in CLES]
    return {'w': W, 'achat': M['achat'], 'vente': M['vente'], 'filtre': bool(M['filtre']), 'cfg': M.get('cfg', 'par défaut')}


# ---------- alertes ----------
def score(w, u):
    return sum(w[k] * u[k] for k in range(NF))


def pourquoi(w, u, cote):
    ct = [w[k] * u[k] * cote for k in range(NF)]
    top = sorted(range(NF), key=lambda k: -ct[k])[:3]
    return ' · '.join(f'{NOMS[CLES[k]]} ({ct[k]*cote:+.1f})' for k in top if ct[k] > 0) or 'aucune mesure ne se démarque'


def alertes(w, jour, reg):
    """Alertes d'achat (A) et de vente (V) à la clôture, comme l'application : seuils, filtre de marché, titres très peu liquides écartés."""
    out = []
    for n, x in jour['rows'].items():
        if x['il'] >= 2 or x['c'] is None:
            continue
        s = score(w, x['u'])
        if s >= reg['achat'] and (jour['mkt'] or not reg['filtre']):
            cote = 1
        elif s <= reg['vente']:
            cote = -1
        else:
            continue
        out.append({'n': n, 's': 'A' if cote > 0 else 'V', 'sc': round(s, 2), 'c': x['c'], 'il': x['il'], 'u': x['u'], 'why': pourquoi(w, x['u'], cote)})
    out.sort(key=lambda q: (q['s'], -abs(q['sc'])))
    return out


def bloquees(w, jour, reg):
    """Alertes d'achat que le filtre de marché a empêchées (score suffisant, mais TUNINDEX à plus de 2 % sous sa MM 50) : suivies à part pour juger le filtre."""
    if not reg['filtre'] or jour['mkt']:
        return []
    out = []
    for n, x in jour['rows'].items():
        if x['il'] >= 2 or x['c'] is None:
            continue
        s = score(w, x['u'])
        if s >= reg['achat']:
            out.append({'n': n, 's': 'A', 'sc': round(s, 2), 'c': x['c'], 'il': x['il'], 'u': x['u'], 'why': pourquoi(w, x['u'], 1)})
    out.sort(key=lambda q: -q['sc'])
    return out


# ---------- résultats ----------
def rend(raw, n, t, t2):
    s = raw['stocks'][n]
    if nan(s['c'][t2]) or nan(s['c'][t]) or not s['c'][t]:
        return 0.0
    return s['c'][t2] / s['c'][t] - 1


def marche(raw, jour, t, t2):
    """Le marché ce jour-là : rendement moyen des valeurs échangées, et part de celles qui montent parmi celles qui bougent."""
    ups = mv = n = 0; som = 0.0
    for nom in jour['rows']:
        s = raw['stocks'].get(nom)
        if not s or not (s['v'][t] or 0) > 0:
            continue
        r = rend(raw, nom, t, t2); som += r; n += 1
        if r != 0:
            mv += 1; ups += r > 0
    return {'n': n, 'moy': round(som / n, 5) if n else 0.0, 'bouge': mv, 'monte': ups}


TAGS = {'marche': 'le marché entier allait contre l’alerte', 'peu_liquide': 'valeur peu liquide', 'limite': 'score à la limite du seuil',
        'contraire': 'des mesures contredisaient l’alerte', 'imprevisible': 'aucune cause repérée'}
IDEES = {'marche': 'ajouter au score la tendance du jour de tout le marché (le filtre du TUNINDEX ne suffit pas)',
         'peu_liquide': 'écarter aussi les valeurs « peu liquides » (pas seulement les « très peu liquides »)',
         'limite': 'relever le seuil d’achat (et durcir celui de vente) : les alertes à la limite se trompent plus souvent',
         'contraire': 'refuser une alerte quand plusieurs mesures la contredisent'}


def etiquettes(p, mk, seuils, w):
    """Causes possibles d'une alerte ratée, repérées dans l'alerte elle-même et dans le marché du jour."""
    cote = 1 if p['s'] == 'A' else -1; t = []
    if mk * cote <= -.003:
        t.append('marche')
    if p.get('il', 0) >= 1:
        t.append('peu_liquide')
    if (cote > 0 and p['sc'] < seuils[0] + 1) or (cote < 0 and p['sc'] > seuils[1] - 1):
        t.append('limite')
    contre = [k for k in range(NF) if w[k] * p['u'][k] * cote < 0]
    if len(contre) >= 2 or sum(abs(w[k] * p['u'][k]) for k in contre) >= 1.5:
        t.append('contraire')
    return t


def diagnostic(p, r, mk, seuils, w):
    t = etiquettes(p, mk, seuils, w); txt = []; cote = 1 if p['s'] == 'A' else -1
    if 'marche' in t:
        txt.append(f'tout le marché allait dans le sens contraire ({mk*100:+.2f} % en moyenne) : mouvement général, pas propre à la valeur')
    if 'peu_liquide' in t:
        txt.append('valeur peu liquide : quelques ordres suffisent à faire bouger le cours')
    if 'limite' in t:
        txt.append(f"score de {p['sc']:+.1f}, juste au-delà du seuil : alerte fragile")
    if 'contraire' in t:
        contre = [k for k in range(NF) if w[k] * p['u'][k] * cote < 0]
        txt.append('mesures qui contredisaient l’alerte : ' + ', '.join(NOMS[CLES[k]] for k in contre[:3]))
    if not t:
        t.append('imprevisible'); txt.append('aucune des mesures n’annonçait ce mouvement : cas que ce score ne peut pas prévoir')
    return {'tags': t, 'txt': (lambda z: z[:1].upper() + z[1:] + '.')(' ; '.join(txt))}


def resultat(raw, picks, t, t2, mk, seuils, w):
    """Évalue des alertes : une alerte d'achat réussit si la valeur monte, une alerte de vente si elle baisse."""
    out = []; S = {c: {'ok': 0, 'ko': 0, 'st': 0, 'som': 0.0, 'n': 0} for c in 'AV'}
    for p in picks:
        r = rend(raw, p['n'], t, t2); cote = 1 if p['s'] == 'A' else -1
        e = 'st' if r == 0 else ('ok' if r * cote > 0 else 'ko')
        a = S[p['s']]; a[e] += 1; a['som'] += r * cote; a['n'] += 1
        q = {**p, 'r': round(r, 5), 'e': e}
        if e == 'ko':
            q['diag'] = diagnostic(p, r, mk, seuils, w)
        out.append(q)
    for c in 'AV':
        a = S[c]; a['moy'] = round(a['som'] / a['n'], 5) if a['n'] else 0.0; del a['som']
    return {'picks': out, 'A': S['A'], 'V': S['V']}


def apprendre(app, jour, raw, t, t2, off):
    """Un petit pas par valeur qui a bougé : le but est de bien classer les valeurs par rapport au marché du jour."""
    rows = jour['rows']; rs = {}
    for n in rows:
        s = raw['stocks'].get(n)
        if s and (s['v'][t] or 0) > 0:
            rs[n] = rend(raw, n, t, t2)
    if not rs:
        return 0
    moy = sum(rs.values()) / len(rs); k = 0
    for n, r in rs.items():
        if r == 0 or rows[n]['il'] >= 2:
            continue
        x = rows[n]['u']; y = 1.0 if r > moy else 0.0
        e = sig(A_SC * (score(app['w'], x))) - y
        for j in range(NF):
            app['w'][j] -= LR * (e * x[j] + RAPPEL * (app['w'][j] - off['w'][j]))
        k += 1
    app['n'] = app.get('n', 0) + k
    return k


# ---------- cumuls, bilan des mesures, propositions ----------
def cumul(journal):
    c = {'jours': 0, 'off': {x: {'ok': 0, 'ko': 0, 'st': 0, 'n': 0, 'som': 0.0} for x in 'AV'}, 'app': {x: {'ok': 0, 'ko': 0, 'st': 0, 'n': 0, 'som': 0.0} for x in 'AV'},
         'mkt': {'moy': 0.0, 'bouge': 0, 'monte': 0}, 'bloq': {'ok': 0, 'ko': 0, 'st': 0, 'n': 0, 'jours': 0}}
    for e in journal:
        if not e.get('res'):
            continue
        c['jours'] += 1
        rb = e['res'].get('bloq')
        if rb:
            c['bloq']['jours'] += 1
            for q in ('ok', 'ko', 'st', 'n'):
                c['bloq'][q] += rb['A'][q]
        for m in ('off', 'app'):
            for x in 'AV':
                r = e['res'][m][x]
                for q in ('ok', 'ko', 'st', 'n'):
                    c[m][x][q] += r[q]
                c[m][x]['som'] += r['moy'] * r['n']
        mk = e['res']['mkt']; c['mkt']['moy'] += mk['moy']; c['mkt']['bouge'] += mk['bouge']; c['mkt']['monte'] += mk['monte']
    for m in ('off', 'app'):
        for x in 'AV':
            a = c[m][x]; d = a['ok'] + a['ko']
            a['taux'] = round(a['ok'] / d, 4) if d else None
            a['moy'] = round(a['som'] / a['n'], 5) if a['n'] else None
            del a['som']
        ok = c[m]['A']['ok'] + c[m]['V']['ok']; ko = c[m]['A']['ko'] + c[m]['V']['ko']
        c[m]['taux'] = round(ok / (ok + ko), 4) if ok + ko else None
    bq = c['bloq']; bq['taux'] = round(bq['ok'] / (bq['ok'] + bq['ko']), 4) if bq['ok'] + bq['ko'] else None
    b = c['mkt']
    b['taux_hausse'] = round(b['monte'] / b['bouge'], 4) if b['bouge'] else None      # repère pour les achats
    b['taux_baisse'] = round(1 - b['monte'] / b['bouge'], 4) if b['bouge'] else None  # repère pour les ventes
    b['moy'] = round(b['moy'] / c['jours'], 5) if c['jours'] else None
    return c


def bilan_mesures(journal, off, app):
    """Pour chaque mesure : les alertes de l'officiel où elle POUSSE dans le sens de l'alerte, comparées à celles où elle ne pousse pas."""
    jours = sum(1 for e in journal if e.get('res'))
    st = {k: {'pour': [0, 0], 'sans': [0, 0]} for k in range(NF)}
    for e in journal:
        if not e.get('res'):
            continue
        for p in e['res']['off']['picks']:
            if p['e'] == 'st':
                continue
            cote = 1 if p['s'] == 'A' else -1; y = p['e'] == 'ok'
            for k in range(NF):
                g = st[k]['pour' if p['u'][k] * cote > 0 else 'sans']
                g[0] += 1; g[1] += y
    out = []
    for k in range(NF):
        (np_, yp), (ns, ys) = st[k]['pour'], st[k]['sans']
        tp = yp / np_ if np_ else None; ts = ys / ns if ns else None
        if off['w'][k] == 0:
            v, c = 'Non utilisée (poids 0)', 'muted'
        elif jours < MIN_JOURS or np_ < MIN_ALERTES or ns < MIN_ALERTES:
            v, c = f'Pas assez de recul ({np_} alertes, {jours} jour(s))', 'muted'
        else:
            pm = (yp + ys) / (np_ + ns); se = math.sqrt(max(pm * (1 - pm), 1e-9) * (1 / np_ + 1 / ns))   # erreur type de l'écart
            z = (tp - ts) / se
            if z <= -2:
                v, c = 'Nuisible ? à supprimer', 'down'
            elif z >= 2:
                v, c = 'Utile', 'up'
            elif se <= 0.025 and abs(tp - ts) < .02:
                v, c = 'Inutile ? n’apporte rien', 'down'
            else:
                v, c = 'Pas de différence nette', 'muted'
        out.append({'k': CLES[k], 'nom': NOMS[CLES[k]], 'w': round(off['w'][k], 3), 'wa': round(app['w'][k], 3), 'n': np_, 'tp': None if tp is None else round(tp, 4),
                    'ns': ns, 'ts': None if ts is None else round(ts, 4), 'v': v, 'c': c})
    return out


def causes_echecs(journal, w, derniers=40):
    cnt = {}; tot = {}; n = 0; nt = 0
    for e in [e for e in journal if e.get('res')][-derniers:]:
        for p in e['res']['app']['picks']:
            if p['e'] == 'st':
                continue
            nt += 1
            if p.get('diag'):
                n += 1
                for t in p['diag']['tags']:
                    cnt[t] = cnt.get(t, 0) + 1
            for t in etiquettes(p, e['res']['mkt']['moy'], (e['seuils'][0], e['seuils'][1]) if e.get('seuils') else (4, -4), w):
                tot[t] = tot.get(t, 0) + 1
    return n, cnt, nt, tot


EXCLUS = {'TUNINDEX', 'TUNINDEX 20', 'SICAV PRO', 'SICAV OPP'}


def evaluer_nouvelles(raw, jours=250):
    """Test direct des mesures « clôture dans la fourchette du jour » et « séance à un seul prix » (poids 0 : elles ne poussent aucune alerte,
    donc le bilan ci-dessus ne peut pas les juger). On regarde, sur les dernières séances, ce que fait le cours le lendemain (seulement les cas où il bouge)."""
    d = raw['dates']; n = len(d); deb = max(21, n - 1 - jours)
    cas = {('clo', 1): [0, 0], ('clo', -1): [0, 0], ('uni', 1): [0, 0], ('uni', -1): [0, 0]}
    haus = [0, 0]
    for nom, S in raw['stocks'].items():
        if nom in EXCLUS:
            continue
        c, v, h, l = S['c'], S['v'], list(S['h']), list(S['l'])
        for i in range(n):          # même nettoyage que l'application : fourchette incohérente = cours du jour
            ci = c[i]
            if ci is None:
                continue
            hi, lo = h[i], l[i]
            if hi is None or lo is None or ci > hi * 1.0000001 or ci < lo * 0.9999999 or hi > ci * 1.5 or lo < ci * 0.5:
                h[i] = l[i] = ci
        for i in range(deb, n - 1):
            ci, cn, cp = c[i], c[i + 1], c[i - 1]
            if ci is None or cn is None or not ci > 0 or cn == ci:
                continue
            monte = cn > ci
            haus[0] += 1; haus[1] += monte
            vols = [x or 0 for x in v[max(0, i - 20):i]]
            av = sum(vols) / len(vols) if vols else 0
            vi, hi, lo = v[i] or 0, h[i], l[i]
            if hi is None or lo is None or not vi > 0 or not av > 0:
                continue
            if hi > lo and vi >= 0.5 * av:
                pos = (ci - lo) / (hi - lo)
                s = 1 if pos >= 0.75 else -1 if pos <= 0.25 else 0
                if s:
                    cas[('clo', s)][0] += 1; cas[('clo', s)][1] += (monte if s > 0 else not monte)
            if cp is not None and vi < 0.5 * av and abs(hi - lo) <= 1e-9 * max(1, ci) and ci != cp:
                s = 1 if ci > cp else -1
                cas[('uni', s)][0] += 1; cas[('uni', s)][1] += (monte if s > 0 else not monte)
    b_up = haus[1] / haus[0] if haus[0] else None
    lib = {('clo', 1): ('Clôture dans le quart haut du jour (volume correct)', 'monte le lendemain', b_up),
           ('clo', -1): ('Clôture dans le quart bas du jour (volume correct)', 'baisse le lendemain', None if b_up is None else 1 - b_up),
           ('uni', 1): ('Séance à un seul prix, au-dessus de la veille (peu de titres)', 'monte encore le lendemain', b_up),
           ('uni', -1): ('Séance à un seul prix, au-dessous de la veille (peu de titres)', 'baisse encore le lendemain', None if b_up is None else 1 - b_up)}
    lignes = []
    for k, (nn, ok) in cas.items():
        nom, quoi, base = lib[k]
        lignes.append({'nom': nom, 'quoi': quoi, 'n': nn, 'taux': round(ok / nn, 4) if nn else None, 'base': round(base, 4) if base is not None else None})
    return {'jours': n - 1 - deb, 'lignes': lignes}


def propositions(app, off, cum, journal, bil):
    out = []
    # 1. causes des échecs
    n, cnt, nt, tot = causes_echecs(journal, off['w'])
    if n >= 10 and nt:
        top = sorted(((k, v) for k, v in cnt.items() if k != 'imprevisible'), key=lambda q: -q[1])[:3]
        out.append(f'Diagnostic : sur {n} alertes ratées récentes (sur {nt} évaluées), les causes les plus fréquentes sont : ' + ' ; '.join(
            f'{TAGS[k]} ({v*100//n} % des ratées contre {tot.get(k, 0)*100//nt} % de toutes les alertes)' for k, v in top) + '.')
        idees = [IDEES[k] for k, v in cnt.items() if k in IDEES and v / n >= .25 and v / n - tot.get(k, 0) / nt >= .10]
        out.append('Suggestion de modification (à valider par toi) : ' + (' ; '.join(idees) + '.' if idees else 'aucune pour le moment : les causes des échecs ne sont pas plus fréquentes que d’habitude.'))
    # 2. mesures à supprimer
    sup = [b for b in bil if b['v'].startswith('Nuisible') or b['v'].startswith('Inutile')]
    for b in sup:
        if b['v'].startswith('Nuisible'):
            out.append(f"Mesure à supprimer ? « {b['nom']} » : quand elle pousse une alerte, celle-ci réussit {b['tp']*100:.0f} % du temps ({b['n']} alertes), contre {b['ts']*100:.0f} % sans elle ({b['ns']} alertes). Elle semble faire échouer des alertes. Pour la retirer, mets son poids à 0 (page Scénarios).")
        else:
            out.append(f"Mesure inutile ? « {b['nom']} » : avec elle, {b['tp']*100:.0f} % de réussite ({b['n']} alertes) ; sans elle, {b['ts']*100:.0f} % ({b['ns']} alertes) : aucune différence. On peut la mettre à 0 sans rien perdre.")
    if not sup:
        out.append('Aucune mesure à supprimer pour le moment.' if cum['jours'] >= MIN_JOURS else f'Mesures : pas de suggestion de suppression avant {MIN_JOURS} jours évalués et {MIN_ALERTES} alertes par mesure (aujourd’hui {cum["jours"]} jour(s)). Chaque mesure est suivie dans le tableau « Bilan de chaque mesure ».')
    # 3. le filtre de marché est testé lui aussi (il n'est jamais changé tout seul)
    bq = cum.get('bloq') or {}; nb = bq.get('ok', 0) + bq.get('ko', 0); tb = bq.get('taux')
    pa = cum['off']['A'].get('taux'); th = cum['mkt'].get('taux_hausse')
    if not nb:
        out.append('Filtre de marché (pas d’achat quand le TUNINDEX est à plus de 2 % sous sa MM 50) : l’Apprenti le teste aussi. Il suit les achats que le filtre bloque, pour voir s’ils auraient réussi ; aucun n’a encore été évalué.')
    elif nb < MIN_ALERTES or bq.get('jours', 0) < MIN_JOURS:
        out.append(f'Filtre de marché : en observation. Sur {nb} achat(s) bloqué(s) par le filtre et déjà évalué(s), {tb*100:.0f} % auraient réussi'
                   + (f' (contre {th*100:.0f} % des valeurs qui montent en moyenne)' if th is not None else '') + f'. Pas de conclusion avant {MIN_ALERTES} achats bloqués sur {MIN_JOURS} jours.')
    else:
        ref = max(x for x in (pa, th, 0.5) if x is not None)
        if tb - ref >= ECART_MIN:
            out.append(f'À DÉCIDER (filtre de marché) : sur {nb} achats bloqués par le filtre, {tb*100:.0f} % auraient réussi, mieux que la référence ({ref*100:.0f} %). '
                       'Le filtre semble faire rater de bonnes occasions : tu peux demander à Claude de l’assouplir (par exemple MM 20 au lieu de MM 50) ou de le retirer.')
        elif (th or 0.5) - tb >= ECART_MIN:
            out.append(f'Filtre de marché utile : sur {nb} achats bloqués, seulement {tb*100:.0f} % auraient réussi (référence {(th or 0.5)*100:.0f} %). On le garde.')
        else:
            out.append(f'Filtre de marché : sur {nb} achats bloqués, {tb*100:.0f} % auraient réussi, proche de la référence. Pas de raison de le changer pour le moment.')
    # 4. ce que l'apprenant a déjà changé
    diff = sorted(((app['w'][k] - off['w'][k], k) for k in range(NF)), key=lambda q: -abs(q[0]))
    chg = [(d, k) for d, k in diff if abs(d) >= 0.1][:3]
    if chg:
        out.append('Changements de l’apprenant par rapport au score de l’application : ' + ' ; '.join(
            f"« {NOMS[CLES[k]]} » {'plus' if d > 0 else 'moins'} important ({d:+.2f} point)" for d, k in chg) + '.')
        eteintes = [k for k in range(NF) if off['w'][k] > 0 and app['w'][k] <= 0.2 * off['w'][k]]
        if eteintes:
            out.append('L’apprenant a presque éteint : ' + ', '.join('« ' + NOMS[CLES[k]] + ' »' for k in eteintes) + ' (poids tombé à 20 % ou moins de celui de l’application).')
    else:
        out.append('L’apprenant n’a pas encore changé de façon notable par rapport au score de l’application.')
    # 5. adopter ou non
    j = cum['jours']; a, o = cum['app'].get('taux'), cum['off'].get('taux')
    if j < MIN_JOURS or a is None or o is None:
        out.append(f'Pas de recommandation d’adoption : {j} jour(s) évalué(s) sur {MIN_JOURS} nécessaires. Un seul jour ne prouve rien.')
    elif a - o >= ECART_MIN:
        out.append(f'À DÉCIDER : après {j} jours, l’apprenant réussit {a*100:.0f} % contre {o*100:.0f} % pour le score de l’application. Tu peux demander à Claude d’adopter ses poids.')
    elif o - a >= ECART_MIN:
        out.append(f'Après {j} jours, l’apprenant réussit moins bien ({a*100:.0f} % contre {o*100:.0f} %) : on garde le score de l’application.')
    else:
        out.append(f'Après {j} jours, l’écart entre l’apprenant ({a*100:.0f} %) et le score de l’application ({o*100:.0f} %) est trop faible pour conclure : on garde celui de l’application.')
    return out


def methode(reg):
    return ('Chaque soir, après la clôture, l’Apprenti calcule le score de chaque valeur exactement comme l’application, avec le même code : 20 mesures '
            '(moyennes mobiles 50 et 200, croisements, ADX, MACD, OBV, divergence RSI, PER, rendement, ratio gain/risque, RSI, stochastique, volume, alertes de séance, cycles, '
            'actualités, rebond, clôture dans la fourchette du jour, séance à prix unique), chacune comptée +1, −1 ou 0 puis multipliée par son poids. '
            f'Alerte d’achat : score ≥ {reg["achat"]:g}'.replace('.', ',') + (' et TUNINDEX au-dessus de sa MM 50 (filtre de marché)' if reg['filtre'] else '') +
            f' ; alerte de vente : score ≤ {reg["vente"]:g}'.replace('.', ',') + '. Les valeurs très peu liquides sont écartées. '
            'Une alerte d’achat est « réussie » si la valeur monte à la séance suivante, une alerte de vente si elle baisse ; « stable » si le cours ne change pas (non comptée). '
            'Deux modèles tournent côte à côte : l’« officiel », avec les poids de l’application, et l’« apprenant », qui part des mêmes poids et en change un peu chaque soir '
            'avec les vrais résultats, en restant rappelé vers l’officiel pour ne pas dériver. Il suit aussi chaque mesure séparément pour repérer celles qui ne servent à rien '
            'ou qui font échouer les alertes, et il teste le filtre de marché : il note les achats que le filtre bloque et regarde s’ils auraient réussi. Rien n’est changé sans ta décision.')


def rejeu(raw, M, reg, annee='2026'):
    """Test à blanc : l'apprenant part des poids de l'application et apprend jour après jour en 2026 (le journal réel n'est pas touché)."""
    d = raw['dates']; app = {'w': list(reg['w']), 'n': 0}; seuils = (reg['achat'], reg['vente'])
    cum = {'off': {'A': [0, 0], 'V': [0, 0]}, 'app': {'A': [0, 0], 'V': [0, 0]}, 'mkt': [0, 0], 'n': 0, 'nA': [0, 0]}
    for t in range(len(d) - 1):
        if not d[t].startswith(annee) or d[t] not in M['jours']:
            continue
        jour = M['jours'][d[t]]; t2 = t + 1
        if len(jour['rows']) < 30:
            continue
        mk = marche(raw, jour, t, t2); cum['n'] += 1
        cum['mkt'][0] += mk['monte']; cum['mkt'][1] += mk['bouge'] - mk['monte']
        for m, w in (('off', reg['w']), ('app', app['w'])):
            r = resultat(raw, alertes(w, jour, reg), t, t2, mk['moy'], seuils, w)
            for x in 'AV':
                cum[m][x][0] += r[x]['ok']; cum[m][x][1] += r[x]['ko']
        apprendre(app, jour, raw, t, t2, reg)
    f = lambda a: round(a[0] / (a[0] + a[1]), 4) if a[0] + a[1] else None
    tot = lambda m: f([cum[m]['A'][0] + cum[m]['V'][0], cum[m]['A'][1] + cum[m]['V'][1]])
    return {'annee': annee, 'jours': cum['n'],
            'off': {'A': f(cum['off']['A']), 'V': f(cum['off']['V']), 'nA': sum(cum['off']['A']), 'nV': sum(cum['off']['V'])},
            'app': {'A': f(cum['app']['A']), 'V': f(cum['app']['V']), 'nA': sum(cum['app']['A']), 'nV': sum(cum['app']['V'])},
            'mkt': {'hausse': f(cum['mkt']), 'baisse': round(1 - f(cum['mkt']), 4) if f(cum['mkt']) is not None else None},
            'derive': [round(app['w'][k] - reg['w'][k], 3) for k in range(NF)]}


def migrer(E):
    """Ajout de mesures (poids 0 au départ) : on complète par des zéros les vecteurs déjà enregistrés, sans toucher à l'historique."""
    def pad(v):
        if isinstance(v, list) and len(v) < NF:
            v.extend([0] * (NF - len(v)))
    pad(E['app']['w'])
    for e in E['journal']:
        for cle in ('off', 'app'):
            for al in e.get(cle) or []:
                pad(al.get('u'))
        for cle in ('off', 'app'):
            for al in ((e.get('res') or {}).get(cle) or {}).get('picks') or []:
                pad(al.get('u'))
    return E


def main():
    raw = json.load(open(RAW, encoding='utf-8'))
    fich = sys.argv[sys.argv.index('--mesures') + 1] if '--mesures' in sys.argv else None
    d = raw['dates']; L = len(d) - 1
    if '--rejeu' in sys.argv:
        M = mesures([], fich or '/tmp/bt/hist.json'); print(json.dumps(rejeu(raw, M, reglage(M)), ensure_ascii=False)); return
    E = json.load(open(OUT, encoding='utf-8')) if os.path.exists(OUT) else None
    if E and E.get('version') != 2:    # le modèle a changé de forme (score de l'application) : nouveau journal
        E = None
    if E:
        E = migrer(E)
    attente = [e['d'] for e in (E['journal'] if E else []) if not e.get('res') and e['d'] in d and d.index(e['d']) + 1 <= L]
    attente += [e['d'] for e in (E['journal'] if E else []) if 'bloq' not in e and e['d'] in d]      # rattrapage : achats bloqués des jours passés
    deja = E and any(e['d'] == d[L] for e in E['journal'])
    dates = sorted(set(attente + ([] if deja else [d[L]]) + [d[L]]))
    M = mesures(dates, fich); reg = reglage(M)
    if E is None:
        E = {'version': 2, 'depuis': d[L], 'app': {'w': list(reg['w']), 'n': 0}, 'journal': [], 'rejeu': None}
    app = E['app']; seuils = (reg['achat'], reg['vente'])
    for e in E['journal']:                       # rattrapage des achats bloqués (jours notés avant ce suivi)
        if 'bloq' not in e and e['d'] in M['jours']:
            e['bloq'] = bloquees(reg['w'], M['jours'][e['d']], reg)
            t = d.index(e['d']) if e['d'] in d else None
            if e.get('res') and t is not None and t + 1 <= L:
                jr = M['jours'][e['d']]; e['res']['bloq'] = resultat(raw, e['bloq'], t, t + 1, marche(raw, jr, t, t + 1)['moy'], seuils, reg['w'])
    # 1-2. évaluer les alertes en attente puis faire apprendre l'apprenant
    for e in E['journal']:
        if e.get('res'):
            continue
        t = d.index(e['d']) if e['d'] in d else None
        if t is None or t + 1 > L or e['d'] not in M['jours']:
            continue
        t2 = t + 1; jour = M['jours'][e['d']]; mk = marche(raw, jour, t, t2)
        e['res'] = {'d': d[t2], 'off': resultat(raw, e['off'], t, t2, mk['moy'], seuils, reg['w']), 'app': resultat(raw, e['app'], t, t2, mk['moy'], seuils, app['w']), 'mkt': mk}
        if e.get('bloq'):
            e['res']['bloq'] = resultat(raw, e['bloq'], t, t2, mk['moy'], seuils, reg['w'])
        e['seuils'] = list(seuils)
        apprendre(app, jour, raw, t, t2, reg)
    # 3. relever les alertes de la séance (une fois par séance)
    jour = M['jours'][d[L]]
    if not any(e['d'] == d[L] for e in E['journal']) and len(jour['rows']) >= 30:
        E['journal'].append({'d': d[L], 'off': alertes(reg['w'], jour, reg), 'app': alertes(app['w'], jour, reg), 'bloq': bloquees(reg['w'], jour, reg), 'res': None})
    E['journal'] = E['journal'][-GARDE:]
    E['off'] = {'w': [round(x, 3) for x in reg['w']], 'achat': reg['achat'], 'vente': reg['vente'], 'filtre': reg['filtre'], 'cfg': reg['cfg']}
    E['cum'] = cumul(E['journal'])
    E['methode'] = methode(reg)
    E['noms'] = [NOMS[k] for k in CLES]
    E['marche'] = {'d': d[L], 'tunindex': round(jour['tun'], 2) if jour.get('tun') else None, 'mm50': round(jour['mm50'], 2) if jour.get('mm50') else None, 'au_dessus': bool(jour['mkt'])}
    E['poids'] = {'off': [round(x, 3) for x in reg['w']], 'app': [round(x, 3) for x in app['w']]}
    E['bilan'] = bilan_mesures(E['journal'], reg, app)
    E['nouvelles'] = evaluer_nouvelles(raw)
    E['propositions'] = propositions(app, reg, E['cum'], E['journal'], E['bilan'])
    E['maj'] = (dt.datetime.now(dt.timezone.utc) + dt.timedelta(hours=1)).strftime('%Y-%m-%dT%H:%M')
    if '--sans-rejeu' not in sys.argv and not E.get('rejeu'):
        try:
            E['rejeu'] = rejeu(raw, mesures([], fich or '/tmp/bt/hist.json'), reg)
        except Exception as ex:
            print('Test à blanc non calculé :', ex)
    json.dump(E, open(OUT, 'w', encoding='utf-8'), separators=(',', ':'), ensure_ascii=False)
    print('Apprenti :', len(E['journal']), 'jour(s) au journal,', E['cum']['jours'], 'évalué(s), alertes du', d[L], ':', len(E['journal'][-1]['off']), 'officiel,', len(E['journal'][-1]['app']), 'apprenant')


if __name__ == '__main__':
    main()
