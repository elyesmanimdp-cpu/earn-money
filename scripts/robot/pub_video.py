#!/usr/bin/env python3
"""Vidéo publicitaire automatique de l'appli Earn Money (format vertical 1080 × 1920, pour Facebook, Instagram et TikTok).

Le robot ouvre le site construit (index.html) dans Chrome, EN LOCAL (file://) : l'appli tourne alors en mode hors ligne, avec un compte
de démonstration fictif créé dans le navigateur seulement (aucun compte sur le serveur, aucun mot de passe réel). Il visite les rubriques,
fait défiler les pages, passe un ordre d'achat fictif, filme chaque scène image par image, puis ajoute :
  - la voix (edge-tts, si disponible ; sinon vidéo muette, durées estimées),
  - les sous-titres (Inter Bold), le logo au début et à la fin ; pas de musique de fond.
Les textes des scènes sont dans SCENES ci-dessous : les modifier suffit pour changer la vidéo.

Usage : python scripts/robot/pub_video.py --sortie "sortie/Earn Money pub.mp4" [--voix fr-FR-DeniseNeural] [--muet] [--chrome /usr/bin/google-chrome]
Dépendances : playwright (python), Chrome ou Chromium, ffmpeg, pillow, numpy ; edge-tts pour la voix.
"""
import argparse, asyncio, json, os, shutil, subprocess, sys, tempfile, textwrap
from PIL import Image, ImageDraw, ImageFont

ICI = os.path.dirname(os.path.abspath(__file__))
RACINE = os.path.dirname(os.path.dirname(ICI))
POLICE = os.path.join(ICI, 'fonts', 'Inter-Bold.otf')
LOGO = os.path.join(ICI, 'bilan', 'logo_vert.png')
W, H, FPS = 1080, 1920, 25
VERT = (46, 204, 135)

