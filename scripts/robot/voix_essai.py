#!/usr/bin/env python3
"""Essais de voix pour l'Apprenti : même phrase, plusieurs voix. Les fichiers vont dans voix/ pour que l'admin choisisse."""
import asyncio, os, subprocess, sys, traceback
LOG = []
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
OUT = os.path.join(ROOT, 'voix'); os.makedirs(OUT, exist_ok=True)
TXT = ("Salut tout le monde ! Moi, c'est l'Apprenti ! Je vis dans l'application Earn Money ! "
       "Chaque soir, je calcule les statistiques de la Bourse de Tunis. Et voici mes prédictions pour aujourd'hui ! C'est parti !")


def mp3(src, dst, filtre=None):
    cmd = ['ffmpeg', '-v', 'error', '-y', '-i', src] + (['-af', filtre] if filtre else []) + ['-ar', '44100', '-b:a', '128k', dst]
    subprocess.run(cmd, check=True)


async def edge(voice, dst, pitch='+0Hz', rate='+0%'):
    import edge_tts
    await edge_tts.Communicate(TXT, voice, pitch=pitch, rate=rate).save(dst)


ROBOT = 'asetrate=44100*1.18,aresample=44100,atempo=0.85,aecho=0.8:0.5:6:0.35'
essais = [
    ('14 - Eloise pleine d energie', lambda f: asyncio.run(edge('fr-FR-EloiseNeural', f, pitch='+15Hz', rate='+12%')), None),
    ('15 - Eloise tres enthousiaste', lambda f: asyncio.run(edge('fr-FR-EloiseNeural', f, pitch='+30Hz', rate='+18%')), None),
    ('16 - Petit garcon Henri', lambda f: asyncio.run(edge('fr-FR-HenriNeural', f, pitch='+55Hz', rate='+15%')), None),
    ('17 - Petit garcon Remy', lambda f: asyncio.run(edge('fr-FR-RemyMultilingualNeural', f, pitch='+50Hz', rate='+12%')), None),
    ('18 - Vivienne jeune et joyeuse', lambda f: asyncio.run(edge('fr-FR-VivienneMultilingualNeural', f, pitch='+35Hz', rate='+12%')), None),
    ('19 - Petit garcon robot', lambda f: asyncio.run(edge('fr-FR-HenriNeural', f, pitch='+55Hz', rate='+15%')), 'aecho=0.8:0.5:6:0.3'),
]
for nom, fab, filtre in essais:
    try:
        tmp = f'/tmp/{nom}.mp3'; fab(tmp); mp3(tmp, os.path.join(OUT, f'Apprenti voix {nom}.mp3'), filtre); print('ok', nom)
    except Exception as e:
        LOG.append(f'raté {nom} : {traceback.format_exc()[-800:]}')
# voix hors ligne (piper), au cas où le service en ligne ne répondrait plus un jour
open(os.path.join(OUT, 'journal.txt'), 'w').write('\n\n'.join(LOG) or 'tout est bon')
