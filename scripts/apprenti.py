#!/usr/bin/env python3
"""Scénario « apprenant » (page admin « Apprenti »).

Chaque soir, après l'ajout de la séance du jour à data/raw.json, ce script :
  1. évalue les prédictions faites la veille avec ce qui s'est vraiment passé (réussie / ratée / stable) ;
  2. fait apprendre le modèle « apprenant » (un petit pas par exemple, avec un rappel vers le modèle officiel) ;
  3. prédit les 5 valeurs les plus probables à la hausse à la prochaine séance, avec les deux modèles :
       - « officiel » : poids figés, réglés une fois sur tout l'historique ;
       - « apprenant » : mêmes poids au départ, puis il change chaque soir ;
  4. écrit data/apprenti.json (journal, taux de réussite, méthode, propositions de changement).

Les poids officiels ne changent JAMAIS tout seuls : le script ne fait que PROPOSER d'adopter l'apprenant,
et seul l'administrateur peut le décider (il faut alors modifier OFFICIEL ci-dessous).

Usage :  python scripts/apprenti.py            (soir : évalue, apprend, prédit)
         python scripts/apprenti.py --rejeu    (test à blanc sur 2026, ne touche pas au journal)
Aucune dépendance : bibliothèque standard seulement. Simulateur pédagogique, pas un conseil en investissement.
"""
import json, math, os, sys, datetime as dt

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RAW = os.path.join(ROOT, 'data', 'raw.json')
OUT = os.path.join(ROOT, 'data', 'apprenti.json')

NOMS = ['Variation de la veille', 'Variation sur 5 séances', 'Écart à la moyenne de 20 séances', 'RSI',
        'Volume relatif', 'Nervosité (20 séances)', 'Valeur échangée', 'Baisse de plus de 3 % la veille']
N_PICKS = 5            # nombre de valeurs prédites chaque soir
LR = 0.005             # pas d'apprentissage de l'apprenant, par exemple
RAPPEL = 0.05          # rappel vers le modèle officiel (empêche la dérive)
MIN_JOURS = 30         # jours minimum avant de proposer d'adopter l'apprenant
ECART_MIN = 0.03       # écart minimal de taux de réussite (3 points) pour le proposer

# Modèle officiel (poids figés) : régression logistique « hausse demain », réglée sur 2022 – 18/12/2026.
OFFICIEL = {"mu": [0.000418, 0.003669, 0.006087, 0.516525, 0.62351, 0.015435, 10.625611, 0.049168],
            "sd": [0.019893, 0.043624, 0.048256, 0.201636, 0.527637, 0.009314, 1.742388, 0.216218],
            "w": [0.00648, -0.00566, 0.01422, 0.03375, 0.19207, 0.02022, -0.02453, 0.08025], "b": -0.08344}
# Même modèle réglé sur 2022 – 2025 seulement : sert au test à blanc sur 2026 (--rejeu)
OFFICIEL_2025 = {"mu": [0.000192, 0.002775, 0.004368, 0.51183, 0.629572, 0.014599, 10.431607, 0.046939], "sd": [0.019212, 0.04036, 0.043892, 0.2011, 0.542619, 0.009397, 1.704966, 0.211509], "w": [-0.04388, 0.0029, 0.01783, 0.01923, 0.184, 0.04035, -0.02993, 0.05057], "b": -0.08195}


def nan(x):
    return x is None or (isinstance(x, float) and math.isnan(x))


def valeurs(raw):
    """Valeurs concernées : ni indices, ni SICAV, ni cours gelés."""
    out = []
    for n in raw['stocks']:
        if 'SICAV' in n or n.startswith('TUNINDEX') or n in ('SITEX', 'STS'):
            continue
        out.append(n)
    return out


def sig(z):
    return 1 / (1 + math.exp(-max(-30, min(30, z))))


