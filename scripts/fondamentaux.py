"""Earn Money (EM) - mise a jour automatique des fondamentaux (BPA, dividende, donc PER et rendement).

Le PC de l'administrateur lit chaque jour les pages « Société » d'ilboursa et depose data/fond.json :
  {"TICKER": {"y": ["2021", ...], "bpa": [..], "dpa": [..]}, ...}
Ce script garde, pour chaque valeur, le dernier exercice publie et l'enregistre dans data/raw.json (cle 'fund').
La page les recoit avec les cours ; une saisie manuelle de l'administrateur pour un exercice au moins
aussi recent reste prioritaire dans l'application.

Usage : python scripts/fondamentaux.py   (a lancer avant scripts/update.py, qui reconstruit la page)
"""
import datetime as dt, json, os, re, sys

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


def calendrier(rows, raw):
    """Calendrier des dividendes ilboursa : [[ticker, [cellules...]], ...] -> raw['div'] = {nom: {m, d, maj}}."""
    div = raw.get('div') or {}
    today = dt.date.today()
    vus = 0
    for tk, cells in rows or []:
        name = M.get(tk)
        if not name:
            continue
        date, montant = None, None
        for c in cells:
            c = (c or '').strip()
            m = re.fullmatch(r'(\d{2})/(\d{2})/(\d{4})', c)
            if m and not date:
                date = f'{m[3]}-{m[2]}-{m[1]}'
            elif montant is None and '%' not in c and re.fullmatch(r'\d+(?:[.,]\d+)?', c.replace('\u00a0', '').replace(' ', '')):
                montant = float(c.replace('\u00a0', '').replace(' ', '').replace(',', '.'))
        if montant is None and not date:
            continue
        div[name] = {'m': montant, 'd': date, 'maj': today.isoformat()}
        vus += 1
        if date and montant is not None:  # historique permanent : sert à verser le dividende dans les portefeuilles
            h = raw.setdefault('divh', {}).setdefault(name, [])
            h[:] = [e for e in h if e['d'] != date] + [{'d': date, 'm': montant}]
            h.sort(key=lambda e: e['d'])
    # on oublie un dividende deja detache depuis plus de 60 jours
    for k in list(div):
        d = div[k].get('d')
        if d and dt.date.fromisoformat(d) < today - dt.timedelta(days=60):
            del div[k]
    raw['div'] = div
    print(f'Calendrier des dividendes : {vus} valeur(s) annoncée(s), {len(div)} suivie(s).')


def main():
    if not os.path.exists(FICHIER):
        print('Pas de data/fond.json : rien à faire.')
        return
    src = json.load(open(FICHIER, encoding='utf-8'))
    raw = json.load(open(RAW, encoding='utf-8'))
    cal = src.pop('_div', None)
    if cal is not None:
        calendrier(cal, raw)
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
    if maj or cal is not None:
        raw['fund'] = fund
        json.dump(raw, open(RAW, 'w', encoding='utf-8'), separators=(',', ':'), ensure_ascii=False)
    print(f'Fondamentaux : {len(maj)} valeur(s) nouvelle(s) ou modifiée(s), {len(fund)} valeurs renseignées au total.')
    for l in maj:
        print('  ' + l)
    os.remove(FICHIER)


if __name__ == '__main__':
    main()
