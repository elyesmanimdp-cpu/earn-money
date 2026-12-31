#!/usr/bin/env python3
"""Story du matin : l'Apprenti (mascotte de l'assistant IA) annonce ses prédictions du jour, avec sa voix et des sous-titres.

Lit data/apprenti.json (écrit chaque soir par scripts/apprenti.py) et fabrique une vidéo verticale 1080 × 1920 de moins de 60 s.
Le lundi, il commence par le bilan de sa semaine. Simulateur de formation, pas un conseil en investissement.

Usage : python scripts/robot/apprenti_reel.py [--sortie fichier.mp4] [--voix fr-FR-HenriNeural] [--sans-voix]
"""
import asyncio, datetime as dt, json, math, os, re, subprocess, sys, wave
import numpy as np
from PIL import Image, ImageDraw, ImageFont

ICI = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.dirname(os.path.dirname(ICI))
W, H, FPS, MAXDUR = 1080, 1920, 30, 59.0
SR = 48000
_FONTS = {}
def F(w, s):
    k = (w, s)
    if k not in _FONTS:
        _FONTS[k] = ImageFont.truetype(os.path.join(ICI, 'fonts', f'Inter-{w}.otf'), s)
    return _FONTS[k]
WHITE, GREY, GOLD = (245, 245, 240), (170, 190, 182), (214, 178, 98)
GREEN, RED, TEAL = (0, 220, 120), (255, 80, 80), (94, 224, 192)
C_BODY, C_EAR, C_FACE, C_ANT = (36, 48, 59), (207, 216, 220), (13, 24, 32), (200, 150, 46)
MOIS = ['janvier', 'février', 'mars', 'avril', 'mai', 'juin', 'juillet', 'août', 'septembre', 'octobre', 'novembre', 'décembre']
JOURS = ['lundi', 'mardi', 'mercredi', 'jeudi', 'vendredi', 'samedi', 'dimanche']
ORD = ['première', 'deuxième', 'troisième', 'quatrième', 'cinquième']

def ease(t):
    t = max(0.0, min(1.0, t)); return 1 - (1 - t) ** 3

BG = Image.new('RGB', (W, H)); _d = ImageDraw.Draw(BG)
for _y in range(H):
    _t = _y / H; _d.line([(0, _y), (W, _y)], fill=tuple(int(a * (1 - _t) + b * _t) for a, b in zip((22, 30, 30), (10, 14, 14))))

# ---------- textes simples à partir des mesures ----------
SIMPLE = {  # (raison de baisse, raison de hausse)
    'MM 200': ('son cours est sous sa MM 200', 'son cours est au-dessus de sa MM 200'),
    'Croisement MM 50 / MM 200': ('sa MM 50 est passée sous sa MM 200', 'sa MM 50 est passée au-dessus de sa MM 200'),
    'ADX': ('la baisse prend de la force', 'la hausse prend de la force'),
    'MM 50': ('son cours est sous sa MM 50', 'son cours est au-dessus de sa MM 50'),
    'Croisement MM 20 / MM 50': ('sa moyenne courte vient de passer sous sa moyenne longue', 'sa moyenne courte vient de passer au-dessus de sa moyenne longue'),
    'MACD': ('le MACD donne un signal de baisse', 'le MACD donne un signal de hausse'),
    'OBV': ('les volumes accompagnent la baisse', 'les volumes accompagnent la hausse'),
    'Divergence RSI': ('le RSI annonce un essoufflement', 'le RSI annonce un rebond'),
    'PER': ('elle est chère par rapport à ses bénéfices', 'elle est bon marché par rapport à ses bénéfices'),
    'Rendement du dividende': ('son dividende est faible', 'son dividende est intéressant'),
    'Ratio gain / risque': ('le risque est plus grand que le gain possible', 'le gain possible est plus grand que le risque'),
    'RSI': ('le RSI montre qu’elle a trop monté', 'le RSI montre qu’elle a trop baissé'),
    'Stochastique': ('la stochastique montre qu’elle a trop monté', 'la stochastique montre qu’elle a trop baissé'),
    'Volume': ('les volumes sont forts dans la baisse', 'les volumes sont forts dans la hausse'),
    'Actualités de la société': ('ses dernières nouvelles sont mauvaises', 'ses dernières nouvelles sont bonnes'),
}

