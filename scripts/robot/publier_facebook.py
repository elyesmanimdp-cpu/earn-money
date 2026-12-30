"""Publie une ou plusieurs vidéos en story sur la page Facebook Earn Money (API Graph de Meta).

Usage :
  python publier_facebook.py --verifier            vérifie seulement le jeton (lecture, ne publie rien)
  python publier_facebook.py video1.mp4 [video2]   publie chaque vidéo en story de la page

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
    print(f'  story publiée : {os.path.basename(chemin)} -> {fin.get("post_id") or fin}')


def main():
    pid, nom = page()
    print(f'Page Facebook : {nom} ({pid})')
    if '--verifier' in sys.argv:
        print('Jeton valide : rien n\'a été publié (simple vérification).'); return
    fichiers = [a for a in sys.argv[1:] if a.endswith('.mp4') and os.path.exists(a)]
    if not fichiers: print('Aucune vidéo à publier.'); return
    ko = 0
    for f in fichiers:
        try: publier(pid, f)
        except SystemExit as e: ko += 1; print(f'  ÉCHEC pour {os.path.basename(f)} : {e}')
    if ko: sys.exit(1)


if __name__ == '__main__':
    main()
