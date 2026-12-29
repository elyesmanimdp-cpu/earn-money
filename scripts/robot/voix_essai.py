#!/usr/bin/env python3
"""Essais de voix pour l'Apprenti : même phrase, plusieurs voix. Les fichiers vont dans voix/ pour que l'admin choisisse."""
import asyncio, os, subprocess, sys, traceback
LOG = []
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
OUT = os.path.join(ROOT, 'voix'); os.makedirs(OUT, exist_ok=True)
TXT = (  # essai 2
"Salut ! Moi, c'est l'Apprenti. Je vis dans l'application Earn Money. "
       "Chaque soir, je calcule les statistiques de la Bourse de Tunis. Voici mes prédictions pour aujourd'hui !")


def mp3(src, dst, filtre=None):
    cmd = ['ffmpeg', '-v', 'error', '-y', '-i', src] + (['-af', filtre] if filtre else []) + ['-ar', '44100', '-b:a', '128k', dst]
    subprocess.run(cmd, check=True)


async def edge(voice, dst, pitch='+0Hz', rate='+0%'):
    import edge_tts
    await edge_tts.Communicate(TXT, voice, pitch=pitch, rate=rate).save(dst)


ROBOT = 'asetrate=44100*1.18,aresample=44100,atempo=0.85,aecho=0.8:0.5:6:0.35'
essais = [
    ('6 - Eloise voix d enfant', lambda f: asyncio.run(edge('fr-FR-EloiseNeural', f, rate='-5%')), None),
    ('7 - Antoine accent canadien', lambda f: asyncio.run(edge('fr-CA-AntoineNeural', f, rate='-5%')), None),
    ('8 - Jean accent canadien', lambda f: asyncio.run(edge('fr-CA-JeanNeural', f, rate='-5%')), None),
    ('9 - Thierry accent canadien', lambda f: asyncio.run(edge('fr-CA-ThierryNeural', f, rate='-5%')), None),
    ('10 - Gerard accent belge', lambda f: asyncio.run(edge('fr-BE-GerardNeural', f, rate='-5%')), None),
    ('11 - Fabrice accent suisse', lambda f: asyncio.run(edge('fr-CH-FabriceNeural', f, rate='-5%')), None),
    ('12 - Henri jeune et rapide', lambda f: asyncio.run(edge('fr-FR-HenriNeural', f, pitch='+15Hz', rate='+5%')), None),
    ('13 - Eloise petit robot', lambda f: asyncio.run(edge('fr-FR-EloiseNeural', f, rate='-5%')), 'aecho=0.8:0.5:6:0.35,vibrato=f=6:d=0.15'),
]
for nom, fab, filtre in essais:
    try:
        tmp = f'/tmp/{nom}.mp3'; fab(tmp); mp3(tmp, os.path.join(OUT, f'Apprenti voix {nom}.mp3'), filtre); print('ok', nom)
    except Exception as e:
        LOG.append(f'raté {nom} : {traceback.format_exc()[-800:]}')
# voix hors ligne (piper), au cas où le service en ligne ne répondrait plus un jour
open(os.path.join(OUT, 'journal.txt'), 'w').write('\n\n'.join(LOG) or 'tout est bon')