def raisons(why, cote):
    out = []
    for part in (why or '').split(' · '):
        nom = part.rsplit(' (', 1)[0].strip()
        if nom in SIMPLE:
            out.append(SIMPLE[nom][0 if cote < 0 else 1])
        if len(out) == 2:
            break
    if not out:
        return 'plusieurs de mes mesures vont dans ce sens.'
    s = out[0][0].upper() + out[0][1:]
    return (s + (', et ' + out[1] if len(out) > 1 else '') + '.')

def nom_dit(n):
    return n.title() if len(n) > 4 else n

def date_fr(d):
    return f'{JOURS[d.weekday()]} {d.day}{"er" if d.day == 1 else ""} {MOIS[d.month - 1]}'

# ---------- scénario ----------
def compte_scene(na, nv, k):
    """Annonce du nombre total de prédictions du jour, puis des k plus fortes montrées dans la story."""
    n = na + nv
    det = ' et '.join(x for x in ((f"{na} à l'achat" if na else ''), (f"{nv} à la vente" if nv else '')) if x)
    dit = f"Aujourd'hui, j'ai {n} prédiction{'s' if n > 1 else ''} : {det}. " + (f"Voici les {k} plus fortes !" if k < n else ("Les voici !" if n > 1 else "La voici !"))
    return {'dit': dit, 'vis': 'compte', 'n': n, 'na': na, 'nv': nv, 'k': k}

def scenario(E, aujourd_hui):
    j = E['journal'][-1]; picks = j.get('app') or []
    achats = sorted([p for p in picks if p['s'] == 'A'], key=lambda p: -p['sc'])
    ventes = sorted([p for p in picks if p['s'] == 'V'], key=lambda p: p['sc'])
    choix = (achats[:2] + ventes)[:5]
    cum = E.get('cum', {}); taux = (cum.get('app') or {}).get('taux')
    depuis = dt.date.fromisoformat(E.get('depuis', j['d']))
    S = [{'dit': f"Bonjour tout le monde ! Voici mes prédictions pour aujourd'hui, {date_fr(aujourd_hui)} !", 'vis': 'intro'}]
    if aujourd_hui.weekday() == 0:                        # lundi : bilan de la semaine passée
        sem = [e for e in E['journal'] if e.get('res') and (aujourd_hui - dt.date.fromisoformat(e['d'])).days <= 9]
        ok = sum(e['res']['app'][c]['ok'] for e in sem for c in 'AV'); ko = sum(e['res']['app'][c]['ko'] for e in sem for c in 'AV')
        best = worst = None
        for e in sem:
            for p in e['res']['app']['picks']:
                g = p['r'] * (1 if p['s'] == 'A' else -1)
                if p['e'] == 'ok' and (best is None or g > best[1]): best = (p['n'], g)
                if p['e'] == 'ko' and (worst is None or g < worst[1]): worst = (p['n'], g)
        if ok + ko:
            t = f"La semaine dernière, j'ai eu raison {ok} fois sur {ok + ko}."
            if best: t += f" Ma meilleure prédiction : {nom_dit(best[0])}."
            if worst: t += f" Et je me suis trompé sur {nom_dit(worst[0])}."
            S.append({'dit': t, 'vis': 'semaine', 'ok': ok, 'n': ok + ko})
    if choix:
        S.append(compte_scene(len(achats), len(ventes), len(choix)))
    if taux is not None:
        p = round(taux * 100)
        # comparaison avec la veille : on ne dit « je progresse » que si le taux a vraiment monté
        R = [e for e in E['journal'] if e.get('res')]
        okv = sum(e['res']['app'][c]['ok'] for e in R[:-1] for c in 'AV'); kov = sum(e['res']['app'][c]['ko'] for e in R[:-1] for c in 'AV')
        hier = round(100 * okv / (okv + kov)) if okv + kov else None
        if hier is None or hier == p:
            suite, fete = ("Je reste régulier !" if p >= 50 else "J'apprends de mes erreurs."), False
        elif p > hier:
            suite, fete = f"Hier, j'étais à {hier}. Je progresse !", True
        else:
            suite, fete = f"Hier, j'étais à {hier}. Petit recul, mais j'apprends de mes erreurs !", False
        S.append({'dit': f"Depuis le {depuis.day} {MOIS[depuis.month - 1]}, j'ai eu raison {p} fois sur 100. " + suite,
                  'vis': 'taux', 'p': p, 'hier': hier, 'fete': fete})
    if not achats and not (E.get('marche') or {}).get('au_dessus', True):
        S.append({'dit': "Pas de prédiction d'achat aujourd'hui : tout le marché est en baisse, alors je reste prudent.", 'vis': 'prudence'})
    for i, p in enumerate(choix):
        cote = 1 if p['s'] == 'A' else -1
        mot = "D'abord" if i == 0 else 'Enfin' if i == len(choix) - 1 else ('Ensuite', 'Puis', 'Après')[(i - 1) % 3]
        S.append({'dit': f"{mot}, {nom_dit(p['n'])}, en {'hausse' if cote > 0 else 'baisse'}. " + raisons(p.get('why'), cote),
                  'vis': 'carte', 'nom': p['n'], 'cote': cote, 'why': raisons(p.get('why'), cote)})
    if not choix:
        S.append({'dit': "Aujourd'hui, aucune action ne me donne un signal assez clair. Je préfère ne rien prédire.", 'vis': 'rien'})
    FINS = ["Passez une super journée, pleine de bonnes nouvelles !",
            "Je vous souhaite une journée pleine de sourires et de belles réussites !",
            "Belle journée à tous, et gardez le sourire, même quand la Bourse fait la tête !",
            "Une excellente journée à vous ! Apprenez, entraînez-vous, et amusez-vous bien !",
            "Bonne journée ! Moi, je retourne à mes calculs. On se retrouve ce soir !"]
    fin = FINS[aujourd_hui.toordinal() % len(FINS)]
    reste = "Retrouvez le reste dans l'appli Earn Money ! " if len(picks) > len(choix) else ''
    S.append({'dit': reste + "Ce soir, avec Nour, notre présentatrice, on verra si j'avais raison ! " + fin, 'vis': 'fin', 'fete': False, 'reste': bool(reste), 'fin': fin})
    return S