# Chaque scène : rubrique à ouvrir, gestes (comme un utilisateur : toucher, taper, faire défiler) et texte dit / sous-titré.
# Gestes : ('toucher', sélecteur CSS ou texte:« … »), ('taper', sélecteur, texte), ('defiler', pixels), ('js', code) ;
# chacun avec l'instant où il commence, en fraction de la durée de la scène.
SCENES = [
    {'type': 'titre', 'texte': "Earn Money : le simulateur de la Bourse de Tunis."},
    {'page': 'connexion', 'texte': "Entraîne-toi à investir à la Bourse de Tunis, sans risquer un seul dinar."},
    {'page': 'accueil', 'gestes': [(0.15, 'defiler', 700)],
     'texte': "Dès l'inscription, tu reçois un portefeuille fictif de quarante mille dinars, avec l'ambiance du marché et les plus forts volumes du jour."},
    {'page': 'marche', 'gestes': [(0.1, 'toucher', '#q'), (0.18, 'taper', '#q', 'BIAT'), (0.62, 'toucher', 'ligne:BIAT')],
     'texte': "Tu cherches une valeur, tu la touches, et son analyse s'ouvre."},
    {'page': None, 'duree': 16, 'gestes': [(0.05, 'defiler', 420, 0.12), (0.22, 'toucher', 'texte:Voir le détail technique'), (0.3, 'defiler', 'fin', 0.62)],
     'texte': "Graphique complet, indicateurs, niveaux d'achat et de vente, actualités : tout est là, avec une conclusion en clair. Acheter, attendre ou vendre."},
    {'page': None, 'haut': True, 'duree': 30, 'ia': ["Que penses-tu de la BIAT en ce moment ?", "Montre-moi la BIAT et la STB sur six mois, en graphique.", "Fais-moi le résumé de la séance."],
     'gestes': [(0.03, 'toucher', '#aiFab'),
                (0.07, 'taper', '#aiQ', 0), (0.16, 'toucher', '#aiGo'),
                (0.38, 'taper', '#aiQ', 1), (0.47, 'toucher', '#aiGo'),
                (0.68, 'taper', '#aiQ', 2), (0.76, 'toucher', '#aiGo'), (0.95, 'toucher', 'pdf')],
     'texte': "Une question ? L'assistant IA te répond, te trace des graphiques, et te prépare un résumé à télécharger en PDF."},
    {'type': 'pdf', 'texte': "Et chaque réponse se télécharge en PDF, prête à garder ou à partager."},
    {'page': None, 'gestes': [(0.0, 'js', "closeAI&&closeAI();document.scrollingElement.scrollTop=0"), (0.12, 'toucher', 'texte:Acheter'), (0.3, 'taper', '#oQty', '50'), (0.72, 'toucher', '#oOk')],
     'texte': "Tu passes tes ordres comme un vrai investisseur, frais de ton intermédiaire compris."},
    {'page': 'portefeuille', 'gestes': [(0.25, 'defiler', 330)], 'texte': "Ta position apparaît dans ton portefeuille, valorisé chaque soir au cours de clôture."},
    {'page': 'direct', 'gestes': [(0.2, 'defiler', 600)], 'texte': "Avec la Bourse en direct, tu suis la séance au fil de la journée."},
    {'page': 'labo', 'gestes': [(0.2, 'defiler', 600)], 'texte': "Dans Mon labo, tu construis tes propres calculs et tes graphiques."},
    {'page': 'apprendre', 'gestes': [(0.15, 'toucher', 'texte:Lire un graphique boursier'), (0.4, 'defiler', 900)],
     'texte': "Et la rubrique Apprendre t'explique chaque indicateur, leçon par leçon."},
    {'page': 'laboplus', 'admin': True, 'haut': True, 'gestes': [(0.04, 'dicter', "courbe de la BIAT sur six mois avec le RSI"), (0.36, 'dicter', "tableau de la STB sur 20 séances"),
                                                   (0.62, 'dicter', "camembert des volumes de la BIAT, de la STB et de la BNA sur trois mois")],
     'texte': "Et le Labo Plus : tu parles, et tes courbes, tes tableaux et tes graphiques s'affichent tout seuls."},
    {'page': 'abonnements', 'gestes': [(0.25, 'defiler', 400)], 'texte': "Le tout à partir de vingt dinars par mois."},
    {'type': 'fin', 'texte': "Essaie gratuitement pendant quatorze jours, sur earnmoney point t n."},
]
SOUS_TITRE_REMPLACE = {'quarante mille dinars': '40\u00a0000\u00a0DT', 'vingt dinars': '20\u00a0DT', 'quatorze jours': '14\u00a0jours', 'earnmoney point t n': 'earnmoney.tn'}

DEMO = """()=>{const em='demo@earnmoney.tn';const u=users();
  u[em]={prenom:'Sami',nom:'Démo',name:'Sami Démo',phone:'00000000',address:'-',city:'Sousse',role:'client',pass:'demo',
    createdAt:new Date().toISOString(),expires:new Date(Date.now()+30*DAY).toISOString(),created:D[LAST],cash:CAPITAL_INITIAL,
    tx:[],sessions:[],plan:'pro',feeRate:FEE_DEFAUT,feeDef:1,nfAsked:1};
  saveUsers(u);ME=em;enter();
  /* le robot tourne sans serveur : les réponses de l'assistant sont calculées par l'appli, pas par Gemini.
     On retire donc la mention « Gemini » de l'écran et du PDF, pour que la vidéo reste honnête. */
  try{eval('aiPdf='+aiPdf.toString().replace('Réponse générée par une IA (Gemini) à partir des données de l’application Earn Money : elle peut contenir des erreurs. ','Démonstration : réponse calculée à partir des données de l’application Earn Money. '))}catch(e){}
  /* rien qui gêne la vidéo : bulle de l'assistant au repos, pas de fenêtre de notification */
  document.querySelectorAll('#nfAskModal,.toast').forEach(x=>x.classList.remove('on'));
  const st=document.createElement('style');st.textContent='#aiPanel .aiNote{display:none!important}#lpTap{position:fixed;z-index:99999;width:44px;height:44px;margin:-22px 0 0 -22px;border-radius:50%;background:rgba(255,255,255,.35);border:3px solid #fff;pointer-events:none;animation:lpTap .5s ease-out forwards}@keyframes lpTap{from{transform:scale(.4);opacity:1}to{transform:scale(1.3);opacity:0}}';document.head.appendChild(st);return true}"""


