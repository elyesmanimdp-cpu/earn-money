#!/usr/bin/env python3
"""Publications Facebook / Instagram planifiées depuis la page admin « Publications ».

Chaque heure (robot-publications.yml) :
  1. lit la table Supabase « publications » : celles au statut « planifie » dont l'heure est arrivée ;
  2. passe chacune « en_cours », fabrique une image carrée (logo, titre, earnmoney.tn), la dépose sur la branche
     « publications » du dépôt pour avoir un lien public ;
  3. publie la photo avec le texte sur le mur de la page Facebook, puis le même post sur Instagram ;
  4. vérifie que les deux posts existent, puis passe la publication « publie » avec les liens (ou « erreur » avec la raison).
Option --essai : n'écrit rien et ne publie rien, montre ce qui serait publié et fabrique les images dans sortie/.
"""
import json, os, sys, time, urllib.parse, urllib.request, urllib.error, datetime, subprocess, tempfile, shutil, textwrap
ICI = os.path.dirname(os.path.abspath(__file__)); RACINE = os.path.dirname(os.path.dirname(ICI))
sys.path.insert(0, ICI)
SB_URL = 'https://ddlpozknvfrmnzvoloqv.supabase.co'
ESSAI = '--essai' in sys.argv
LIEN = '\n\n👉 Essaie gratuitement l’application : https://earnmoney.tn'   # toujours à la fin de la publication


def avec_lien(t, instagram=False):
    return t.rstrip() + LIEN + (' (lien dans la bio)' if instagram else '')


def sb(method, path, body=None):
    key = os.environ.get('SUPABASE_SECRET_KEY', '').strip()
    if not key: raise SystemExit('Secret SUPABASE_SECRET_KEY manquant.')
    h = {'apikey': key, 'Authorization': 'Bearer ' + key, 'Content-Type': 'application/json', 'Prefer': 'return=representation',
         'User-Agent': 'EarnMoney-publications/1.0'}   # pas « Mozilla » : Supabase croirait à un navigateur et refuserait la clé secrète
    req = urllib.request.Request(SB_URL + path, method=method, data=json.dumps(body).encode() if body is not None else None, headers=h)
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.loads(r.read().decode() or 'null')
    except urllib.error.HTTPError as e:
        raise SystemExit(f'Supabase a refusé ({method} {path[:50]}, HTTP {e.code}) : ' + e.read().decode(errors='replace')[:300])


def maj(pid, **champs):
    champs['maj'] = datetime.datetime.now(datetime.timezone.utc).isoformat()
    if ESSAI: print('  (essai) maj', pid, champs); return
    sb('PATCH', f'/rest/v1/publications?id=eq.{urllib.parse.quote(pid)}', champs)


