"""Earn Money (EM) - veille : previent sur le telephone (application ntfy) quand quelque chose cloche.

 1. Silence des releves Tunisie Valeurs pendant la seance (serveur eteint, Firefox ferme, script bloque) : aucun releve depuis plus de 6 minutes.
 2. Nouvel inscrit.
Secrets : SUPABASE_SECRET_KEY, NTFY_TOPIC. L'etat (alerte deja envoyee ou non) est garde dans la table settings pour ne pas repeter le message.
"""
import json, os, sys, urllib.error, urllib.request
from datetime import datetime, timedelta, timezone

SB_URL = 'https://ddlpozknvfrmnzvoloqv.supabase.co'
UA = 'EarnMoney-veille/1.0'
SEUIL_SILENCE = timedelta(minutes=6)


def tunis(now=None):
    return (now or datetime.now(timezone.utc)).astimezone(timezone(timedelta(hours=1)))


def en_seance(t):
    """Lundi a vendredi, 8 h 55 a 15 h 05 (heure de Tunis)."""
    m = t.hour * 60 + t.minute
    return t.weekday() < 5 and 8 * 60 + 55 <= m <= 15 * 60 + 5


def silence(t, dernier, etat_tval, deja):
    """Renvoie 'alerte', 'repris' ou None. dernier : heure (aware) du dernier releve ; deja : alerte deja envoyee."""
    if not en_seance(t):
        return None
    if etat_tval == 'deconnecte':
        return None                      # la perte de session est deja signalee par la fonction « carnet »
    if dernier is None or dernier.astimezone(timezone(timedelta(hours=1))).date() != t.date():
        return 'alerte' if (t.hour * 60 + t.minute >= 9 * 60 + 20 and not deja) else None   # pas de releve aujourd'hui apres 9 h 20
    ancien = t - dernier.astimezone(t.tzinfo) > SEUIL_SILENCE
    if ancien and not deja:
        return 'alerte'
    if not ancien and deja:
        return 'repris'
    return None


def sb(method, path, body=None, extra=None):
    key = os.environ.get('SUPABASE_SECRET_KEY', '').strip()
    if not key:
        raise SystemExit('Secret SUPABASE_SECRET_KEY manquant.')
    h = {'apikey': key, 'Authorization': 'Bearer ' + key, 'Content-Type': 'application/json', 'User-Agent': UA}
    h.update(extra or {})
    req = urllib.request.Request(SB_URL + path, method=method, data=json.dumps(body).encode() if body is not None else None, headers=h)
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.loads(r.read().decode() or 'null')
    except urllib.error.HTTPError as e:
        raise SystemExit(f'Supabase a refusé ({method} {path[:40]}, HTTP {e.code}) : ' + e.read().decode(errors='replace')[:300])


def reglage(cle):
    r = sb('GET', f'/rest/v1/settings?key=eq.{cle}&select=value')
    return (r[0]['value'] if r else None)


def ecrire(cle, valeur):
    sb('POST', '/rest/v1/settings?on_conflict=key', {'key': cle, 'value': valeur, 'updated_at': datetime.now(timezone.utc).isoformat()},
       {'Prefer': 'resolution=merge-duplicates,return=minimal'})


def prevenir(titre, texte, urgent=False):
    sujet = os.environ.get('NTFY_TOPIC', '').strip()
    if not sujet:
        print('NTFY_TOPIC absent : pas de notification (' + titre + ')')
        return
    req = urllib.request.Request('https://ntfy.sh/' + sujet, data=texte.encode('utf-8'), method='POST',
                                 headers={'Title': titre, 'Priority': 'high' if urgent else 'default', 'Tags': 'warning' if urgent else 'white_check_mark', 'User-Agent': UA})
    try:
        urllib.request.urlopen(req, timeout=30).read()
        print('Notification envoyée :', titre)
    except Exception as e:
        print('Notification refusée :', e)


def lire_date(s):
    return datetime.fromisoformat(s.replace('Z', '+00:00')) if s else None


def veille_silence(t):
    if not en_seance(t):
        print('Hors séance : pas de contrôle des relevés.')
        return
    r = sb('GET', '/rest/v1/carnet_seance?select=at&order=at.desc&limit=1')
    dernier = lire_date(r[0]['at']) if r else None
    etat = (reglage('tval_etat') or {}).get('etat')
    deja = bool((reglage('veille_silence') or {}).get('alerte'))
    d = silence(t, dernier, etat, deja)
    h = dernier.astimezone(t.tzinfo).strftime('%H:%M') if dernier else 'jamais'
    print(f'Silence : dernier relevé {h}, état {etat}, alerte déjà envoyée {deja} -> {d}')
    if d == 'alerte':
        prevenir('Earn Money : releves interrompus', f'Aucun relevé Tunisie Valeurs depuis {h}. Le serveur est peut-être éteint ou Firefox fermé.', True)
        ecrire('veille_silence', {'alerte': True, 'at': datetime.now(timezone.utc).isoformat()})
    elif d == 'repris':
        prevenir('Earn Money : releves repris', 'Les relevés Tunisie Valeurs arrivent de nouveau.')
        ecrire('veille_silence', {'alerte': False, 'at': datetime.now(timezone.utc).isoformat()})


def veille_inscrits():
    vu = (reglage('veille_inscrits') or {}).get('dernier')
    users, page = [], 1
    while True:
        r = sb('GET', f'/auth/v1/admin/users?page={page}&per_page=200')
        lot = r.get('users', []) if isinstance(r, dict) else []
        users += lot
        if len(lot) < 200:
            break
        page += 1
    dates = sorted(u['created_at'] for u in users if u.get('created_at'))
    if not vu:
        ecrire('veille_inscrits', {'dernier': dates[-1] if dates else datetime.now(timezone.utc).isoformat()})
        print('Inscrits : point de départ enregistré, aucune alerte.')
        return
    nouveaux = [d for d in dates if d > vu]
    print(f'Inscrits : {len(nouveaux)} nouveau(x) depuis {vu}')
    if nouveaux:
        n = len(nouveaux)
        prevenir('Earn Money : nouvel inscrit' + ('s' if n > 1 else ''), f'{n} nouveau{"x" if n > 1 else ""} compte{"s" if n > 1 else ""} sur earnmoney.tn.')
        ecrire('veille_inscrits', {'dernier': nouveaux[-1]})


if __name__ == '__main__':
    t = tunis()
    veille_silence(t)
    veille_inscrits()
