#!/usr/bin/env python3
"""Dit une liste de textes avec la voix de l'Apprenti (scripts/robot/voix.txt) : un mp3 par texte + le moment de chaque mot.
Usage : python scripts/robot/voix_textes.py textes.json dossier_sortie"""
import asyncio, json, os, sys
import edge_tts
ICI = os.path.dirname(os.path.abspath(__file__))
voix, pitch, rate = [l.strip() for l in open(os.path.join(ICI, 'voix.txt'), encoding='utf-8')][:3]
textes = json.load(open(sys.argv[1], encoding='utf-8')); out = sys.argv[2]; os.makedirs(out, exist_ok=True)

async def un(i, t):
    try:
        c = edge_tts.Communicate(t, voix, rate=rate, pitch=pitch, boundary='WordBoundary')
    except TypeError:
        c = edge_tts.Communicate(t, voix, rate=rate, pitch=pitch)
    mots = []
    with open(os.path.join(out, f'{i:02d}.mp3'), 'wb') as f:
        async for ch in c.stream():
            if ch['type'] == 'audio': f.write(ch['data'])
            elif ch['type'] == 'WordBoundary': mots.append([ch['offset'] / 1e7, ch['text']])
    return mots

json.dump([asyncio.run(un(i, t)) for i, t in enumerate(textes)], open(os.path.join(out, 'mots.json'), 'w'), ensure_ascii=False)
print('ok', len(textes))