def image(titre, chemin):
    """Image 1080×1080 : fond sombre dégradé, logo, titre de l'amélioration, earnmoney.tn."""
    from PIL import Image, ImageDraw, ImageFont
    W = 1080; im = Image.new('RGB', (W, W), (8, 12, 10)); d = ImageDraw.Draw(im)
    for y in range(W):
        k = y / W; d.line((0, y, W, y), fill=(int(8 + 10 * k), int(14 + 46 * k), int(12 + 28 * k)))
    try:
        lg = Image.open(os.path.join(ICI, 'bilan', 'logo_vert.png')).convert('RGBA'); lg = lg.resize((220, int(lg.height * 220 / lg.width)))
        im.paste(lg, ((W - 220) // 2, 120), lg)
    except Exception: pass
    f = lambda t: ImageFont.truetype(os.path.join(ICI, 'fonts', 'Inter-Bold.otf'), t)
    d.text(((W - d.textlength('Earn Money', font=f(64))) / 2, 380), 'Earn Money', font=f(64), fill=(255, 255, 255))
    lignes = textwrap.wrap(titre, 24)[:4]; y = 520
    for l in lignes:
        d.text(((W - d.textlength(l, font=f(70))) / 2, y), l, font=f(70), fill=(46, 204, 135)); y += 88
    d.text(((W - d.textlength('earnmoney.tn', font=f(56))) / 2, 940), 'earnmoney.tn', font=f(56), fill=(255, 255, 255))
    im.save(chemin, quality=92)


def heberger(chemin):
    """Dépose l'image sur la branche « publications » du dépôt (remplacée à chaque fois) et renvoie son lien public."""
    depot = os.environ['GITHUB_REPOSITORY']; nom = os.path.basename(chemin); d = tempfile.mkdtemp()
    shutil.copy(chemin, os.path.join(d, nom))
    g = lambda *a: subprocess.run(['git', '-C', d, *a], check=True, capture_output=True)
    g('init', '-q'); g('checkout', '-q', '-b', 'publications'); g('add', nom)
    g('-c', 'user.name=Earn Money Robot', '-c', 'user.email=robot@earnmoney.tn', 'commit', '-q', '-m', 'image de publication')
    g('push', '-q', '-f', f'https://x-access-token:{os.environ["GITHUB_TOKEN"]}@github.com/{depot}.git', 'publications')
    lien = f'https://raw.githubusercontent.com/{depot}/publications/{nom}'
    for _ in range(12):
        try:
            with urllib.request.urlopen(urllib.request.Request(lien, method='HEAD'), timeout=30) as r:
                if r.status == 200: return lien
        except Exception: pass
        time.sleep(5)
    return lien


def main():
    textes = {x['id']: x for x in json.load(open(os.path.join(RACINE, 'data', 'publications.json'), encoding='utf-8'))}
    maintenant = datetime.datetime.now(datetime.timezone.utc).isoformat()
    a_faire = sb('GET', f'/rest/v1/publications?or=(statut.eq.planifie,and(statut.eq.erreur,fb_id.not.is.null,ig_id.is.null))&planifie_at=lte.{urllib.parse.quote(maintenant)}&select=*&order=planifie_at')
    print(f'{len(a_faire)} publication(s) dont l\'heure est arrivée.')
    if not a_faire: return
    import publier_facebook as pf
    pid, nom_page = pf.page(); igid, iguser = pf.compte_instagram(pid); T = urllib.parse.quote(pf.TOKEN)
    print(f'Page : {nom_page} · Instagram : {iguser}')
    os.makedirs(os.path.join(RACINE, 'sortie'), exist_ok=True)
    for p in a_faire:
        x = textes.get(p['id'])
        if not x:
            maj(p['id'], statut='erreur', erreur='Texte introuvable dans publications.json'); continue
        print('→', x['titre'])
        if ESSAI:
            image(x['titre'], os.path.join(RACINE, 'sortie', f"pub-{p['id']}.jpg")); continue
        maj(p['id'], statut='en_cours', erreur=None)
        try:
            img = os.path.join(RACINE, 'sortie', f"pub-{p['id']}-{int(time.time())}.jpg"); image(x['titre'], img); lien = heberger(img)
            # Facebook : publication texte sur le mur (sans image), avec le lien de l'appli → aperçu du site.
            # Une photo publiée par l'API allait dans la rubrique Photos sans toujours paraître sur le mur.
            if p.get('fb_id'):   # déjà sur Facebook (reprise après une erreur Instagram) : on ne la republie pas
                champs = {'fb_id': p['fb_id'], 'lien_fb': p.get('lien_fb')}
            else:
                fb = pf.appel('POST', f'{pf.API}/{pid}/feed', {'message': avec_lien(x['texte']), 'link': 'https://earnmoney.tn', 'access_token': pf.TOKEN})
                post_fb = fb.get('id')
                v = pf.appel('GET', f'{pf.API}/{post_fb}?fields=permalink_url&access_token={T}')
                champs = {'fb_id': post_fb, 'lien_fb': v.get('permalink_url')}
                maj(p['id'], **champs)   # mémorisé tout de suite : une erreur Instagram ne fera plus republier Facebook
            if igid and p.get('ig_id'):   # déjà sur Instagram : on ne la republie pas là-bas (republication Facebook seule)
                champs.update(ig_id=p['ig_id'], lien_ig=p.get('lien_ig'))
            elif igid:
                c = pf.appel('POST', f'{pf.API}/{igid}/media', {'image_url': lien, 'caption': avec_lien(x['texte'], True), 'access_token': pf.TOKEN})
                for _ in range(20):
                    st = pf.appel('GET', f"{pf.API}/{c['id']}?fields=status_code&access_token={T}")
                    if st.get('status_code') == 'FINISHED': break
                    time.sleep(5)
                pub = None
                for essai in range(6):   # « Media ID is not available » : Instagram n'a pas fini de préparer l'image, on réessaie
                    try:
                        pub = pf.appel('POST', f'{pf.API}/{igid}/media_publish', {'creation_id': c['id'], 'access_token': pf.TOKEN}); break
                    except BaseException as e:
                        if essai == 5 or 'not available' not in str(e): raise
                        time.sleep(20)
                vi = {}
                for essai in range(4):
                    try:
                        vi = pf.appel('GET', f"{pf.API}/{pub['id']}?fields=permalink&access_token={T}"); break
                    except BaseException:
                        time.sleep(10)
                champs.update(ig_id=pub['id'], lien_ig=vi.get('permalink'))
            maj(p['id'], statut='publie', publie_at=datetime.datetime.now(datetime.timezone.utc).isoformat(), erreur=None, **champs)
            print('   publiée :', champs.get('lien_fb'), champs.get('lien_ig'))
        except BaseException as e:
            maj(p['id'], statut='erreur', erreur=str(e)[:300]); print('   ERREUR :', e)


if __name__ == '__main__':
    main()