# ---------- voix (avec le moment de chaque mot, pour les sous-titres) ----------
PITCH, RATE = '+0Hz', '-5%'
async def _tts(texte, voix, mp3):
    import edge_tts
    try:
        c = edge_tts.Communicate(texte, voix, rate=RATE, pitch=PITCH, boundary='WordBoundary')
    except TypeError:
        c = edge_tts.Communicate(texte, voix, rate=RATE, pitch=PITCH)
    mots = []
    with open(mp3, 'wb') as f:
        async for ch in c.stream():
            if ch['type'] == 'audio':
                f.write(ch['data'])
            elif ch['type'] == 'WordBoundary':
                mots.append((ch['offset'] / 1e7, ch['text']))
    return mots

def voix_scene(i, texte, voix):
    mp3 = f'/tmp/app_v{i}.mp3'; wav = f'/tmp/app_v{i}.wav'
    # « MM 200 » était lu comme « Hammam 200 » : on fait épeler les deux lettres (M M 200)
    # et le nombre écrit en lettres, après une petite pause, pour qu'il soit bien articulé (« deux… cent » : la petite pause empêche « deux cents » de se coller en « descent »)
    NB = {'200': os.environ.get('NB200', 'deux… cent'), '50': 'cinquante', '20': 'vingt', '100': 'cent'}
    dit = re.sub(r'\bMM (\d+)', lambda m: 'M M ' + NB.get(m.group(1), m.group(1)), texte)
    mots = asyncio.run(_tts(dit, voix, mp3))
    if dit != texte:   # recaler les sous-titres : un mot de plus par « M M » dans la voix
        k = []; j = 0
        for w in texte.split():
            k.append(j); j += 2 if w == 'MM' else 1
            if w.rstrip('.,!?') in NB and k and texte.split()[len(k) - 2:len(k) - 1] == ['MM']: j += len(NB[w.rstrip('.,!?')].split()) - 1
        mots = [mots[x] for x in k if x < len(mots)]
    subprocess.run(['ffmpeg', '-v', 'error', '-y', '-i', mp3, '-ac', '1', '-ar', str(SR), wav], check=True)
    with wave.open(wav) as w:
        a = np.frombuffer(w.readframes(w.getnframes()), np.int16).astype(np.float32) / 32768
    return a, mots

# ---------- dessin ----------
def sphere(S):
    yy, xx = np.mgrid[0:S, 0:S].astype(np.float32); c = (S - 1) / 2
    r = np.sqrt((xx - c) ** 2 + (yy - c) ** 2) / c
    light = np.clip(1 - np.sqrt(((xx - c * .62) / c) ** 2 + ((yy - c * .55) / c) ** 2) * .55, 0, 1)
    shade = .72 + .28 * light - .18 * np.clip(r - .75, 0, 1) / .25
    col = np.stack([248 * shade, 252 * shade, 249 * shade], -1)
    col = col + np.exp(-(((xx - c * .55) / (c * .16)) ** 2 + ((yy - c * .42) / (c * .10)) ** 2))[..., None] * 60
    a = np.clip((1 - r) * c * .9, 0, 1) * 255
    return Image.fromarray(np.dstack([np.clip(col, 0, 255), a]).astype(np.uint8), 'RGBA')

