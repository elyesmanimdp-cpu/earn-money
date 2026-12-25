"""Essai ponctuel : profils acheteurs/vendeurs de UNE valeur sur UNE séance, à partir des relevés du carnet (toutes les 2 minutes)."""
import json, os, sys, urllib.request, statistics

SB_URL = 'https://ddlpozknvfrmnzvoloqv.supabase.co'
NOM, JOUR = (sys.argv + ['BIAT', '2026-12-25'])[1:3]
ECART_PRUDENT, PROCHE_SEUIL, RATIO_GROS = 0.005, 0.01, 2.0


def num(x):
    try:
        return float(str(x if x is not None else '').replace('\u202f', '').replace('\xa0', '').replace(' ', '').replace(',', '.'))
    except ValueError:
        return 0.0


def releves():
    key = os.environ['SUPABASE_SECRET_KEY'].strip()
    out, debut = [], 0
    while True:
        url = f'{SB_URL}/rest/v1/carnet_seance?select=at,rows&jour=eq.{JOUR}&order=at.asc&limit=200&offset={debut}'
        req = urllib.request.Request(url, headers={'apikey': key, 'Authorization': 'Bearer ' + key, 'Accept': 'application/json', 'User-Agent': 'EarnMoney-calc/1.0'})
        with urllib.request.urlopen(req, timeout=120) as r:
            lot = json.loads(r.read().decode())
        out += lot
        if len(lot) < 200:
            return out
        debut += 200


raw = json.load(open('data/raw.json', encoding='utf-8'))
s = raw['stocks'][NOM]
k = raw['dates'].index(JOUR)
med = statistics.median([v for v in s['v'][max(0, k - 20):k] if v]) if k else 0
pts = []
for rel in releves():
    for t in rel.get('rows') or []:
        if str(t[0]).strip() == NOM:
            pts.append((rel['at'], num(t[2]), num(t[3]), num(t[4]), num(t[5]), num(t[6]), num(t[9]), num(t[10]), num(t[11])))
res = {'valeur': NOM, 'jour': JOUR, 'releves': len(pts), 'volume_median_20j': med}
if len(pts) < 3:
    json.dump(res, open('calc_biat.json', 'w'), indent=1); print(res); sys.exit()
vol = [0.0] + [max(0.0, pts[i][6] - pts[i - 1][6]) for i in range(1, len(pts))]
dernier_chg = 0
for i in range(1, len(pts)):
    if pts[i][5] and pts[i][5] != pts[i - 1][5]:
        dernier_chg = i
res.update({'premier_releve': pts[0][0], 'dernier_releve': pts[-1][0], 'volume_cumule_fin': pts[-1][6],
            'heure_stable': pts[dernier_chg][0], 'releves_dans_phase_stable': len(pts) - dernier_chg})


def profil(cote, i):
    at, qa, bid, ask, qv, last, cum, sb, sh = pts[i]
    if not last:
        return None
    if cote == 'A':
        if not bid:
            return None
        if qa >= RATIO_GROS * med or (sh and bid >= sh * (1 - PROCHE_SEUIL)):
            return 'risque'
        return 'prudent' if bid <= last * (1 - ECART_PRUDENT) else 'decide'
    if not ask:
        return None
    if qv >= RATIO_GROS * med or (sb and ask <= sb * (1 + PROCHE_SEUIL)):
        return 'risque'
    return 'prudent' if ask >= last * (1 + ECART_PRUDENT) else 'decide'


for cote, nom in (('A', 'acheteurs'), ('V', 'vendeurs')):
    for portee, debut in (('journee', 0), ('phase_stable', dernier_chg)):
        w, n, tot_w, tot_n = {}, {}, 0.0, 0
        for i in range(max(1, debut), len(pts)):
            p = profil(cote, i)
            if not p:
                continue
            w[p] = w.get(p, 0) + vol[i]; n[p] = n.get(p, 0) + 1; tot_w += vol[i]; tot_n += 1
        res[f'{nom}_{portee}'] = {'volume_total': tot_w, 'releves': tot_n,
                                  'part_du_volume_%': {p: round(100 * w[p] / tot_w, 1) if tot_w else None for p in w},
                                  'part_des_releves_%': {p: round(100 * n[p] / tot_n, 1) for p in n}}
json.dump(res, open('calc_biat.json', 'w'), indent=1, ensure_ascii=False)
print(json.dumps(res, indent=1, ensure_ascii=False))
