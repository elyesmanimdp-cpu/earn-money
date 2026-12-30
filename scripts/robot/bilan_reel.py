"""Story du bilan de séance de 18 h 30 avec Nour (modèle validé le 29/12/2026).
Lit les cours du jour dans data/raw.json et le résultat des prédictions du matin dans data/apprenti.json,
puis fabrique la vidéo verticale de 30 s. Usage : python bilan_reel.py [--sortie fichier.mp4] [--jour AAAA-MM-JJ]
Sort avec le code 3 (rien à faire) si la dernière séance n'est pas le jour demandé."""
import os, sys, json, math, subprocess, datetime
from PIL import Image, ImageDraw, ImageFont
import numpy as np
ICI = os.path.dirname(os.path.abspath(__file__)); RACINE = os.path.dirname(os.path.dirname(ICI)); B = os.path.join(ICI, 'bilan')
sys.path.insert(0, ICI); import apprenti_reel as R

a = sys.argv; arg = lambda k, d=None: a[a.index(k) + 1] if k in a else d
OUT = arg('--sortie', os.path.join(RACINE, 'apercu', 'bilan.mp4'))
W, H, FPS = 1080, 1920, 30
T_ALERTE_FIN = 17.8
T_NOUR = 22.2                      # fin des informations : Nour lève les yeux et dit au revoir
PAROLE = 247 / 30                  # durée de la prise où elle parle (8,2 s)
T_CTA = T_NOUR + PAROLE            # logo de fin
DUR = round(T_CTA + 6.0, 2)        # 6 s de logo, avec la voix « Earn Money… » par-dessus
VOIX_LOGO = 0.9                    # la voix de Nour démarre pendant le tracé du logo

# ---------- données du jour ----------
raw = json.load(open(os.path.join(RACINE, 'data', 'raw.json'), encoding='utf-8'))
dates = raw['dates']; JOUR = arg('--jour', dates[-1])
if JOUR not in dates:
    print('Pas de séance le', JOUR); sys.exit(3)
D = dates.index(JOUR); S = raw['stocks']
def var(s):
    c0, c1 = s['c'][D - 1], s['c'][D]
    return (c1 / c0 - 1) if c0 and c1 else None
IDX = S['TUNINDEX']['c'][D]; IDXCH = var(S['TUNINDEX']) or 0.0
act = {n: s for n, s in S.items() if 'TUNINDEX' not in n.upper()}
CAPX = sum((s['v'][D] or 0) * (s['c'][D] or 0) for s in act.values() if s['v'][D])
TITRES = sum((s['v'][D] or 0) for s in act.values() if s['v'][D])
lst = [(n, s['c'][D], var(s)) for n, s in act.items() if s['v'][D] and var(s) is not None]
UP = sorted([x for x in lst if x[2] > 0], key=lambda x: -x[2])[:3]
DOWN = sorted([x for x in lst if x[2] < 0], key=lambda x: x[2])[:3]
APP = {"A": (0, 0), "V": (0, 0)}; VENTE = []
try:
    ap = json.load(open(os.path.join(RACINE, 'data', 'apprenti.json'), encoding='utf-8'))
    for e in ap.get('journal', []):
        r_ = e.get('res') or {}
        if r_.get('d') == JOUR:
            o = r_.get('off') or {}
            APP = {c: ((o.get(c) or {}).get('ok', 0), (o.get(c) or {}).get('ok', 0) + (o.get(c) or {}).get('ko', 0)) for c in 'AV'}
except Exception as x:
    print('Apprenti illisible :', x)
if '--demo-app' in sys.argv:   # démo : --demo-app "okA,nA,okV,nV"
    _d = [int(x) for x in sys.argv[sys.argv.index('--demo-app') + 1].split(',')]; APP = {'A': (_d[0], _d[1]), 'V': (_d[2], _d[3])}