def caracteristiques(c, v, t):
    """Les 8 mesures d'une valeur à la clôture de la séance t (même définition que le test)."""
    if t < 20 or nan(c[t]) or nan(v[t]) or not v[t] > 0:
        return None
    ret = lambda k: (c[k] / c[k - 1] - 1) if (k >= 1 and not nan(c[k]) and not nan(c[k - 1]) and c[k - 1] != 0) else float('nan')
    fen = range(t - 19, t + 1)
    cs = [c[k] for k in fen if not nan(c[k])]
    vs = [v[k] for k in fen if not nan(v[k])]
    tv = [v[k] * c[k] for k in fen if not nan(v[k]) and not nan(c[k])]
    if not cs or not vs or not tv:
        return None
    ma = sum(cs) / len(cs); va = sum(vs) / len(vs)
    if not (ma > 0 and va > 0) or nan(c[t - 5]) or c[t - 5] == 0:
        return None
    r1 = ret(t)
    if math.isnan(r1):
        return None
    g = l = 0.0
    for k in range(t - 13, t + 1):
        r = ret(k)
        if r > 0: g += r
        elif r < 0: l -= r
    if l == 0:
        return None
    rsi = 100 - 100 / (1 + (g / 14) / (l / 14))
    rs = [r for r in (ret(k) for k in fen) if not math.isnan(r)]
    if not rs:
        return None
    m = sum(rs) / len(rs); sd = math.sqrt(sum((r - m) ** 2 for r in rs) / len(rs))
    return [r1, c[t] / c[t - 5] - 1, c[t] / ma - 1, rsi / 100, math.log1p(min(20, max(0, v[t] / va))), sd,
            math.log1p(sum(tv) / len(tv)), 1.0 if r1 < -.03 else 0.0]


def proba(mod, x):
    z = mod['b']
    for k in range(8):
        z += mod['w'][k] * (x[k] - OFFICIEL['mu'][k]) / OFFICIEL['sd'][k]
    return sig(z)


def tout_le_monde(raw, t):
    """{nom: (caractéristiques, cours)} des valeurs échangées à la séance t."""
    o = {}
    for n in valeurs(raw):
        s = raw['stocks'][n]
        x = caracteristiques(s['c'], s['v'], t)
        if x:
            o[n] = (x, s['c'][t])
    return o


def contributions(mod, x):
    """Part de chaque mesure dans la note de la valeur (poids x mesure standardisée)."""
    return [mod['w'][k] * (x[k] - OFFICIEL['mu'][k]) / OFFICIEL['sd'][k] for k in range(8)]


def pourquoi(mod, x):
    ct = contributions(mod, x)
    top = sorted(range(8), key=lambda k: -ct[k])[:3]
    return ' · '.join(f'{NOMS[k]} ({ct[k]:+.2f})' for k in top if ct[k] > 0) or 'aucune mesure ne se démarque'


def choisir(mod, pop):
    L = sorted(((proba(mod, x), n, c) for n, (x, c) in pop.items()), reverse=True)[:N_PICKS]
    return [{'n': n, 'p': round(p, 4), 'c': c, 'x': [round(v, 5) for v in pop[n][0]], 'why': pourquoi(mod, pop[n][0])} for p, n, c in L]


def diagnostic(pick, r, mkt):
    """Pourquoi une prédiction a échoué (la valeur a baissé) : causes repérées dans les mesures et dans le marché."""
    x = pick['x']; tags = []; txt = []
    if mkt <= -.003:
        tags.append('marche'); txt.append(f'tout le marché a reculé ce jour-là ({mkt*100:+.2f} % en moyenne) : mouvement général, pas propre à la valeur')
    if x[0] >= .03:
        tags.append('hausse_veille'); txt.append(f'elle venait de monter de {x[0]*100:.1f} % : retour en arrière ou prise de bénéfices possible')
    if x[5] >= .025:
        tags.append('nerveuse'); txt.append(f'valeur très nerveuse (variation quotidienne typique de {x[5]*100:.1f} %) : un recul de {abs(r)*100:.1f} % est dans ses habitudes')
    if x[6] < 9.5:
        tags.append('peu_echangee'); txt.append('peu échangée : quelques ordres suffisent à faire bouger le cours')
    if x[4] >= 1.8:
        tags.append('volume_fort'); txt.append('volume très au-dessus de la normale la veille : la hausse était peut-être déjà jouée')
    if not tags:
        tags.append('imprevisible'); txt.append('aucune des 8 mesures n’annonçait cette baisse : cas que ce modèle ne peut pas prévoir')
    return {'tags': tags, 'txt': ' ; '.join(txt).capitalize() + '.'}


def apprendre(app, pop, raw, t, t2):
    """Un pas par valeur dont on connaît maintenant le résultat (celles qui ont bougé)."""
    k = 0
    for n, (x, _) in pop.items():
        s = raw['stocks'][n]
        if nan(s['c'][t2]) or nan(s['c'][t]) or s['c'][t] == 0:
            continue
        r = s['c'][t2] / s['c'][t] - 1
        if r == 0:
            continue
        y = 1.0 if r > 0 else 0.0
        p = proba(app, x)
        e = p - y
        for j in range(8):
            z = (x[j] - OFFICIEL['mu'][j]) / OFFICIEL['sd'][j]
            app['w'][j] -= LR * (e * z + RAPPEL * (app['w'][j] - OFFICIEL['w'][j]))
        app['b'] -= LR * (e + RAPPEL * (app['b'] - OFFICIEL['b']))
        k += 1
    app['n'] = app.get('n', 0) + k
    return k


