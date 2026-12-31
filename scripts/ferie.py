"""Earn Money (EM) - jours sans séance à la Bourse de Tunis (data/feries.json).

est_ferie(jour) -> nom de la fête, ou '' si c'est un jour de séance possible.
En ligne de commande : python scripts/ferie.py [AAAA-MM-JJ]  -> code 3 si jour férié ou week-end (heure de Tunis par défaut), 0 sinon.
"""
import datetime as dt, json, os, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def est_ferie(jour):
    jour = jour if isinstance(jour, str) else jour.isoformat()
    try:
        return json.load(open(os.path.join(ROOT, 'data', 'feries.json'), encoding='utf-8')).get('jours', {}).get(jour, '')
    except (OSError, ValueError):
        return ''


def aujourd_hui():
    return (dt.datetime.now(dt.timezone.utc) + dt.timedelta(hours=1)).date()


if __name__ == '__main__':
    j = dt.date.fromisoformat(sys.argv[1]) if len(sys.argv) > 1 else aujourd_hui()
    f = est_ferie(j) or ('week-end' if j.weekday() >= 5 else '')
    print(f'{j} : ' + (f'pas de séance ({f})' if f else 'jour de séance'))
    sys.exit(3 if f else 0)