_SPH = {}
def bot(size, eye=1.0, lx=0, ly=0, mouth=0.0, happy=0.0, think=0.0, mood=None):
    S = size * 2
    if S not in _SPH: _SPH[S] = sphere(S)
    L = _SPH[S].copy(); d = ImageDraw.Draw(L)
    u = S / 48 * .80; ox = S / 2 - 24 * u + lx * u * .8; oy = S / 2 - 25 * u + ly * u * .8
    R = lambda x, y, w, h, r, c: d.rounded_rectangle([ox + x * u, oy + y * u, ox + (x + w) * u, oy + (y + h) * u], radius=r * u, fill=c)
    R(6, 11, 36, 30, 13, C_BODY); R(2, 21, 5, 10, 2.5, C_EAR); R(41, 21, 5, 10, 2.5, C_EAR); R(11, 16, 26, 20, 8, C_FACE); R(8, 12.5, 14, 3, 1.5, (70, 86, 99))
    d.line([(ox + 24 * u, oy + 10 * u), (ox + 24 * u, oy + 12 * u)], fill=C_EAR, width=int(2 * u))
    if think:
        g = 6 + 2 * math.sin(think * 9); d.ellipse([ox + (24 - g) * u, oy + (7 - g) * u, ox + (24 + g) * u, oy + (7 + g) * u], fill=(255, 220, 110, 90))
    d.ellipse([ox + 21 * u, oy + 4 * u, ox + 27 * u, oy + 10 * u], fill=(255, 214, 90) if think else C_ANT)
    for x in (16, 27.5):
        if happy > .5:
            cx, cy = ox + (x + 2.25 + lx * .6) * u, oy + (23 + ly * .6) * u
            d.line([(cx - 2.6 * u, cy + 1.2 * u), (cx, cy - 1.4 * u), (cx + 2.6 * u, cy + 1.2 * u)], fill=TEAL, width=int(1.6 * u), joint='curve')
        else:
            h = max(.5, 6 * eye); R(x + lx * .6, 20 + (6 - h) / 2 + ly * .6, 4.5, h, 1.4, TEAL)
            if h > 3: R(x + lx * .6 + 2.6, 20.6 + (6 - h) / 2 + ly * .6, 1.2, 1.4, .6, (220, 255, 245))
    P = lambda x, y: (ox + (x + lx * .6) * u, oy + (y + ly * .6) * u)
    if mood == 'fache':      # sourcils froncés + bouche à l'envers
        d.line([P(14.5, 16.6), P(21.5, 19.4)], fill=(40, 52, 60), width=int(1.8 * u))
        d.line([P(26.5, 19.4), P(33.5, 16.6)], fill=(40, 52, 60), width=int(1.8 * u))
        x0, y0 = P(18.5, 29.5); x1, y1 = P(29.5, 36.5)
        d.arc([x0, y0, x1, y1], 200, 340, fill=TEAL, width=int(2.2 * u))
    elif mood == 'neutre':   # bouche droite, un sourcil levé (« bof »)
        d.line([P(26.5, 16.4), P(33, 15.6)], fill=(40, 52, 60), width=int(1.6 * u))
        R(19 + lx * .6, 30 + ly * .6, 10, 2.2, 1.1, TEAL)
    else:
        mh = 4.5 + 3.5 * mouth
        d.pieslice([ox + 17 * u, oy + (29.5 - mh) * u, ox + 31 * u, oy + (29.5 + mh) * u], 0, 180, fill=TEAL)
    return L.resize((size, size), Image.LANCZOS)

def hand(d, x, y, r, ang=0):
    d.ellipse([x - r + 4, y - r + 8, x + r + 4, y + r + 8], fill=(0, 0, 0, 70))
    d.ellipse([x - r, y - r, x + r, y + r], fill=(250, 252, 250, 255), outline=(200, 212, 206, 255), width=3)
    tx, ty = x + math.cos(ang) * r * .95, y + math.sin(ang) * r * .95
    d.ellipse([tx - r * .42, ty - r * .42, tx + r * .42, ty + r * .42], fill=(250, 252, 250, 255), outline=(200, 212, 206, 255), width=3)

