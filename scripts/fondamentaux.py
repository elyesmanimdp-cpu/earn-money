"""Earn Money (EM) - mise a jour automatique des fondamentaux (BPA, dividende, donc PER et rendement).

Le PC de l'administrateur lit chaque jour les pages « Société » d'ilboursa et depose data/fond.json :
  {"TICKER": {"y": ["2021", ...], "bpa": [..], "dpa": [..]}, ...}
Ce script garde, pour chaque valeur, le dernier exercice publie et l'enregistre dans data/raw.json (cle 'fund').
La page les recoit avec les cours ; une saisie manuelle de l'administrateur pour un exercice au moins
aussi recent reste prioritaire dans l'application.

Usage : python scripts/fondamentaux.py   (a lancer avant scripts/update.py, qui reconstruit la page)
"""
import json, os, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from update import M  # mnemonique ilboursa -> nom de la valeur dans l'application

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FICHIER = os.path.join(ROOT, 'data', 'fond.json')
RAW = os.path.join(ROOT, 'data', 'raw.json')


def dernier(v):
    """Dernier exercice ayant un BPA : (annee, bpa, dpa) ou None."""
    ys, bpa, dpa = v.get('y') or [], v.get('bpa') or [], v.get('dpa') or []
    for i in range(len(ys) - 1, -1, -1):
        b = bpa[i] if i < len(bpa) else None
        if b is not None:
            d = dpa[i] if i < len(dpa) else None
            return ys[i], round(b, 3), round(max(d or 0, 0), 3)
    return None


def main():
    if not os.path.exists(FICHIER):
        print('Pas de data/fond.json : rien à faire.')
        return
    src = json.load(open(FICHIER, encoding='utf-8'))
    raw = json.load(open(RAW, encoding='utf-8'))
    fund = raw.get('fund') or {}
    maj = []
    for tk, v in src.items():
        name = M.get(tk)
        d = dernier(v) if name and v and not v.get('err') else None
        if not d:
            continue
        annee, bpa, dpa = d
        old = fund.get(name) or {}
        if str(old.get('annee') or '') > annee:  # ilboursa n'affiche plus un exercice deja connu : on garde le plus recent
            continue
        if (old.get('bpa'), old.get('dpa'), str(old.get('annee') or '')) != (bpa, dpa, annee):
            fund[name] = {'bpa': bpa, 'dpa': dpa, 'annee': annee, 'source': 'ilboursa'}
            maj.append(f'{name} {annee} : BPA {bpa} · dividende {dpa}')
    if maj:
        raw['fund'] = fund
        json.dump(raw, open(RAW, 'w', encoding='utf-8'), separators=(',', ':'), ensure_ascii=False)
    print(f'Fondamentaux : {len(maj)} valeur(s) nouvelle(s) ou modifiée(s), {len(fund)} valeurs renseignées au total.')
    for l in maj:
        print('  ' + l)
    os.remove(FICHIER)


if __name__ == '__main__':
    main()