def resultat(raw, picks, t, t2, mkt=0.0):
    """Évalue des prédictions : chaque valeur est « monte », « baisse » ou « stable »."""
    out = []; ok = ko = st = 0; som = 0.0
    for p in picks:
        s = raw['stocks'][p['n']]
        r = s['c'][t2] / s['c'][t] - 1 if not nan(s['c'][t2]) and not nan(s['c'][t]) and s['c'][t] else 0.0
        etat = 'monte' if r > 0 else 'baisse' if r < 0 else 'stable'
        ok += etat == 'monte'; ko += etat == 'baisse'; st += etat == 'stable'; som += r
        q = {**p, 'r': round(r, 5), 'e': etat}
        if etat == 'baisse':
            q['diag'] = diagnostic(p, r, mkt)
        out.append(q)
    n = len(picks)
    return {'picks': out, 'ok': ok, 'ko': ko, 'st': st, 'moy': round(som / n, 5) if n else 0.0}


def marche(raw, pop, t, t2):
    ups = mv = 0; som = 0.0; n = 0
    for nom in pop:
        s = raw['stocks'][nom]
        if nan(s['c'][t2]) or nan(s['c'][t]) or not s['c'][t]:
            continue
        r = s['c'][t2] / s['c'][t] - 1
        som += r; n += 1
        if r != 0:
            mv += 1; ups += r > 0
    return {'n': n, 'moy': round(som / n, 5) if n else 0.0, 'bouge': mv, 'monte': ups}


def cumul(journal):
    c = {'jours': 0, 'off': {'ok': 0, 'ko': 0, 'st': 0, 'som': 0.0}, 'app': {'ok': 0, 'ko': 0, 'st': 0, 'som': 0.0},
         'mkt': {'moy': 0.0, 'bouge': 0, 'monte': 0}}
    for e in journal:
        if not e.get('res'):
            continue
        c['jours'] += 1
        for k in ('off', 'app'):
            r = e['res'][k]
            for q in ('ok', 'ko', 'st'):
                c[k][q] += r[q]
            c[k]['som'] += r['moy']
        c['mkt']['moy'] += e['res']['mkt']['moy']; c['mkt']['bouge'] += e['res']['mkt']['bouge']; c['mkt']['monte'] += e['res']['mkt']['monte']
    for k in ('off', 'app'):
        a = c[k]; m = a['ok'] + a['ko']
        a['taux'] = round(a['ok'] / m, 4) if m else None
        a['moy'] = round(a['som'] / c['jours'], 5) if c['jours'] else None
        del a['som']
    c['mkt']['taux'] = round(c['mkt']['monte'] / c['mkt']['bouge'], 4) if c['mkt']['bouge'] else None
    c['mkt']['moy'] = round(c['mkt']['moy'] / c['jours'], 5) if c['jours'] else None
    return c


CAUSES = {'marche': 'le marché entier reculait', 'hausse_veille': 'la valeur venait de monter fortement', 'nerveuse': 'la valeur est très nerveuse',
          'peu_echangee': 'la valeur est peu échangée', 'volume_fort': 'le volume de la veille était déjà très fort', 'imprevisible': 'aucune mesure ne l’annonçait'}
IDEES = {'marche': 'ajouter au modèle la tendance générale du marché (elle n’y figure pas)',
         'hausse_veille': 'réduire la note des valeurs qui viennent de monter de plus de 3 % (poids « Variation de la veille » ou nouvelle règle)',
         'nerveuse': 'réduire la note des valeurs très nerveuses (poids « Nervosité »)',
         'peu_echangee': 'écarter les valeurs peu échangées (poids « Valeur échangée » ou seuil minimal)',
         'volume_fort': 'réduire le poids du « Volume relatif » quand il dépasse 1,8 fois la normale'}


def etiquettes(x, mkt):
    t = []
    if mkt <= -.003: t.append('marche')
    if x[0] >= .03: t.append('hausse_veille')
    if x[5] >= .025: t.append('nerveuse')
    if x[6] < 9.5: t.append('peu_echangee')
    if x[4] >= 1.8: t.append('volume_fort')
    return t