def wrap(text, font, maxw, d):
    lines, cur = [], ''
    for w in text.split():
        t = (cur + ' ' + w).strip()
        if d.textlength(t, font=font) <= maxw: cur = t
        else: lines.append(cur); cur = w
    lines.append(cur); return lines

def subtitles(img, words, cur):
    if cur < -1: return
    cur = max(cur, 0) if cur >= 0 else -1
    f = F('ExtraBold', 58); d = ImageDraw.Draw(img); lines, ln = [], []
    for i, w in enumerate(words):
        if ln and d.textlength(' '.join([words[j] for j in ln] + [w]), font=f) > 920: lines.append(ln); ln = []
        ln.append(i)
    lines.append(ln)
    blk = next(b for b in [lines[i:i + 2] for i in range(0, len(lines), 2)] if any(max(cur, 0) in l for l in b))
    for li, l in enumerate(blk):
        x = (W - d.textlength(' '.join(words[j] for j in l), font=f)) / 2; y = 1560 + li * 82
        for j in l:
            col = GOLD if j == cur else WHITE if j < cur else (150, 160, 156)
            d.text((x, y), words[j], font=f, fill=col, stroke_width=6, stroke_fill=(0, 0, 0))
            x += d.textlength(words[j] + ' ', font=f)

def ctext(d, y, s, f, fill):
    d.text(((W - d.textlength(s, font=f)) / 2, y), s, font=f, fill=fill)

def visuel(img, sc, k, t):
    L = Image.new('RGBA', (W, H), (0, 0, 0, 0)); d = ImageDraw.Draw(L); v = sc['vis']
    if v == 'intro':
        a = ease(k / .6); ctext(d, 420, 'EARN MONEY', F('Bold', 44), GOLD + (int(255 * a),))
        ctext(d, 490, 'Les prédictions', F('ExtraBold', 76), WHITE + (int(255 * a),)); ctext(d, 580, 'de l’Apprenti', F('ExtraBold', 76), WHITE + (int(255 * a),))
        ctext(d, 690, sc.get('date', ''), F('Bold', 44), (180, 220, 205, int(255 * a)))
    elif v in ('taux', 'semaine'):
        p = sc['p'] if v == 'taux' else round(100 * sc['ok'] / sc['n'])
        g = ease((k - .4) / .9); r = 150; cy = 580
        d.arc([W / 2 - r, cy - r, W / 2 + r, cy + r], 0, 360, fill=(40, 60, 56), width=26)
        d.arc([W / 2 - r, cy - r, W / 2 + r, cy + r], -90, -90 + 360 * p / 100 * g, fill=GREEN if p >= 50 else GOLD, width=26)
        ctext(d, cy - 50, f'{int(p * g)} %' if v == 'taux' else f'{int(sc["ok"] * g)} / {sc["n"]}', F('ExtraBold', 80), WHITE)
        ctext(d, cy + 190, 'de prédictions justes' if v == 'taux' else 'la semaine dernière', F('Bold', 40), (180, 220, 205))
        if v == 'taux' and sc.get('hier') is not None and sc['hier'] != sc['p'] and k > 1.4:
            up = sc['p'] > sc['hier']; ctext(d, cy + 250, f"{'▲' if up else '▼'} hier : {sc['hier']} %", F('Bold', 40), GREEN if up else (255, 120, 120))
        if v == 'taux' and sc.get('fete') and k > 1.3:
            for j in range(8):
                q = (k * .8 + j * .125) % 1; d.ellipse([140 + j * 110 - 8, 300 + q * 500 - 8, 140 + j * 110 + 8, 300 + q * 500 + 8], fill=[GOLD, GREEN, TEAL][j % 3])
    elif v == 'compte':
        a = ease(k / .5); g = ease((k - .3) / .9)
        ctext(d, 400, 'Aujourd’hui', F('Bold', 48), (180, 220, 205, int(255 * a)))
        ctext(d, 470, f"{int(round(sc['n'] * g))} prédiction{'s' if sc['n'] > 1 else ''}", F('ExtraBold', 96), WHITE + (int(255 * a),))
        y = 610
        if sc['na']: ctext(d, y, f"▲ {sc['na']} à l’achat", F('Bold', 46), GREEN + (int(255 * a),)); y += 64
        if sc['nv']: ctext(d, y, f"▼ {sc['nv']} à la vente", F('Bold', 46), RED + (int(255 * a),)); y += 64
        if sc['k'] < sc['n'] and k > 1.2: ctext(d, y + 20, f"Les {sc['k']} plus fortes ↓", F('ExtraBold', 50), GOLD)
    elif v == 'prudence':
        ctext(d, 470, 'Règle de prudence', F('ExtraBold', 60), GOLD); ctext(d, 570, 'TUNINDEX à plus de 2 % sous sa MM 50', F('Bold', 40), WHITE)
        ctext(d, 650, 'Pas d’achat aujourd’hui', F('ExtraBold', 52), (255, 120, 120))
    elif v == 'carte':
        x = 90 + int((1 - ease((k - .2) / .5)) * W); col = GREEN if sc['cote'] > 0 else RED; y = 380
        d.rounded_rectangle([x, y, x + 900, y + 380], radius=34, fill=(24, 36, 34, 240), outline=col, width=5)
        nm = sc['nom']; fz = F('ExtraBold', 62 if len(nm) < 14 else 48); arrow = '▲ Hausse' if sc['cote'] > 0 else '▼ Baisse'
        d.text((x + 40, y + 30), nm, font=fz, fill=WHITE)
        d.text((x + 860 - d.textlength(arrow, font=F('ExtraBold', 56)), y + 120 if len(nm) > 16 else y + 32), arrow, font=F('ExtraBold', 56), fill=col)
        for i, ln in enumerate(wrap(sc['why'], F('Medium', 38), 820, d)[:4]):
            d.text((x + 40, y + 190 + i * 48), ln, font=F('Medium', 38), fill=(215, 228, 222))
    elif v == 'rien':
        ctext(d, 520, 'Pas de signal clair', F('ExtraBold', 60), GOLD)
    elif v == 'fin' and k > .6:
        if sc.get('reste'): ctext(d, 340, 'Toutes les prédictions', F('Bold', 44), GOLD); ctext(d, 392, 'dans l’application', F('Bold', 44), GOLD)
        ctext(d, 450, 'Ce soir à 18 h 30 :', F('Bold', 48), WHITE); ctext(d, 520, 'le bilan avec Nour', F('ExtraBold', 60), WHITE)
        sc_ = 1 + .05 * math.sin(t * 6); fz = F('ExtraBold', int(60 * sc_)); tw = d.textlength('earnmoney.tn', font=fz)
        d.rounded_rectangle([W / 2 - tw / 2 - 60, 640, W / 2 + tw / 2 + 60, 760], radius=60, fill=GOLD); d.text(((W - tw) / 2, 665), 'earnmoney.tn', font=fz, fill=(10, 40, 30))
    img.alpha_composite(L)