TOT_OK = APP['A'][0] + APP['V'][0]; TOT_N = APP['A'][1] + APP['V'][1]
PCT = round(100 * TOT_OK / TOT_N) if TOT_N else 0
MOOD = 'fache' if PCT < 50 else 'neutre' if PCT <= 60 else 'joie'
JOURS = ['Lundi', 'Mardi', 'Mercredi', 'Jeudi', 'Vendredi', 'Samedi', 'Dimanche']
MOIS = ['janvier', 'février', 'mars', 'avril', 'mai', 'juin', 'juillet', 'août', 'septembre', 'octobre', 'novembre', 'décembre']
dj = datetime.date.fromisoformat(JOUR)
DATE = f'{JOURS[dj.weekday()]} {dj.day} {MOIS[dj.month - 1]} {dj.year}'
DATE_COURTE = f'{dj.day} {MOIS[dj.month - 1]}'
print('Bilan du', DATE, '| TUNINDEX', IDX, f'{100*IDXCH:+.2f} %', '| capitaux', round(CAPX), '| hausses', UP, '| baisses', DOWN, '| Apprenti', APP)

F = lambda w, s: R.F(w, s)
WHITE, GOLD, GREY = (245, 245, 240), (214, 178, 98), (170, 190, 182)
GREEN, RED = (46, 204, 113), (255, 92, 92)
MOOD_COL = {'fache': RED, 'neutre': (255, 204, 64), 'joie': GREEN}[MOOD]
base = Image.open(os.path.join(B, 'studio_bg.png')).convert('RGB')
logo = Image.open(os.path.join(B, 'logo_vert.png')).convert('RGB')
lmask = Image.new('L', logo.size, 0); ImageDraw.Draw(lmask).ellipse([62, 62, 938, 938], fill=255)

def ease(t):
    t = max(0.0, min(1.0, t)); return 1 - (1 - t) ** 3


def fr(x, d=2):
    s = f'{abs(x):,.{d}f}'.replace(',', ' ').replace('.', ',')
    return s


def pct(x):
    return ('+' if x > 0 else '−') + fr(100 * x) + ' %'