def causes_echecs(journal, derniers=40):
    """Compte les causes des prédictions ratées de l'apprenant, et leur fréquence parmi TOUTES les prédictions
    (une cause n'est intéressante que si elle est plus fréquente chez les ratées que d'habitude)."""
    cnt = {}; tot = {}; n = 0; nt = 0
    for e in [e for e in journal if e.get('res')][-derniers:]:
        mk = e['res']['mkt']['moy']
        for p in e['res']['app']['picks']:
            nt += 1
            for t in etiquettes(p['x'], mk):
                tot[t] = tot.get(t, 0) + 1
            if p.get('diag'):
                n += 1
                for t in p['diag']['tags']:
                    cnt[t] = cnt.get(t, 0) + 1
    return n, cnt, nt, tot


def propositions(app, cum, date, journal=()):
    """Texte des changements proposés par l'apprenant (jamais appliqués sans l'administrateur)."""
    out = []
    n, cnt, nt, tot = causes_echecs(journal)
    if n >= 10 and nt:
        top = sorted(cnt.items(), key=lambda q: -q[1])[:3]
        out.append(f'Diagnostic : sur {n} prédictions ratées récentes (sur {nt} faites), les causes les plus fréquentes sont : ' + ' ; '.join(
            f'{CAUSES[k]} ({v*100//n} % des ratées contre {tot.get(k, 0)*100//nt} % de toutes les prédictions)' for k, v in top) + '.')
        idees = [IDEES[k] for k, v in cnt.items() if k in IDEES and v / n >= .25 and v / n - tot.get(k, 0) / nt >= .10]
        out.append('Suggestion de modification (à valider par toi) : ' + (' ; '.join(idees) + '.' if idees else 'aucune pour le moment : les causes des échecs ne sont pas plus fréquentes que d’habitude, donc elles ne distinguent pas les ratées.'))
    diff = sorted(((app['w'][k] - OFFICIEL['w'][k], k) for k in range(8)), key=lambda q: -abs(q[0]))
    chg = [(d, k) for d, k in diff if abs(d) >= 0.01][:3]
    if chg:
        out.append('Changements de l’apprenant par rapport au modèle officiel : ' + ' ; '.join(
            f"« {NOMS[k]} » {'plus' if d > 0 else 'moins'} important ({d:+.3f})" for d, k in chg) + '.')
    else:
        out.append('L’apprenant n’a pas encore changé de façon notable par rapport au modèle officiel.')
    j = cum['jours']; a, o = cum['app'].get('taux'), cum['off'].get('taux')
    if j < MIN_JOURS or a is None or o is None:
        out.append(f'Pas de recommandation : {j} jour(s) évalué(s) sur {MIN_JOURS} nécessaires. Un seul jour ne prouve rien.')
    elif a - o >= ECART_MIN:
        out.append(f'À DÉCIDER : après {j} jours, l’apprenant réussit {a*100:.0f} % contre {o*100:.0f} % pour le modèle officiel. Tu peux demander à Claude d’adopter ses poids.')
    elif o - a >= ECART_MIN:
        out.append(f'Après {j} jours, l’apprenant réussit moins bien ({a*100:.0f} % contre {o*100:.0f} %) : on garde le modèle officiel.')
    else:
        out.append(f'Après {j} jours, l’écart entre l’apprenant ({a*100:.0f} %) et le modèle officiel ({o*100:.0f} %) est trop faible pour conclure : on garde le modèle officiel.')
    return out


def methode():
    return ('Chaque soir, après la clôture, le modèle note toutes les valeurs échangées avec 8 mesures (variation de la veille et sur 5 séances, '
            'écart à la moyenne de 20 séances, RSI, volume relatif, nervosité, valeur échangée, baisse de plus de 3 % la veille). '
            f'Il retient les {N_PICKS} valeurs les plus probables à la hausse à la séance suivante. '
            'Une prédiction est « réussie » si la valeur monte, « ratée » si elle baisse, « stable » si son cours ne change pas (non comptée dans le taux). '
            'Deux modèles tournent côte à côte : le « officiel », aux poids figés, et l’« apprenant », qui part des mêmes poids et en change un peu chaque soir '
            'avec les vrais résultats, en restant rappelé vers l’officiel pour ne pas dériver. Rien n’est changé sans ta décision.')