# ---------- montage ----------
def fabriquer(E, sortie, voix='fr-FR-HenriNeural', avec_voix=True, aujourd_hui=None):
    aujourd_hui = aujourd_hui or (dt.datetime.utcnow() + dt.timedelta(hours=1)).date()
    S = scenario(E, aujourd_hui); S[0]['date'] = date_fr(aujourd_hui).capitalize()
    t = 0.5
    for i, sc in enumerate(S):
        words = sc['dit'].split()
        if avec_voix:
            a, mots = voix_scene(i, sc['dit'], voix)
            dur = len(a) / SR
            if len(mots) < len(words) * .6:       # pas de repères de mots : on répartit sur la durée de la voix
                mots = [(dur * j / len(words), w) for j, w in enumerate(words)]
            sc['audio'], sc['mots'] = a, [m[0] for m in mots][:len(words)] + [dur] * max(0, len(words) - len(mots))
        else:
            dur = len(words) / 2.4; sc['audio'] = np.zeros(int(dur * SR), np.float32); sc['mots'] = [j / 2.4 for j in range(len(words))]
        sc['vdur'] = dur; sc['pause'] = 1.4 if sc['vis'] in ('carte', 'taux') else .8
    # tenir sous 60 s : on raccourcit les pauses, puis on retire des prédictions (au moins trois)
    total = lambda: .5 + sum(s['vdur'] + s['pause'] + .3 for s in S)
    for s in S:
        if total() > MAXDUR: s['pause'] = .5
    # (2 prédictions au minimum : la phrase de fin doit toujours être dite en entier, jamais coupée)
    while total() > MAXDUR and sum(1 for s in S if s['vis'] == 'carte') > 2:
        S.remove([s for s in S if s['vis'] == 'carte'][-1])
    if total() > MAXDUR and S[-1]['vis'] == 'fin' and S[-1].get('fin'):
        # toujours trop long : on garde « Ce soir… avec Nour » et on retire seulement la petite phrase finale
        sf = S[-1]; sf['dit'] = sf['dit'][:-len(sf['fin'])].rstrip(); words = sf['dit'].split()
        if avec_voix:
            a, mots = voix_scene(len(S) - 1, sf['dit'], voix); dur = len(a) / SR
            if len(mots) < len(words) * .6: mots = [(dur * j / len(words), w) for j, w in enumerate(words)]
            sf['audio'], sf['mots'] = a, [m[0] for m in mots][:len(words)] + [dur] * max(0, len(words) - len(mots))
        else:
            dur = len(words) / 2.4; sf['audio'] = np.zeros(int(dur * SR), np.float32); sf['mots'] = [j / 2.4 for j in range(len(words))]
        sf['vdur'] = dur
    kc = sum(1 for s in S if s['vis'] == 'carte')
    cartes = [s for s in S if s['vis'] == 'carte']
    if len(cartes) > 1 and not cartes[-1]['dit'].startswith('Enfin'):
        # des prédictions ont été retirées : la dernière gardée doit commencer par « Enfin »
        sc = cartes[-1]; sc['dit'] = 'Enfin' + sc['dit'][sc['dit'].index(','):]; words = sc['dit'].split()
        if avec_voix:
            a, mots = voix_scene(S.index(sc), sc['dit'], voix); dur = len(a) / SR
            if len(mots) < len(words) * .6: mots = [(dur * j / len(words), w) for j, w in enumerate(words)]
            sc['audio'], sc['mots'] = a, [m[0] for m in mots][:len(words)] + [dur] * max(0, len(words) - len(mots))
        else:
            dur = len(words) / 2.4; sc['audio'] = np.zeros(int(dur * SR), np.float32); sc['mots'] = [j / 2.4 for j in range(len(words))]
        sc['vdur'] = dur
    for i, sc in enumerate(S):
        if sc['vis'] == 'compte' and sc['k'] != kc:
            nsc = compte_scene(sc['na'], sc['nv'], kc); nsc['pause'] = sc['pause']; words = nsc['dit'].split()
            if avec_voix:
                a, mots = voix_scene(i, nsc['dit'], voix); dur = len(a) / SR
                if len(mots) < len(words) * .6: mots = [(dur * j / len(words), w) for j, w in enumerate(words)]
                nsc['audio'], nsc['mots'] = a, [m[0] for m in mots][:len(words)] + [dur] * max(0, len(words) - len(mots))
            else:
                dur = len(words) / 2.4; nsc['audio'] = np.zeros(int(dur * SR), np.float32); nsc['mots'] = [j / 2.4 for j in range(len(words))]
            nsc['vdur'] = dur; S[i] = nsc
    for s in S:
        s['t0'] = t; s['t1'] = t + s['vdur'] + s['pause'] + .3; t = s['t1']
    DUR = min(MAXDUR + .9, t + .6); N = int(DUR * FPS)
    # piste audio : voix + petit fond « Calcul » + fête au taux
    voix_pt = np.zeros(int(DUR * SR) + SR, np.float32)
    for s in S:
        a = int((s['t0'] + .3) * SR); voix_pt[a:a + len(s['audio'])] += s['audio'][:len(voix_pt) - a]
    env = np.convolve(np.abs(voix_pt), np.ones(1600) / 1600, 'same')           # pour la bouche
    sys.path.insert(0, ICI); import sons
    fete_t = next((s['t0'] + 1.2 for s in S if s.get('fete')), None)
    fond = sons.fond(DUR, fete_t, SR)
    mix = fond[:len(voix_pt)] * (1 - .55 * np.clip(env[:len(fond)] * 8, 0, 1))[:, None] if len(fond) <= len(voix_pt) else fond
    n = min(len(mix), len(voix_pt)); out = mix[:n] + voix_pt[:n, None] * 1.0
    out /= max(1e-9, np.abs(out).max()) / .95
    with wave.open('/tmp/app_mix.wav', 'wb') as w:
        w.setnchannels(2); w.setsampwidth(2); w.setframerate(SR); w.writeframes((out * 32767).astype(np.int16).tobytes())
    cmd = ['ffmpeg', '-v', 'error', '-y', '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-s', f'{W}x{H}', '-r', str(FPS), '-i', '-', '-i', '/tmp/app_mix.wav', '-shortest',
           '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '22', '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-b:a', '128k', '-movflags', '+faststart', sortie]
    p = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    for f_ in range(N):
        tt = f_ / FPS
        si = next((i for i, s in enumerate(S) if s['t0'] <= tt < s['t1']), len(S) - 1 if tt >= S[-1]['t0'] else 0)
        sc = S[si]; k = max(0, tt - sc['t0']); img = BG.copy().convert('RGBA')
        visuel(img, sc, k, tt)
        a = int(tt * SR); lvl = float(env[a]) if a < len(env) else 0
        mouth = min(1, lvl * 14); eye = .1 if (tt % 3.1) > 2.95 else 1
        hop = abs(math.sin(tt * 2.4)) * 22; tilt = 5 * math.sin(tt * 1.7)
        happy = 1 if sc['vis'] in ('taux', 'fin') and sc.get('fete', sc['vis'] == 'fin') and lvl < .01 and k > 1 else 0
        if sc.get('fete') and k > 1.2: hop = abs(math.sin(tt * 5)) * 60
        size, cx, cy = (330, W / 2, 1200) if sc['vis'] == 'carte' else (400, W / 2, 1150)
        cy += (1 - ease(tt / .6)) * 900
        lx, ly = ((-.4, -1.6) if sc['vis'] == 'carte' else (0, 0))
        sd = Image.new('RGBA', (W, H), (0, 0, 0, 0)); gy = cy + size / 2 + 30; shv = max(.4, 1 - hop / 220)
        ImageDraw.Draw(sd).ellipse([cx - size * .4 * shv, gy - 18 * shv, cx + size * .4 * shv, gy + 18 * shv], fill=(0, 0, 0, int(110 * shv))); img.alpha_composite(sd)
        B = bot(size, eye, lx, ly, mouth, happy, tt if sc['vis'] == 'intro' and k < 1.5 else 0).rotate(tilt, resample=Image.BICUBIC, expand=True)
        by = cy - hop; img.alpha_composite(B, (int(cx - B.width / 2), int(by - B.height / 2)))
        hl = Image.new('RGBA', (W, H), (0, 0, 0, 0)); hd = ImageDraw.Draw(hl); s_ = size / 440
        if sc['vis'] in ('intro', 'fin'):
            wv = math.sin(tt * 9) * .6; hs = [(-1, 230, 60, 0), (1, 260 + 30 * wv, -170 + 20 * wv, -.9 + wv)]
        elif sc.get('fete'):
            up = abs(math.sin(tt * 5)) * 40; hs = [(-1, 250, -120 - up, -2.4), (1, 250, -120 - up, -.7)]
        else:
            hs = [(-1, 220, 40, 0), (1, 180 + 14 * math.sin(tt * 6), -170, -1.2)]
        for side, dx, dy, ang in hs:
            hand(hd, cx + side * dx * s_, by + dy * s_, int(40 * s_), ang if side > 0 else math.pi - ang)
        img.alpha_composite(hl)
        words = sc['dit'].split(); kk = k - .3
        cur = max([j for j, m in enumerate(sc['mots']) if m <= kk], default=-1) if kk >= 0 else -1
        subtitles(img, words, cur)
        d = ImageDraw.Draw(img); m = "L'Apprenti s'entraîne · simulateur de formation, pas un conseil en investissement"
        d.text(((W - d.textlength(m, font=F('Medium', 27))) / 2, 1846), m, font=F('Medium', 27), fill=GREY)
        p.stdin.write(img.convert('RGB').tobytes())
    p.stdin.close(); p.wait()
    if p.returncode: raise RuntimeError('ffmpeg a échoué')
    return {'duree': round(DUR, 1), 'scenes': [s['dit'] for s in S]}

if __name__ == '__main__':
    a = sys.argv; arg = lambda k, d=None: a[a.index(k) + 1] if k in a else d
    E = json.load(open(os.path.join(ROOT, 'data', 'apprenti.json'), encoding='utf-8'))
    jour = dt.date.fromisoformat(arg('--jour')) if arg('--jour') else None
    sys.path.insert(0, os.path.join(ROOT, 'scripts')); from ferie import est_ferie, aujourd_hui
    if est_ferie(jour or aujourd_hui()):
        print('Jour férié (' + est_ferie(jour or aujourd_hui()) + ') : pas de séance, pas de story.'); sys.exit(3)
    PITCH, RATE = arg('--pitch', PITCH), arg('--rate', RATE)
    r = fabriquer(E, arg('--sortie', '/tmp/apprenti_story.mp4'), arg('--voix', 'fr-FR-HenriNeural'), '--sans-voix' not in a, jour)
    print(json.dumps(r, ensure_ascii=False, indent=1))
