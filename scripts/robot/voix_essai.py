#!/usr/bin/env python3
"""Essais de voix pour l'Apprenti : même phrase, plusieurs voix. Les fichiers vont dans voix/ pour que l'admin choisisse."""
import asyncio, os, subprocess, sys, traceback
LOG = []
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
OUT = os.path.join(ROOT, 'voix'); os.makedirs(OUT, exist_ok=True)
PREFIXE = 'Pub voix'   # essais du 31/12/2026 : voix de femme pour la vidéo publicitaire
TXT = ("Entraîne-toi à investir à la Bourse de Tunis, sans risquer un seul dinar. "
       "Dès l'inscription, tu reçois un portefeuille fictif de quarante mille dinars. "
       "Essaie gratuitement pendant quatorze jours, sur earnmoney point t n.")


def mp3(src, dst, filtre=None):
    cmd = ['ffmpeg', '-v', 'error', '-y', '-i', src] + (['-af', filtre] if filtre else []) + ['-ar', '44100', '-b:a', '128k', dst]
    subprocess.run(cmd, check=True)


async def edge(voice, dst, pitch='+0Hz', rate='+0%'):
    import edge_tts
    await edge_tts.Communicate(TXT, voice, pitch=pitch, rate=rate).save(dst)


ROBOT = 'asetrate=44100*1.18,aresample=44100,atempo=0.85,aecho=0.8:0.5:6:0.35'
essais = [
    ('1 - Denise posee et professionnelle', lambda f: asyncio.run(edge('fr-FR-DeniseNeural', f)), None),
    ('2 - Vivienne chaleureuse', lambda f: asyncio.run(edge('fr-FR-VivienneMultilingualNeural', f)), None),
    ('3 - Eloise jeune et dynamique', lambda f: asyncio.run(edge('fr-FR-EloiseNeural', f)), None),
]
for nom, fab, filtre in essais:
    try:
        tmp = f'/tmp/{nom}.mp3'; fab(tmp); mp3(tmp, os.path.join(OUT, f'{PREFIXE} {nom}.mp3'), filtre); print('ok', nom)
    except Exception as e:
        LOG.append(f'raté {nom} : {traceback.format_exc()[-800:]}')
# voix hors ligne (piper), au cas où le service en ligne ne répondrait plus un jour
open(os.path.join(OUT, 'journal.txt'), 'w').write('\n\n'.join(LOG) or 'tout est bon')