def center(d, y, text, font, fill, alpha=1.0, img=None):
    w = d.textlength(text, font=font)
    sw = max(3, font.size // 12)
    d.text(((W - w) / 2, y), text, font=font, fill=fill, stroke_width=sw, stroke_fill=(5, 20, 16))


def paste_logo(img, size, cy, a):
    if size < 4 or a <= 0: return
    lg = logo.resize((size, size), Image.LANCZOS); m = lmask.resize((size, size), Image.LANCZOS)
    if a < 1: m = m.point(lambda v: int(v * a))
    img.paste(lg, ((W - size) // 2, int(cy - size / 2)), m)


def layer_alpha(img, overlay, a):
    if a <= 0: return img
    if a >= 1: return overlay
    return Image.blend(img, overlay, a)


def card(d, y, name, price, ch, col, slide):
    x = 80 + int((1 - ease(slide)) * W)
    d.rounded_rectangle([x, y, x + 920, y + 170], radius=28, fill=(8, 48, 38), outline=col, width=4)
    d.text((x + 40, y + 28), name, font=F('Bold', 52), fill=WHITE)
    d.text((x + 40, y + 100), f'{fr(price, 3)} DT', font=F('Medium', 38), fill=GREY)
    t = pct(ch); w = d.textlength(t, font=F('Bold', 64))
    d.text((x + 880 - w, y + 50), t, font=F('Bold', 64), fill=col)



def draw_logo(img, size, cx, cy, t):
    """Logo anime comme a l'ouverture de l'appli : cercle trace, fleche tracee, eclat et point dore."""
    SS=3; S=size*SS; L=Image.new('RGBA',(S,S),(0,0,0,0)); d=ImageDraw.Draw(L)
    u=S/100
    # disque vert (radial)
    for i in range(60,0,-1):
        r=50*u*i/60; k=i/60
        col=tuple(int(a*(1-k)+b*k) for a,b in zip((18,112,90),(4,29,22)))
        d.ellipse([S/2-r,S/2-r,S/2+r,S/2+r],fill=col+(255,))
    gold=(212,169,62,255); light=(247,227,160,255)
    # anneau interieur (fixe, 60 %)
    r=39*u; d.ellipse([50*u-r,50*u-r,50*u+r,50*u+r],outline=(212,169,62,150),width=max(1,int(0.8*u)))
    # anneau exterieur trace de 0,1 s a 1,1 s
    f=ease((t-0.1)/1.0)
    if f>0:
        r=46*u; d.arc([50*u-r,50*u-r,50*u+r,50*u+r],0,360*f,fill=gold,width=int(2.4*u))
    # fleche tracee de 0,7 s a 1,8 s
    pts=[(24,66),(40,49),(52,58),(75,31)]
    seg=[math.dist(pts[j],pts[j+1]) for j in range(3)]; tot=sum(seg)
    f=ease((t-0.7)/1.1)*tot
    if f>0:
        out=[pts[0]]; acc=0
        for j in range(3):
            if acc+seg[j]<=f: out.append(pts[j+1]); acc+=seg[j]
            else:
                q=(f-acc)/seg[j]; a,b=pts[j],pts[j+1]; out.append((a[0]+(b[0]-a[0])*q,a[1]+(b[1]-a[1])*q)); break
        P=[(x*u,y*u) for x,y in out]; w=int(5*u)
        d.line(P,fill=light,width=w,joint='curve')
        for x,y in (P[0],P[-1]): d.ellipse([x-w/2,y-w/2,x+w/2,y+w/2],fill=light)
    # eclat 1,7 s -> 2,45 s
    if 1.7<=t<2.45:
        k=(t-1.7)/0.75; rr=6*u*(0.6+3.9*k); al=int(240*(1-k))
        d.ellipse([75*u-rr,31*u-rr,75*u+rr,31*u+rr],fill=(255,243,196,al))
    # point dore 1,7 s -> 2,2 s (rebond)
    if t>=1.7:
        k=min(1,(t-1.7)/0.5); sc=0.2+0.8*(1-math.cos(k*math.pi*1.25)*(1-k)) if k<1 else 1
        rr=6*u*max(0.2,min(1.15,sc))
        d.ellipse([75*u-rr,31*u-rr,75*u+rr,31*u+rr],fill=gold)
    L=L.resize((size,size),Image.LANCZOS)
    img.paste(L,(int(cx-size/2),int(cy-size/2)),L)

def lower_third(img, text, a=1.0, slide=1.0):
    x = int(-W * (1 - ease(slide)))
    ov = Image.new('RGBA', (W, H), (0, 0, 0, 0)); od = ImageDraw.Draw(ov)
    od.rectangle([x, 1716, x + W, 1920], fill=(4, 26, 20, int(105 * a)))   # bandeau semi-transparent : on voit les mains à travers
    od.rectangle([x, 1716, x + 22, 1920], fill=GOLD + (int(255 * a),))
    od.text((x + 60, 1730), 'EARN MONEY', font=F('Bold', 40), fill=GOLD + (int(255 * a),), stroke_width=3, stroke_fill=(0, 0, 0, int(255 * a)))
    od.text((x + 60, 1850), 'Simulateur de formation, pas un conseil en investissement', font=F('Medium', 33), fill=(235, 242, 238, int(255 * a)), stroke_width=3, stroke_fill=(0, 0, 0, int(255 * a)))
    od.text((x + 60, 1784), text, font=F('Medium', 44), fill=WHITE + (int(255 * a),), stroke_width=3, stroke_fill=(0, 0, 0, int(255 * a)))
    img.paste(ov, (0, 0), ov)


def _load(path):
    raw_ = subprocess.run(['ffmpeg', '-v', 'error', '-i', path, '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-'], capture_output=True).stdout
    fs = W * H * 3; return [Image.frombytes('RGB', (W, H), raw_[k:k + fs]) for k in range(0, len(raw_) - fs + 1, fs)]
# Nour : une seule piste verticale (prise muette prolongée, puis prise où elle parle), déjà posée dans le studio

class Muette:
    """Lit la prise muette de Nour image par image (sans tout charger en mémoire)."""
    def __init__(self, path):
        self.p = subprocess.Popen(['ffmpeg', '-v', 'error', '-i', path, '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-'], stdout=subprocess.PIPE)
        self.k = -1; self.img = None
    def at(self, k):
        while self.k < k:
            b = self.p.stdout.read(W * H * 3)
            if len(b) < W * H * 3: break
            self.img = Image.frombytes('RGB', (W, H), b); self.k += 1
        return self.img
MU = Muette(os.path.join(B, 'nour_track.mp4')); SIL_N = 913
def still_at(t):
    return MU.at(min(SIL_N - 1, int(t * FPS))).copy()

DK, DGOLD, DGREY, DGREEN, DRED = (255, 255, 255), (255, 204, 64), (236, 242, 240), (0, 235, 120), (255, 64, 64)
DMAP = {WHITE: DK, GOLD: DGOLD, GREY: DGREY, GREEN: DGREEN, RED: DRED}

def rouge_colere(B, a):
    """Rouge de colère : la tête du robot se teinte de rouge (a de 0 à 1)."""
    if a <= 0: return B
    arr = np.asarray(B).astype(np.float32); rgb = arr[..., :3]
    tint = np.array([235, 40, 40], np.float32)
    w = (0.38 * a * (rgb.mean(axis=2, keepdims=True) / 255) ** 1.5)   # les parties claires rougissent, l'écran du visage reste lisible
    arr[..., :3] = rgb * (1 - w) + tint * w
    return Image.fromarray(arr.clip(0, 255).astype(np.uint8), 'RGBA')


def vapeur(img, x, y, sz, q):
    """Petits nuages de vapeur par bouffées : une seule colonne, du haut du crâne vers le haut, du petit au plus grand."""
    L = Image.new('RGBA', img.size, (0, 0, 0, 0)); d = ImageDraw.Draw(L); cx0 = x + sz / 2; top = y + sz * 0.12
    for b in (0.15, 1.05):            # deux bouffées, avec une pause entre les deux
        for j in range(3):
            ph = (q - b - j * 0.16) / 0.75
            if not 0 <= ph <= 1: continue
            cy = top - ph * sz * 0.5; r = sz * (0.035 + 0.06 * ph); al = int(220 * (1 - ph) ** 0.7)
            cx = cx0 + sz * 0.03 * math.sin(ph * 6)
            d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=(255, 255, 255, al), outline=(205, 205, 205, al), width=2)
    if img.mode == 'RGBA': img.alpha_composite(L)
    else: img.paste(L, (0, 0), L)


class Pills:
    """Textes posés sur des rectangles blancs presque opaques, derrière chaque ligne."""
    def __init__(self, img):
        self.img = img; self.ov = Image.new('RGBA', (W, H), (0, 0, 0, 0)); self.od = ImageDraw.Draw(self.ov); self.txt = []
    def center(self, y, text, font, fill):
        w = self.od.textlength(text, font=font); x = (W - w) / 2
        bb = self.od.textbbox((x, y), text, font=font)
        self.txt.append(((x, y), text, font, DMAP.get(fill, fill)))
    def row(self, y, name, price, right, col, slide):
        x = 90 + int((1 - ease(slide)) * W)
        self.txt.append(((x + 14, y + 14), name, F('ExtraBold', 48), DK))
        self.txt.append(((x + 14, y + 72), f'{fr(price, 3)} DT', F('Bold', 34), DGREY))
        f = F('ExtraBold', 62); w = self.od.textlength(right, font=f)
        self.txt.append(((x + 886 - w, y + 30), right, f, DMAP.get(col, col)))
    def done(self):
        base = self.img.convert('RGBA'); base.alpha_composite(self.ov)
        d = ImageDraw.Draw(base)
        for pos, t, f, c in self.txt: d.text(pos, t, font=f, fill=c, stroke_width=max(4, f.size // 11), stroke_fill=(255, 255, 255) if c == DRED else (0, 0, 0))
        return base.convert('RGB')

def frame(n):
    t = n / FPS
    if t < T_NOUR:
        img = still_at(t)
        P = Pills(img)
        if t < 2.6:
            P.center(470, 'E A R N   M O N E Y', F('ExtraBold', 46), WHITE)
            P.center(560, 'Bilan de la séance', F('ExtraBold', 80), GOLD)
            P.center(670, DATE, F('Bold', 44), GREY)
        elif t < 6.0:
            k = ease((t - 2.6) / 1.4)
            P.center(390, 'TUNINDEX', F('Bold', 62), WHITE)
            P.center(480, fr(IDX * (0.97 + 0.03 * k)), F('ExtraBold', 140), WHITE)
            if t > 3.6:
                col = RED if IDXCH < 0 else GREEN
                P.center(680, ('▼ ' if IDXCH < 0 else '▲ ') + pct(IDXCH), F('Bold', 84), col)
                P.center(810, 'Variation du jour', F('Bold', 40), GREY)
        elif t < 9.0:
            k = ease((t - 6.0) / 1.3)
            P.center(390, 'Volume du marché', F('Bold', 62), GOLD)
            P.center(490, fr(CAPX * k / 1e6) + ' MDT', F('ExtraBold', 118), WHITE)
            P.center(630, 'de capitaux échangés', F('Bold', 40), GREY)
            if t > 6.8:
                P.center(705, fr(TITRES * min(1, (t - 6.8) / 1.0), 0), F('Bold', 84), WHITE)
                P.center(815, 'titres échangés', F('Bold', 40), GREY)
        elif t < 13.4:
            P.center(390, 'Plus fortes hausses', F('ExtraBold', 66), GREEN)
            for j, (nme, p, c) in enumerate(UP):
                P.row(475 + j * 118, nme, p, pct(c), GREEN, (t - 9.3 - j * 0.45) / 0.6)
        elif t < 17.8:
            P.center(390, 'Plus fortes baisses', F('ExtraBold', 66), RED)
            for j, (nme, p, c) in enumerate(DOWN):
                P.row(475 + j * 118, nme, p, pct(c), RED, (t - 13.7 - j * 0.45) / 0.6)
        elif t < T_ALERTE_FIN:
            P.center(385, 'Alertes du jour', F('Bold', 60), GOLD)
            P.center(462, "Aucune alerte d'achat : TUNINDEX sous sa MM 50", F('Bold', 32), WHITE)
            P.center(512, 'Alertes de vente', F('Bold', 44), RED)
            for j, (nme, p, sc) in enumerate(VENTE):
                tx = 'Score ' + ('−' if sc < 0 else '+') + fr(abs(sc), 1).replace(',0', '')
                P.row(570 + j * 110, nme, p, tx, RED, (t - 18.2 - j * 0.45) / 0.6)
        else:
            k = t - T_ALERTE_FIN
            P.center(390, 'L’Apprenti ce matin', F('ExtraBold', 64), GOLD)
            for r_, (c_, lab_, col_) in enumerate((('A', 'Achats', GREEN), ('V', 'Ventes', RED))):
                ok_, n_ = APP[c_]; g = ease((k - 0.4 - r_ * 0.4) / 0.7)
                if g <= 0: continue
                y_ = 470 + r_ * 150
                P.center(y_, lab_, F('Bold', 46), col_)
                P.center(y_ + 56, (f'{int(round(ok_ * g))} sur {n_} justes' if n_ else 'aucune prédiction'), F('ExtraBold', 64) if n_ else F('Bold', 46), WHITE)
            if TOT_N and k > 1.3:   # total et pourcentage sur la même ligne (le pourcentage monte)
                g = ease((k - 1.8) / 0.8)
                t1, t2 = f'Total : {TOT_OK} sur {TOT_N} justes  ·  ', f'{int(round(PCT * g))} %'
                f1, f2 = F('ExtraBold', 54), F('ExtraBold', 70)
                w1, w2 = P.od.textlength(t1, font=f1), P.od.textlength(f'{PCT} %', font=f2); x0 = (W - w1 - w2) / 2
                P.txt.append(((x0, 800), t1, f1, DMAP.get(WHITE, WHITE)))
                if g > 0: P.txt.append(((x0 + w1, 788), t2, f2, DMAP.get(MOOD_COL, MOOD_COL)))
        img = P.done()
        if t >= T_ALERTE_FIN:
            k = t - T_ALERTE_FIN; sz = 190; x_, y_ = 40, 560 - 8 * abs(math.sin(t * 2.4))
            if TOT_N and k > 2.7:   # réaction au pourcentage : fâché < 50 %, « bof » 50 à 60 %, joie > 60 %
                q = k - 2.7; sz = int(190 + 22 * ease(q / 0.35))
                if MOOD == 'fache':
                    B = R.bot(sz, 0.55, 0, 1, 0, 0, mood='fache'); x_ = 40 + 9 * math.sin(q * 38) * max(0, 1 - q / 1.2); y_ = 545
                    B = rouge_colere(B, ease(q / 0.6))
                elif MOOD == 'neutre':
                    B = R.bot(sz, 1, 1.5 * math.sin(q * 3), 0, 0, 0, mood='neutre').rotate(7 * math.sin(q * 3.2), resample=Image.BICUBIC); y_ = 545
                else:
                    B = R.bot(sz, 1, 0, 0, 1, 1); y_ = 545 - 60 * abs(math.sin(q * 5.5))
            else:
                B = R.bot(sz, 0.1 if (t % 3.1) > 2.95 else 1, 0, 0, 0, 0)
            img.paste(B, (int(x_), int(y_)), B)
            if TOT_N and k > 2.7 and MOOD == 'fache': vapeur(img, int(x_), int(y_), sz, k - 2.7)
        lab = 'Bilan de la séance du ' + DATE_COURTE if t < 17.8 else 'L’Apprenti · résultat du matin'
        lower_third(img, lab, 1.0, (t - 0.3) / 0.7)
        return img
    if t < T_CTA:
        img = still_at(t)
        lower_third(img, 'À demain pour une nouvelle séance', 1, 1)
        return img
    k = t - T_CTA
    ov = base.copy()
    draw_logo(ov, 300, W // 2, 560, k)
    od = ImageDraw.Draw(ov)
    if k > 1.6:
        center(od, 760, 'E A R N   M O N E Y', F('SemiBold', 50), WHITE)
    if k > 2.0:
        center(od, 860, 'Toutes vos alertes et analyses', F('Bold', 56), WHITE)
        center(od, 935, 'Entraînez-vous sans risquer un dinar', F('Bold', 50), GOLD)
    if k > 2.4:
        od.rounded_rectangle([190, 1050, 890, 1180], radius=65, fill=GOLD)
        center(od, 1078, 'earnmoney.tn', F('Bold', 64), (255, 255, 255))
        center(od, 1235, "14 jours d'essai gratuit", F('Medium', 48), WHITE)
    center(od, 1560, 'Simulateur de formation, pas un conseil en investissement', F('Regular', 28), GREY)
    return layer_alpha(still_at(t), ov, ease(k / 0.4))



os.makedirs(os.path.dirname(OUT) or '.', exist_ok=True)
FOND = os.path.join(RACINE, 'audio', 'fond-actualites.mp3')
cmd = ['ffmpeg', '-v', 'error', '-y', '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-s', f'{W}x{H}', '-r', str(FPS), '-i', '-',
       '-i', FOND, '-i', os.path.join(B, 'nour_aurevoir.wav'), '-i', os.path.join(B, 'nour_voice.wav'), '-i', os.path.join(B, 'cling.wav'),
       '-filter_complex', f"[1:a]atrim=0:{DUR},volume='if(between(t,{T_NOUR+1.5},{T_CTA+VOIX_LOGO+4.3}),0.22,0.9)':eval=frame,afade=t=in:d=0.8,afade=t=out:st={DUR-1.5}:d=1.5[m];[2:a]adelay={int(T_NOUR*1000)}|{int(T_NOUR*1000)},volume=1.5[p];[3:a]adelay={int((T_CTA+VOIX_LOGO)*1000)}|{int((T_CTA+VOIX_LOGO)*1000)},volume=1.6[v];[4:a]adelay={int((T_CTA+1.7)*1000)}|{int((T_CTA+1.7)*1000)}[c];[m][p][v][c]amix=inputs=4:duration=first:normalize=0[a]",
       '-map', '0:v', '-map', '[a]', '-t', str(DUR),
       '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '20', '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-b:a', '128k', '-movflags', '+faststart', OUT]
p = subprocess.Popen(cmd, stdin=subprocess.PIPE)
for n in range(int(FPS * DUR)):
    p.stdin.write(frame(n).tobytes())
p.stdin.close(); p.wait()
try: MU.p.kill()
except Exception: pass
print('Vidéo :', OUT, 'code', p.returncode); sys.exit(p.returncode)
