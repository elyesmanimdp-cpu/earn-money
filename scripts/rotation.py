#!/usr/bin/env python3
"""Earn Money (EM) - Apprenti : analyse du marché par la rotation des titres.

Pour chaque valeur :
  volume du mois estimé = volume déjà échangé ce mois-ci + (moyenne par séance du mois) x (séances restantes jusqu'à la fin du mois)
  rotation du mois = volume du mois estimé / nombre de titres du flottant (flottant % x titres admis, lettre mensuelle de la Bourse)
Pour le marché : moyenne des rotations pondérée par la part de capitalisation de chaque valeur.
Repère : la rotation de chaque mois entier des 12 derniers mois (même méthode, volumes réels) donne l'habitude du marché ;
le rapport « rotation estimée / habitude » dit si le marché est agité, normal ou endormi ; croisé avec la variation du TUNINDEX depuis le début du mois.
Le calcul se fait à la construction du site à partir de data/raw.json et data/titres.json : aucun secret, aucun fichier en plus.
Estimation, pas une prévision. Simulateur pédagogique, pas un conseil en investissement.
"""
import datetime as dt, json, os, statistics

SEUIL_AGITE, SEUIL_ENDORMI = 1.3, 0.7     # rapport à l'habitude
SEUIL_INDICE = 0.01                         # variation du TUNINDEX depuis le début du mois jugée significative (1 %)
MOIS_REPERE = 12
EXCLUS = ('TUNINDEX', 'SICAV')


def jours_ouvres_restants(dernier, fin_mois):
    """Séances restantes après la dernière séance connue, jusqu'à la fin du mois (lundi à vendredi ; jours fériés non connus)."""
    n, d = 0, dernier + dt.timedelta(days=1)
    while d <= fin_mois:
        if d.weekday() < 5:
            n += 1
        d += dt.timedelta(days=1)
    return n


def calcul(raw, titres_json):
    D, st = raw['dates'], raw['stocks']
    titres, flot, pcap = titres_json.get('titres', {}), titres_json.get('flottant', {}), titres_json.get('part_cap', {})
    noms = [n for n in titres if n in st and not n.startswith(EXCLUS) and pcap.get(n)]
    if not noms or not D:
        return {}
    float_titres = {n: titres[n] * ((flot.get(n) or 100) / 100.0) for n in noms}
    poids = {n: pcap[n] for n in noms}
    mois = D[-1][:7]
    idx = {}
    for k, d in enumerate(D):
        idx.setdefault(d[:7], []).append(k)

    def vol_mois(n, ks):
        return sum((st[n]['v'][k] or 0) for k in ks)

    def rot_marche(rots):
        L = [(rots[n], poids[n]) for n in rots]
        tp = sum(p for _, p in L)
        return sum(r * p for r, p in L) / tp if tp else None

    # habitude : mois entiers précédents
    mois_liste = sorted(idx)
    precedents = [m for m in mois_liste if m < mois][-MOIS_REPERE:]
    hist = {}
    for m in precedents:
        rots = {n: vol_mois(n, idx[m]) / float_titres[n] for n in noms if float_titres[n] > 0}
        hist[m] = rot_marche(rots)
    ref = statistics.median([v for v in hist.values() if v]) if hist else None

    # mois en cours
    ks = idx[mois]
    ecoulees = len(ks)
    dernier = dt.date.fromisoformat(D[-1])
    fin = (dernier.replace(day=28) + dt.timedelta(days=4)).replace(day=1) - dt.timedelta(days=1)
    restantes = jours_ouvres_restants(dernier, fin)
    par_valeur = {}
    for n in noms:
        if float_titres[n] <= 0:
            continue
        cumul = vol_mois(n, ks)
        est = cumul + (cumul / ecoulees) * restantes
        par_valeur[n] = {'vol': int(cumul), 'est': int(est), 'rot': est / float_titres[n], 'poids': poids[n]}
    rot = rot_marche({n: v['rot'] for n, v in par_valeur.items()})
    rapport = rot / ref if (rot and ref) else None

    # TUNINDEX depuis le début du mois
    ti = st.get('TUNINDEX', {}).get('c', [])
    var_indice = None
    if ti and ks[0] > 0 and ti[ks[0] - 1] and ti[-1]:
        var_indice = ti[-1] / ti[ks[0] - 1] - 1

    verdict = cle = None
    if rapport is not None:
        niveau = 'agite' if rapport >= SEUIL_AGITE else 'endormi' if rapport <= SEUIL_ENDORMI else 'normal'
        sens = None if var_indice is None else 'hausse' if var_indice >= SEUIL_INDICE else 'baisse' if var_indice <= -SEUIL_INDICE else 'stable'
        cle = f'{niveau}:{sens}'
        verdict = {
            'agite:baisse': 'Marché agité et indice en baisse : de la vente pressée.',
            'agite:hausse': 'Marché agité et indice en hausse : de l’élan, les acheteurs sont actifs.',
            'agite:stable': 'Marché agité mais indice stable : beaucoup de titres changent de mains sans direction claire.',
            'endormi:hausse': 'Marché peu actif et indice en hausse : plutôt la patience des détenteurs.',
            'endormi:baisse': 'Marché peu actif et indice en baisse : désintérêt, peu d’acheteurs.',
            'endormi:stable': 'Marché endormi : peu d’échanges et pas de direction.',
            'normal:hausse': 'Activité normale et indice en hausse.',
            'normal:baisse': 'Activité normale et indice en baisse.',
            'normal:stable': 'Activité normale, indice stable : rien de particulier.',
        }.get(cle, 'Activité du marché dans la norme.')
    top = sorted(par_valeur.items(), key=lambda kv: -kv[1]['rot'])[:8]
    return {'mois': mois, 'dernier': D[-1], 'ecoulees': ecoulees, 'restantes': restantes, 'nb_valeurs': len(par_valeur),
            'rot': round(rot, 5) if rot else None, 'ref': round(ref, 5) if ref else None, 'rapport': round(rapport, 2) if rapport else None,
            'var_indice': round(var_indice, 4) if var_indice is not None else None, 'verdict': verdict, 'cle': cle,
            'hist': {m: round(v, 5) for m, v in hist.items() if v},
            'top': [[n, round(v['rot'], 5), v['est'], v['poids']] for n, v in top]}


if __name__ == '__main__':
    ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    r = calcul(json.load(open(os.path.join(ROOT, 'data', 'raw.json'), encoding='utf-8')), json.load(open(os.path.join(ROOT, 'data', 'titres.json'), encoding='utf-8')))
    print(json.dumps({k: v for k, v in r.items() if k not in ('hist',)}, ensure_ascii=False, indent=1))
    print('histoire :', r.get('hist'))
