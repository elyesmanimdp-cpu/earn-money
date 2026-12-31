"""Publie une ou plusieurs vidéos en story sur la page Facebook Earn Money et sur le compte Instagram
earn_money.tn relié à la page (API Graph de Meta).

Usage :
  python publier_facebook.py --verifier            vérifie seulement le jeton (lecture, ne publie rien)
  python publier_facebook.py video1.mp4 [video2]   publie chaque vidéo en story (Facebook puis Instagram)
  options : --facebook-seul / --instagram-seul

Le jeton de la page est lu dans la variable d'environnement META_PAGE_TOKEN (secret GitHub) :
il n'est jamais écrit dans le code ni affiché.
Story vidéo : format vertical 9:16, 60 secondes au plus (nos stories font 36 et 57 s).
"""
import json, os, sys, time, urllib.error, urllib.parse, urllib.request

API = 'https://graph.facebook.com/v21.0'
TOKEN = os.environ.get('META_PAGE_TOKEN', '').strip()


def appel(methode, url, donnees=None, entetes=None, corps=None):
    if donnees is not None:
        corps = urllib.parse.urlencode(donnees).encode()
    req = urllib.request.Request(url, data=corps, method=methode, headers=entetes or {})
    try:
        with urllib.request.urlopen(req, timeout=300) as r:
            return json.loads(r.read().decode() or '{}')
    except urllib.error.HTTPError as e:
        msg = e.read().decode(errors='replace')
        try: msg = json.loads(msg).get('error', {}).get('message', msg)
        except Exception: pass
        raise SystemExit(f'Erreur Meta ({e.code}) : {msg}')


def page():
    if not TOKEN: raise SystemExit('META_PAGE_TOKEN absent : ajoute le secret dans GitHub.')
    p = appel('GET', f'{API}/me?fields=id,name&access_token={urllib.parse.quote(TOKEN)}')
    return p['id'], p.get('name', '?')


def compte_instagram(pid):
    """Identifiant du compte Instagram professionnel relié à la page (None si aucun)."""
    d = appel('GET', f'{API}/{pid}?fields=instagram_business_account{{id,username}}&access_token={urllib.parse.quote(TOKEN)}')
    ig = d.get('instagram_business_account')
    return (ig['id'], ig.get('username', '?')) if ig else (None, None)


def heberger_github(chemin):
    """Dépose la vidéo sur la branche « stories-instagram » du dépôt (remplacée à chaque fois) et renvoie son lien public.
    Instagram télécharge sans problème depuis GitHub (le lien Facebook, lui, est refusé : erreur 2207076)."""
    import shutil, subprocess, tempfile
    depot = os.environ['GITHUB_REPOSITORY']
    nom = f'story-{int(time.time())}.mp4'
    d = tempfile.mkdtemp()
    shutil.copy(chemin, os.path.join(d, nom))
    g = lambda *a: subprocess.run(['git', '-C', d, *a], check=True, capture_output=True)
    g('init', '-q'); g('checkout', '-q', '-b', 'stories-instagram'); g('add', nom)
    g('-c', 'user.name=Earn Money Robot', '-c', 'user.email=robot@earnmoney.tn', 'commit', '-q', '-m', 'story Instagram du jour')
    g('push', '-q', '-f', f'https://x-access-token:{os.environ["GITHUB_TOKEN"]}@github.com/{depot}.git', 'stories-instagram')
    lien = f'https://raw.githubusercontent.com/{depot}/stories-instagram/{nom}'
    for _ in range(12):   # attendre que le lien réponde
        try:
            with urllib.request.urlopen(urllib.request.Request(lien, method='HEAD'), timeout=30) as r:
                if r.status == 200: return lien
        except Exception: pass
        time.sleep(5)
    return lien