def rejeu(raw, annee='2026'):
    """Test à blanc : l'apprenant part du modèle réglé sur 2022-2025 et apprend jour après jour en 2026."""
    d = raw['dates']; deb = next(i for i, x in enumerate(d) if x.startswith(annee))
    off = json.loads(json.dumps(OFFICIEL_2025)); app = {'w': list(off['w']), 'b': off['b'], 'n': 0}
    saved = (OFFICIEL['mu'], OFFICIEL['sd'], OFFICIEL['w'], OFFICIEL['b'])
    OFFICIEL['mu'], OFFICIEL['sd'], OFFICIEL['w'], OFFICIEL['b'] = off['mu'], off['sd'], off['w'], off['b']
    cum = {'off': [0, 0], 'app': [0, 0], 'mkt': [0, 0], 'soM': 0.0, 'soA': 0.0, 'n': 0}
    try:
        for t in range(deb, len(d) - 1):
            pop = tout_le_monde(raw, t)
            if len(pop) < 30:
                continue
            po = choisir(off, pop); pa = choisir(app, pop); t2 = t + 1
            m = marche(raw, pop, t, t2); ro = resultat(raw, po, t, t2, m['moy']); ra = resultat(raw, pa, t, t2, m['moy'])
            cum['off'][0] += ro['ok']; cum['off'][1] += ro['ko']; cum['app'][0] += ra['ok']; cum['app'][1] += ra['ko']
            cum['mkt'][0] += m['monte']; cum['mkt'][1] += m['bouge'] - m['monte']; cum['soM'] += ro['moy']; cum['soA'] += ra['moy']; cum['n'] += 1
            apprendre(app, pop, raw, t, t2)
    finally:
        OFFICIEL['mu'], OFFICIEL['sd'], OFFICIEL['w'], OFFICIEL['b'] = saved
    f = lambda a: round(a[0] / (a[0] + a[1]), 4) if a[0] + a[1] else None
    return {'annee': annee, 'jours': cum['n'], 'off': {'taux': f(cum['off']), 'moy': round(cum['soM'] / cum['n'], 5)},
            'app': {'taux': f(cum['app']), 'moy': round(cum['soA'] / cum['n'], 5)}, 'mkt': {'taux': f(cum['mkt'])},
            'derive': [round(app['w'][k] - off['w'][k], 4) for k in range(8)]}


def main():
    raw = json.load(open(RAW, encoding='utf-8'))
    if '--rejeu' in sys.argv:
        print(json.dumps(rejeu(raw), ensure_ascii=False)); return
    d = raw['dates']; L = len(d) - 1
    if os.path.exists(OUT):
        E = json.load(open(OUT, encoding='utf-8'))
    else:
        E = {'version': 1, 'depuis': d[L], 'off': OFFICIEL, 'app': {'w': list(OFFICIEL['w']), 'b': OFFICIEL['b'], 'n': 0},
             'journal': [], 'rejeu': None}
    app = E['app']
    # 1-2. évaluer les prédictions en attente puis faire apprendre l'apprenant
    for e in E['journal']:
        if e.get('res'):
            continue
        t = d.index(e['d']) if e['d'] in d else None
        if t is None or t + 1 > L:
            continue
        t2 = t + 1
        pop = tout_le_monde(raw, t)
        mk = marche(raw, pop, t, t2)
        e['res'] = {'d': d[t2], 'off': resultat(raw, e['off'], t, t2, mk['moy']), 'app': resultat(raw, e['app'], t, t2, mk['moy']), 'mkt': mk}
        apprendre(app, pop, raw, t, t2)
    # 3. prédire la prochaine séance (une fois par séance)
    if not any(e['d'] == d[L] for e in E['journal']):
        pop = tout_le_monde(raw, L)
        if len(pop) >= 30:
            E['journal'].append({'d': d[L], 'off': choisir(OFFICIEL, pop), 'app': choisir(app, pop), 'res': None})
    E['journal'] = E['journal'][-250:]
    E['cum'] = cumul(E['journal'])
    E['methode'] = methode()
    E['noms'] = NOMS
    E['poids'] = {'off': [round(x, 4) for x in OFFICIEL['w']], 'app': [round(x, 4) for x in app['w']]}
    E['propositions'] = propositions(app, E['cum'], d[L], E['journal'])
    E['maj'] = (dt.datetime.utcnow() + dt.timedelta(hours=1)).strftime('%Y-%m-%dT%H:%M')
    if '--sans-rejeu' not in sys.argv and not E.get('rejeu'):
        E['rejeu'] = rejeu(raw)
    json.dump(E, open(OUT, 'w', encoding='utf-8'), separators=(',', ':'), ensure_ascii=False)
    print('Apprenti :', len(E['journal']), 'jour(s) au journal,', E['cum']['jours'], 'évalué(s), dernière prédiction du', d[L])


if __name__ == '__main__':
    main()