def police(t):
    return ImageFont.truetype(POLICE, t)


def sous_titre(txt):
    for a, b in SOUS_TITRE_REMPLACE.items():
        txt = txt.replace(a, b)
    return txt


def calque_texte(txt, y_bas=1800):
    """Image transparente 1080×1920 avec le sous-titre dans un bandeau arrondi."""
    im = Image.new('RGBA', (W, H), (0, 0, 0, 0)); d = ImageDraw.Draw(im); f = police(50)
    lignes = textwrap.wrap(sous_titre(txt), 32)
    hl = 64; hh = hl * len(lignes) + 50; y0 = y_bas - hh
    d.rounded_rectangle((60, y0, W - 60, y_bas), 34, fill=(8, 12, 10, 215), outline=VERT + (255,), width=4)
    for i, l in enumerate(lignes):
        w = d.textlength(l, font=f); d.text(((W - w) / 2, y0 + 25 + i * hl), l, font=f, fill=(255, 255, 255, 255))
    return im


def carte(txt, fin=False):
    """Carte de titre / de fin : fond noir dégradé, logo, nom, phrase."""
    im = Image.new('RGB', (W, H), (8, 12, 10)); d = ImageDraw.Draw(im)
    for y in range(H):
        k = y / H; d.line((0, y, W, y), fill=(int(8 + 10 * k), int(12 + 40 * k), int(10 + 25 * k)))
    try:
        lg = Image.open(LOGO).convert('RGBA'); s = 360 / lg.width; lg = lg.resize((360, int(lg.height * s)))
        im.paste(lg, ((W - lg.width) // 2, 520), lg)
    except Exception:
        pass
    f1, f2 = police(110), police(58)
    for t, f, y, c in [('Earn Money', f1, 960, (255, 255, 255)), ('Simulateur de la Bourse de Tunis', f2, 1110, VERT)]:
        w = d.textlength(t, font=f); d.text(((W - w) / 2, y), t, font=f, fill=c)
    if fin:
        for t, f, y, c in [('14 jours d’essai gratuit', police(72), 1300, (255, 255, 255)), ('earnmoney.tn', police(96), 1440, VERT)]:
            w = d.textlength(t, font=f); d.text(((W - w) / 2, y), t, font=f, fill=c)
    return im


async def voix(txt, chemin, nom_voix):
    import edge_tts
    await edge_tts.Communicate(txt, nom_voix).save(chemin)


def duree(chemin):
    r = subprocess.run(['ffprobe', '-v', 'error', '-show_entries', 'format=duration', '-of', 'json', chemin], capture_output=True, text=True)
    return float(json.loads(r.stdout)['format']['duration'])


JS_CIBLE = """(c)=>{let el=null;
  if(c.startsWith('texte:')){const t=c.slice(6);el=[...document.querySelectorAll('button,a,summary,.lesson,b,span,div')].filter(e=>e.offsetParent!==null&&e.textContent.trim().startsWith(t)).sort((a,b)=>a.textContent.length-b.textContent.length)[0]}
  else if(c.startsWith('ligne:')){const t=c.slice(6);el=[...document.querySelectorAll('tr,.row,[data-n],[onclick]')].find(e=>e.offsetParent!==null&&e.textContent.trim().split(/\\s{2,}|\\n/)[0].trim()===t)||[...document.querySelectorAll('tbody tr')].find(e=>e.offsetParent!==null&&e.textContent.includes(t))}
  else el=document.querySelector(c);
  if(!el)return null;el.scrollIntoView({block:'nearest'});const r=el.getBoundingClientRect();window.__cible=el;return[r.left+r.width/2,r.top+r.height/2]}"""


async def filmer(dossier, chrome, durees):
    """Images de chaque scène (PNG 1080×1920) : dossier/sNN/fNNNN.png. Les gestes sont joués comme par un utilisateur."""
    from playwright.async_api import async_playwright
    async with async_playwright() as p:
        b = await p.chromium.launch(executable_path=chrome or None, args=['--no-sandbox', '--allow-file-access-from-files'])
        ctx = await b.new_context(accept_downloads=True, viewport={'width': 405, 'height': 720}, device_scale_factor=8 / 3, is_mobile=True, has_touch=True, locale='fr-FR')
        pg = await ctx.new_page()
        await pg.goto('file://' + os.path.join(RACINE, 'index.html')); await pg.wait_for_timeout(2500)
        connecte = False; reponse_ia = ''
        for k, sc in enumerate(SCENES):
            dd = os.path.join(dossier, f's{k:02d}'); os.makedirs(dd, exist_ok=True)
            n = max(1, int(durees[k] * FPS))
            if sc.get('type'):
                continue
            if sc['page'] != 'connexion' and not connecte:
                await pg.evaluate(DEMO); connecte = True; await pg.wait_for_timeout(1500)
            if sc.get('admin'):   # le Labo Plus est réservé à l'administrateur : le compte fictif le devient pour cette scène
                await pg.evaluate("()=>{const u=users();u[ME].role='admin';saveUsers(u)}")
            if sc['page'] and sc['page'] != 'connexion':
                await pg.evaluate("()=>{document.querySelectorAll('.modal.on').forEach(m=>m.classList.remove('on'));try{closeAI()}catch(e){}}")
                await pg.evaluate(f"location.hash='#{sc['page']}'"); await pg.wait_for_timeout(1400)
                await pg.evaluate("document.scrollingElement.scrollTop=0")
            if sc.get('ia'):
                # réponses de l'assistant composées avec les données de l'appli (pas de serveur ici, donc pas de vraie IA) :
                # 1. la lecture technique de la page Analyse, 2. un graphique tracé par l'appli, 3. le résumé chiffré de la séance
                reponses = await pg.evaluate("""()=>{const box=[...document.querySelectorAll('div,section')].find(e=>/^En clair/.test(e.textContent.trim())&&e.textContent.length<600);
                  const t=box?box.innerText.trim().replace(/^En clair\\s*/,''):'';const jr=dfr(D[LAST]);const pc=x=>(x>=0?'+':'')+x.toFixed(2).replace('.',',')+' %';
                  const perf=(n,k)=>{const c=DATA.stocks[n].c;let i=LAST-k;while(i>0&&c[i]==null)i--;return c[LAST]/c[i]*100-100};
                  const r1='D’après les cours de clôture du '+jr+', voici la lecture technique de la BIAT :\\n\\n'+t+'\\n\\nCe n’est pas un conseil en investissement : à toi de décider.\\n\\n_9 question(s) restante(s) aujourd’hui_';
                  const r2='Voici la BIAT et la STB sur les six derniers mois (base 100) :\\n\\n[[GRAPHIQUE|BIAT,STB|126]]\\n\\nSur la période, la BIAT fait **'+pc(perf('BIAT',126))+'** et la STB **'+pc(perf('STB',126))+'**.\\n\\n_8 question(s) restante(s) aujourd’hui_';
                  let up=0,dn=0,top=null,tv=0;for(const n of TRADABLE){const c=DATA.stocks[n].c,v=DATA.stocks[n].v;if(c[LAST]==null||c[LAST-1]==null)continue;if(c[LAST]>c[LAST-1])up++;else if(c[LAST]<c[LAST-1])dn++;const cap=(v[LAST]||0)*c[LAST];if(cap>tv){tv=cap;top=n}}
                  const ti=DATA.stocks['TUNINDEX'].c,tvar=ti[LAST]/ti[LAST-1]*100-100;
                  const r3='**Résumé de la séance du '+jr+'**\\n\\n- TUNINDEX : **'+ti[LAST].toFixed(2).replace('.',',')+'** ('+pc(tvar)+')\\n- '+up+' valeurs en hausse, '+dn+' en baisse\\n- Plus forts capitaux échangés : **'+top+'** ('+Math.round(tv).toLocaleString('fr-FR')+' DT)\\n\\nTu peux télécharger cette réponse en PDF avec le bouton ci-dessous.\\n\\n_7 question(s) restante(s) aujourd’hui_';
                  return [r1,r2,r3]}""")
                envoyes = 0
            faits = set(); y0 = None; prec = None
            for i in range(n):
                t = i / max(1, n - 1); change = False
                for g_i, g in enumerate(sc.get('gestes', [])):
                    t0, typ = g[0], g[1]
                    if t < t0:
                        continue
                    if typ == 'defiler':
                        if y0 is None or g_i not in faits:
                            y0 = await pg.evaluate("document.scrollingElement.scrollTop"); faits.add(g_i)
                        if g[2] == 'fin' and 'fin' not in faits:
                            faits.add('fin'); g = list(g); g[2] = await pg.evaluate("document.scrollingElement.scrollHeight-innerHeight") - y0; sc['gestes'][g_i] = tuple(g)
                        a = min(1, (t - t0) / (g[3] if len(g) > 3 else 0.3)); e = a * a * (3 - 2 * a)
                        await pg.evaluate(f"document.scrollingElement.scrollTop={int(y0 + g[2] * e)}"); change = change or a < 1
                    elif typ == 'dicter':   # comme la dictée du Labo Plus : les mots arrivent, puis « exécuter »
                        if g_i in faits:
                            continue
                        mots = g[2].split(); nb = min(len(mots), int((t - t0) * durees[k] * 3.2) + 1)   # environ 3 mots par seconde, comme une vraie dictée
                        await pg.evaluate("(v)=>{LPP.txt=v;lpAfficher()}", ' '.join(mots[:nb])); change = True
                        if nb >= len(mots):
                            faits.add(g_i)
                            await pg.evaluate("(v)=>{LPP.txt='';lpMorceau(v+' exécuter')}", g[2]); await pg.wait_for_timeout(500)
                    elif typ == 'taper':
                        if g_i in faits:
                            continue
                        txt = sc['ia'][g[3]] if isinstance(g[3], int) else g[3]
                        nb = min(len(txt), int((t - t0) * durees[k] * 16) + 1)   # 16 caractères par seconde
                        await pg.evaluate("([s,v])=>{const x=document.querySelector(s);if(x&&x.value!==v){x.value=v;x.dispatchEvent(new Event('input',{bubbles:true}))}}", [g[2], txt[:nb]])
                        change = True
                        if nb >= len(txt):
                            faits.add(g_i)
                    elif g_i not in faits:
                        faits.add(g_i); change = True
                        if typ == 'js':
                            await pg.evaluate(f"()=>{{try{{{g[2]}}}catch(e){{}}}}")
                        elif typ == 'toucher':
                            xy = await pg.evaluate(JS_CIBLE, '#aiLog [data-aipdf]:last-of-type' if g[2] == 'pdf' else g[2])
                            if g[2] == 'pdf':
                                xy = await pg.evaluate("()=>{const b=[...document.querySelectorAll('#aiLog [data-aipdf]')].pop();if(!b)return null;b.scrollIntoView({block:'center'});window.__cible=b;const r=b.getBoundingClientRect();return[r.left+r.width/2,r.top+r.height/2]}")
                            if xy:
                                await pg.evaluate("([x,y])=>{const o=document.getElementById('lpTap');if(o)o.remove();const d=document.createElement('div');d.id='lpTap';d.style.left=x+'px';d.style.top=y+'px';document.body.appendChild(d)}", xy)
                                if g[2] == '#aiFab':
                                    await pg.evaluate("()=>{try{openAI()}catch(e){}}")
                                elif g[2] == '#aiGo' and sc.get('ia'):
                                    await pg.evaluate("""(r)=>{const q=$('aiQ').value;aiHist.push({r:'u',t:q},{r:'a',t:r});$('aiQ').value='';closeAI();openAI();
                                      setTimeout(()=>{const l=$('aiLog');if(l){const u=[...l.children].filter(x=>x.textContent.includes(q)).pop();if(u){l.scrollTop+=u.getBoundingClientRect().top-l.getBoundingClientRect().top-10}else l.scrollTop=l.scrollHeight}},60)}""", reponses[envoyes]); envoyes += 1
                                elif g[2] == 'pdf':
                                    try:
                                        async with pg.expect_download(timeout=20000) as dl:
                                            await pg.evaluate("()=>window.__cible.click()")
                                        await (await dl.value).save_as(os.path.join(dossier, 'reponse.pdf'))
                                    except Exception as e:
                                        print('PDF non obtenu :', e)
                                else:
                                    await pg.evaluate("()=>{const e=window.__cible;if(e){e.dispatchEvent(new MouseEvent('click',{bubbles:true,cancelable:true}))}}")
                                await pg.wait_for_timeout(350)
                            else:
                                print('cible introuvable :', g[2])
                f = os.path.join(dd, f'f{i:04d}.png')
                if prec and not change and i % 6:
                    os.link(prec, f)
                else:
                    await pg.screenshot(path=f); prec = f
        await b.close()


def assembler(dossier, durees, audios, sortie, muet):
    clips = []
    for k, sc in enumerate(SCENES):
        dd = os.path.join(dossier, f's{k:02d}'); os.makedirs(dd, exist_ok=True)
        st = os.path.join(dd, 'st.png'); clip = os.path.join(dd, 'clip.mp4')
        if sc.get('type') == 'pdf':
            img = os.path.join(dd, 'f0000.png'); pdf = os.path.join(dossier, 'reponse.pdf')
            fondp = Image.new('RGB', (W, H), (40, 44, 42))
            if os.path.exists(pdf):
                subprocess.run(['pdftoppm', '-png', '-r', '150', '-f', '1', '-l', '1', pdf, os.path.join(dd, 'page')], check=False)
                pp = [f for f in os.listdir(dd) if f.startswith('page') and f.endswith('.png')]
                if pp:
                    pg_ = Image.open(os.path.join(dd, pp[0])).convert('RGB'); pg_ = pg_.crop((0, 0, pg_.width, int(pg_.height * 0.42)))   # le haut de la page, là où est la réponse
                    zk = min(960 / pg_.width, 1500 / pg_.height); pg_ = pg_.resize((int(pg_.width * zk), int(pg_.height * zk)))
                    y_ = max(120, (1500 - pg_.height) // 2); ombre = Image.new('RGB', (pg_.width + 16, pg_.height + 16), (20, 22, 21)); fondp.paste(ombre, ((W - pg_.width) // 2 - 4, y_ + 8))
                    fondp.paste(pg_, ((W - pg_.width) // 2 - 8, y_))
            fondp.save(img)
            calque_texte(sc['texte']).save(st)
            src = ['-loop', '1', '-t', f'{durees[k]:.2f}', '-i', img]
        elif sc.get('type'):
            carte(sc['texte'], fin=sc['type'] == 'fin').save(os.path.join(dd, 'f0000.png'))
            Image.new('RGBA', (W, H), (0, 0, 0, 0)).save(st)   # la carte porte déjà son texte
            src = ['-loop', '1', '-t', f'{durees[k]:.2f}', '-i', os.path.join(dd, 'f0000.png')]
        else:
            calque_texte(sc['texte'], 470 if sc.get('haut') else 1800).save(st)
            src = ['-framerate', str(FPS), '-i', os.path.join(dd, 'f%04d.png')]
        fondu = f"fade=t=in:st=0:d=0.25,fade=t=out:st={max(0, durees[k] - 0.25):.2f}:d=0.25"
        subprocess.run(['ffmpeg', '-y', '-v', 'error', *src, '-i', st, '-filter_complex',
                        f"[0:v]scale={W}:{H}:force_original_aspect_ratio=decrease,pad={W}:{H}:(ow-iw)/2:(oh-ih)/2:color=black,setsar=1[b];[b][1:v]overlay=0:0,{fondu},format=yuv420p[v]",
                        '-map', '[v]', '-r', str(FPS), '-t', f'{durees[k]:.2f}', '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '20', clip], check=True)
        clips.append(clip)
    liste = os.path.join(dossier, 'liste.txt')
    open(liste, 'w').write(''.join(f"file '{c}'\n" for c in clips))
    video = os.path.join(dossier, 'video.mp4')
    subprocess.run(['ffmpeg', '-y', '-v', 'error', '-f', 'concat', '-safe', '0', '-i', liste, '-c', 'copy', video], check=True)
    total = sum(durees)
    # piste son : voix de chaque scène à son début + fond sonore discret
    import numpy as np
    SR = 48000
    sys.path.insert(0, ICI)
    y = np.zeros((int(SR * total), 2))   # pas de musique de fond (demande de l'admin) : la voix seule
    if not muet:
        t0 = 0.0
        for k, a in enumerate(audios):
            if a:
                wav = a + '.wav'
                subprocess.run(['ffmpeg', '-y', '-v', 'error', '-i', a, '-ac', '2', '-ar', str(SR), '-f', 's16le', wav], check=True)
                v = np.frombuffer(open(wav, 'rb').read(), dtype=np.int16).reshape(-1, 2) / 32768.0
                i = int((t0 + 0.35) * SR); j = min(len(y), i + len(v)); y[i:j] += v[:j - i]
            t0 += durees[k]
    y = np.clip(y, -1, 1); pcm = os.path.join(dossier, 'son.raw'); (y * 32767).astype(np.int16).tofile(pcm)
    os.makedirs(os.path.dirname(os.path.abspath(sortie)), exist_ok=True)
    subprocess.run(['ffmpeg', '-y', '-v', 'error', '-i', video, '-f', 's16le', '-ar', str(SR), '-ac', '2', '-i', pcm,
                    '-map', '0:v', '-map', '1:a', '-c:v', 'copy', '-c:a', 'aac', '-b:a', '160k', '-shortest', '-movflags', '+faststart', sortie], check=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--sortie', default='sortie/Earn Money pub.mp4')
    ap.add_argument('--voix', default='fr-FR-DeniseNeural')   # voix choisie par l'admin le 31/12/2026
    ap.add_argument('--muet', action='store_true', help='sans voix (essai sans Internet)')
    ap.add_argument('--chrome', default=shutil.which('google-chrome') or shutil.which('chromium') or '')
    a = ap.parse_args()
    if not os.path.exists(os.path.join(RACINE, 'index.html')):
        sys.exit('index.html introuvable : lancer d’abord python scripts/update.py --build-only')
    dossier = tempfile.mkdtemp(prefix='pub_')
    audios, durees = [], []
    for k, sc in enumerate(SCENES):
        a_ = None
        if not a.muet:
            try:
                a_ = os.path.join(dossier, f'voix{k:02d}.mp3'); asyncio.run(voix(sc['texte'], a_, a.voix))
            except Exception as e:
                print('voix indisponible :', e); a_ = None; a.muet = True
        d = duree(a_) + 0.9 if a_ else max(2.8, len(sc['texte']) / 15)
        if sc.get('gestes'):
            d = max(d, 2.5 + 1.2 * len(sc['gestes']))
        if sc.get('page') == 'laboplus':
            d = max(d, 13)
        if sc.get('duree'):
            d = max(d, sc['duree'])
        audios.append(a_); durees.append(round(d, 2))
    print('durées :', durees, '· total', round(sum(durees), 1), 's')
    asyncio.run(filmer(dossier, a.chrome, durees))
    assembler(dossier, durees, audios, a.sortie, a.muet)
    print('Vidéo :', a.sortie)


if __name__ == '__main__':
    main()