def heberger_video(pid, chemin):
    """Dépose la vidéo sur la page en mode NON publié (invisible pour les abonnés) pour obtenir un lien public
    que Instagram peut télécharger. Renvoie (id_video, lien)."""
    limite = '----EarnMoney' + str(int(time.time()))
    with open(chemin, 'rb') as f: contenu = f.read()
    parties = []
    for k, v in (('published', 'false'), ('access_token', TOKEN)):
        parties.append(f'--{limite}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode())
    parties.append(f'--{limite}\r\nContent-Disposition: form-data; name="source"; filename="story.mp4"\r\nContent-Type: video/mp4\r\n\r\n'.encode())
    corps = b''.join(parties) + contenu + f'\r\n--{limite}--\r\n'.encode()
    d = appel('POST', f'https://graph-video.facebook.com/v21.0/{pid}/videos', entetes={'Content-Type': 'multipart/form-data; boundary=' + limite}, corps=corps)
    vid = d['id']
    for _ in range(40):
        try: v = appel('GET', f'{API}/{vid}?fields=source,status&access_token={urllib.parse.quote(TOKEN)}')
        except SystemExit: v = {}   # la vidéo vient d'arriver : Facebook ne la montre pas encore
        if v.get('source') and (v.get('status') or {}).get('video_status') in (None, 'ready'): return vid, v['source']
        time.sleep(10)
    raise SystemExit('La vidéo déposée pour Instagram n\'est pas prête.')


def format_instagram(chemin):
    """Réencode la vidéo au format exact demandé par Instagram (H.264 High, 30 i/s, AAC 44,1 kHz stéréo).
    Nos voix de synthèse sortent en 24 kHz mono, que Instagram peut refuser (erreur 2207076)."""
    import subprocess
    sortie = '/tmp/instagram_' + os.path.basename(chemin).replace(' ', '_')
    subprocess.run(['ffmpeg', '-v', 'error', '-y', '-i', chemin, '-c:v', 'libx264', '-profile:v', 'high', '-level', '4.1',
                    '-pix_fmt', 'yuv420p', '-r', '30', '-b:v', '5M', '-maxrate', '8M', '-bufsize', '10M',
                    '-c:a', 'aac', '-ar', '44100', '-ac', '2', '-b:a', '128k', '-movflags', '+faststart', sortie], check=True)
    return sortie


def publier_instagram(pid, igid, chemin):
    """Story vidéo Instagram : la vidéo est déposée (non publiée) sur la page pour avoir un lien public,
    Instagram la télécharge depuis ce lien, puis la copie temporaire est supprimée."""
    lien_direct = next((a.split('=', 1)[1] for a in sys.argv if a.startswith('--video-url=')), None)
    if lien_direct:
        vid, lien = None, lien_direct
    elif os.environ.get('GITHUB_TOKEN') and os.environ.get('GITHUB_REPOSITORY'):
        vid, lien = None, heberger_github(format_instagram(chemin))
    else:
        chemin = format_instagram(chemin)
        vid, lien = heberger_video(pid, chemin)
    try:
        c = appel('POST', f'{API}/{igid}/media', {'media_type': 'STORIES', 'video_url': lien, 'access_token': TOKEN})
        cid = c['id']
        # Instagram traite la vidéo : on attend qu'elle soit prête (jusqu'à 5 minutes)
        for _ in range(30):
            st = appel('GET', f'{API}/{cid}?fields=status_code,status&access_token={urllib.parse.quote(TOKEN)}')
            code = st.get('status_code')
            if code == 'FINISHED': break
            if code in ('ERROR', 'EXPIRED'): raise SystemExit(f'Instagram a refusé la vidéo : {st.get("status")}')
            time.sleep(10)
        else:
            raise SystemExit('Instagram met trop de temps à traiter la vidéo.')
        fin = appel('POST', f'{API}/{igid}/media_publish', {'creation_id': cid, 'access_token': TOKEN})
        print(f'  story Instagram publiée : {os.path.basename(chemin)} -> {fin.get("id") or fin}')
    finally:
        if vid:
            try: appel('DELETE', f'{API}/{vid}?access_token={urllib.parse.quote(TOKEN)}')
            except SystemExit as e: print('  (copie temporaire non supprimée :', e, ')')


def publier(pid, chemin):
    taille = os.path.getsize(chemin)
    # 1) ouverture de l'envoi
    d = appel('POST', f'{API}/{pid}/video_stories', {'upload_phase': 'start', 'access_token': TOKEN})
    vid, url = d['video_id'], d['upload_url']
    # 2) envoi du fichier
    with open(chemin, 'rb') as f:
        r = appel('POST', url, entetes={'Authorization': 'OAuth ' + TOKEN, 'offset': '0', 'file_size': str(taille)}, corps=f.read())
    if not r.get('success', True): raise SystemExit(f'Envoi du fichier refusé : {r}')
    # 3) publication de la story
    for essai in range(6):
        try:
            fin = appel('POST', f'{API}/{pid}/video_stories', {'upload_phase': 'finish', 'video_id': vid, 'access_token': TOKEN})
            break
        except SystemExit as e:
            if essai == 5: raise
            print('  traitement de la vidéo en cours, nouvel essai dans 20 s…', e); time.sleep(20)
    print(f'  story Facebook publiée : {os.path.basename(chemin)} -> {fin.get("post_id") or fin}')


def legende_bilan():
    import datetime
    j = (datetime.datetime.utcnow() + datetime.timedelta(hours=1)).strftime('%d/%m/%Y')
    return (f"📊 Bilan de la séance du {j} à la Bourse de Tunis, avec Nour et l'Apprenti.\n"
            "Plus fortes hausses, plus fortes baisses et résultat des prédictions du matin.\n"
            "#Bourse #Tunisie #BVMT #EarnMoney\n\n👉 Essaie gratuitement l’application : https://earnmoney.tn")


def reel_facebook(pid, chemin, texte):
    """Reel sur la page Facebook (reste sur la page, contrairement à la story)."""
    taille = os.path.getsize(chemin)
    d = appel('POST', f'{API}/{pid}/video_reels', {'upload_phase': 'start', 'access_token': TOKEN})
    vid, url = d['video_id'], d['upload_url']
    with open(chemin, 'rb') as f:
        r = appel('POST', url, entetes={'Authorization': 'OAuth ' + TOKEN, 'offset': '0', 'file_size': str(taille)}, corps=f.read())
    if not r.get('success', True): raise SystemExit(f'Envoi du Reel refusé : {r}')
    for essai in range(6):
        try:
            fin = appel('POST', f'{API}/{pid}/video_reels', {'upload_phase': 'finish', 'video_id': vid, 'video_state': 'PUBLISHED',
                                                             'description': texte, 'access_token': TOKEN})
            break
        except SystemExit as e:
            if essai == 5: raise
            print('  traitement du Reel en cours, nouvel essai dans 20 s…', e); time.sleep(20)
    print(f'  Reel Facebook publié : {os.path.basename(chemin)} -> {fin.get("post_id") or vid}')


def reel_instagram(pid, igid, chemin, texte):
    """Reel Instagram (reste sur le profil et dans le fil)."""
    if os.environ.get('GITHUB_TOKEN') and os.environ.get('GITHUB_REPOSITORY'):
        lien = heberger_github(format_instagram(chemin))
    else:
        raise SystemExit('Hébergement de la vidéo impossible hors de GitHub.')
    c = appel('POST', f'{API}/{igid}/media', {'media_type': 'REELS', 'video_url': lien, 'caption': texte, 'share_to_feed': 'true', 'access_token': TOKEN})
    cid = c['id']
    for _ in range(36):
        st = appel('GET', f'{API}/{cid}?fields=status_code,status&access_token={urllib.parse.quote(TOKEN)}')
        if st.get('status_code') == 'FINISHED': break
        if st.get('status_code') in ('ERROR', 'EXPIRED'): raise SystemExit(f'Instagram a refusé le Reel : {st.get("status")}')
        time.sleep(10)
    else:
        raise SystemExit('Instagram met trop de temps à traiter le Reel.')
    fin = appel('POST', f'{API}/{igid}/media_publish', {'creation_id': cid, 'access_token': TOKEN})
    print(f'  Reel Instagram publié : {os.path.basename(chemin)} -> {fin.get("id") or fin}')


def main():
    pid, nom = page()
    print(f'Page Facebook : {nom} ({pid})')
    igid, ignom = compte_instagram(pid)
    print(f'Compte Instagram relié : @{ignom} ({igid})' if igid else 'Aucun compte Instagram relié à la page.')
    if '--verifier' in sys.argv:
        print('Jeton valide : rien n\'a été publié (simple vérification).'); return
    fichiers = [a for a in sys.argv[1:] if a.endswith('.mp4') and os.path.exists(a)]
    if not fichiers: print('Aucune vidéo à publier.'); return
    if '--reel-seul' in sys.argv:   # bilan de 18 h 30 : le même film publié aussi en Reel (reste sur la page et le profil)
        ko = 0
        for f in fichiers:
            if '--instagram-seul' not in sys.argv:
                try: reel_facebook(pid, f, legende_bilan())
                except SystemExit as e: ko += 1; print(f'  ÉCHEC Reel Facebook : {e}')
            if igid and '--facebook-seul' not in sys.argv:
                try: reel_instagram(pid, igid, f, legende_bilan())
                except SystemExit as e: ko += 1; print(f'  ÉCHEC Reel Instagram : {e}')
        if ko: sys.exit(1)
        return
    fb = '--instagram-seul' not in sys.argv
    ig = '--facebook-seul' not in sys.argv and igid
    ko = 0
    for f in fichiers:
        if fb:
            try: publier(pid, f)
            except SystemExit as e: ko += 1; print(f'  ÉCHEC Facebook pour {os.path.basename(f)} : {e}')
        if ig:
            try: publier_instagram(pid, igid, f)
            except SystemExit as e: ko += 1; print(f'  ÉCHEC Instagram pour {os.path.basename(f)} : {e}')
    if ko: sys.exit(1)


if __name__ == '__main__':
    main()
