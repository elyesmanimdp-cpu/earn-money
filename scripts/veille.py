"""Earn Money (EM) - veille : previent sur le telephone (application ntfy) quand quelque chose cloche.

 2. Référence différente : le « cours de la veille » de Tunisie Valeurs ne correspond pas à notre dernière clôture (séance manquée,
    augmentation de capital, attribution gratuite, dividende...). Une alerte par valeur et par jour ; les références de Tunisie Valeurs
    sont rangées dans settings (clé refs_tval) pour que l'application calcule la variation de la séance comme Tunisie Valeurs.
 1. Silence des releves Tunisie Valeurs pendant la seance (serveur eteint, Firefox ferme, script bloque) : aucun releve depuis plus de 6 minutes.
 (L'alerte « nouvel inscrit » n'est plus ici : elle part tout de suite depuis la base Supabase, par un déclencheur sur la création de compte.)
Secrets : SUPABASE_SECRET_KEY, NTFY_TOPIC. L'etat (alerte deja envoyee ou non) est garde dans la table settings pour ne pas repeter le message.
"""
import sys as _s, os as _o
_s.path.insert(0, _o.path.dirname(_o.path.abspath(__file__)))
import json, os, sys, urllib.error, urllib.request
from datetime import datetime, timedelta, timezone

SB_URL = 'https://ddlpozknvfrmnzvoloqv.supabase.co'
UA = 'EarnMoney-veille/1.0'
SEUIL_SILENCE = timedelta(minutes=6)


def tunis(now=None):
    return (now or datetime.now(timezone.utc)).astimezone(timezone(timedelta(hours=1)))


def en_seance(t):
    """Lundi a vendredi, 8 h 55 a 15 h 05 (heure de Tunis)."""
    from ferie import est_ferie   # jour férié : pas de séance, donc pas d'alerte
    m = t.hour * 60 + t.minute
    return t.weekday() < 5 and not est_ferie(t.date()) and 8 * 60 + 55 <= m <= 15 * 60 + 5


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
                                 headers={'Title': '=?UTF-8?B?' + __import__('base64').b64encode(titre.encode('utf-8')).decode() + '?=', 'Priority': 'high' if urgent else 'default', 'Tags': 'warning' if urgent else 'white_check_mark', 'User-Agent': UA})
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


def fr(x):
    return f'{x:,.3f}'.replace(',', ' ').replace('.', ',')


def num(x):
    try:
        v = float(str(x if x is not None else '').replace(' ', '').replace('\u00a0', '').replace(',', '.'))
        return v if v == v else 0.0
    except ValueError:
        return 0.0


def ecarts(tv_rows, raw):
    """Valeurs dont le cours de la veille (Tunisie Valeurs, colonne 12) diffère de notre dernière clôture : {nom: (veille, clôture)}."""
    out = {}
    for t in tv_rows or []:
        if not isinstance(t, list) or len(t) < 13 or t[1] == 'Indice':
            continue
        nom, veille = t[0], num(t[12])
        s = raw['stocks'].get(nom)
        if not s or veille <= 0:
            continue
        c = next((x for x in reversed(s['c']) if x), None)
        if c and abs(veille - c) >= 0.005 and abs(veille - c) / c > 0.004:
            out[nom] = (round(veille, 3), round(c, 3))
    return out


def corriger(raw, refs):
    """Met la dernière clôture de chaque valeur à la référence officielle (Tunisie Valeurs), puis enregistre data/raw.json sur GitHub.
    Cause habituelle de l'écart : notre clôture est le dernier échange lu sur ilboursa, alors que la référence officielle de la Bourse
    bouge aussi sans échange (réservation à la hausse ou à la baisse, clôture fixée au fixing, opération sur le capital)."""
    import subprocess
    racine = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    for n, v in refs.items():
        s = raw['stocks'][n]; i = max(k for k, x in enumerate(s['c']) if x)
        s['c'][i] = v
        if not s['v'][i]:
            s['h'][i] = s['l'][i] = v
        else:
            s['h'][i] = max(s['h'][i] or v, v); s['l'][i] = min(s['l'][i] or v, v)
    json.dump(raw, open(os.path.join(racine, 'data', 'raw.json'), 'w', encoding='utf-8'), ensure_ascii=False, separators=(',', ':'))
    cmd = ('git config user.name "EM veille" && git config user.email "actions@users.noreply.github.com" && git add data/raw.json && '
           'git commit -q -m "Reference officielle : ' + ', '.join(refs) + '" && '
           'for i in 1 2 3; do git pull -q --rebase -X theirs && git push -q && exit 0; sleep 5; done; exit 1')
    r = subprocess.run(cmd, shell=True, cwd=racine)
    print('Correction de l\'historique :', 'faite' if r.returncode == 0 else 'échouée')
    return r.returncode == 0


def veille_refs(t):
    if not en_seance(t) or t.hour * 60 + t.minute < 9 * 60 + 5:
        return
    r = sb('GET', '/rest/v1/carnet_seance?select=jour,rows&order=at.desc&limit=1')
    if not r or r[0]['jour'] != t.date().isoformat():
        print('Références : pas de relevé Tunisie Valeurs aujourd\'hui.')
        return
    raw = json.load(open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'data', 'raw.json'), encoding='utf-8'))
    e = ecarts(r[0]['rows'], raw)
    etat = reglage('refs_tval') or {}
    if etat.get('jour') != r[0]['jour']:
        etat = {'jour': r[0]['jour'], 'refs': {}, 'signales': []}
    nouveaux = [n for n in e if n not in etat['signales']]
    etat['refs'] = {n: v[0] for n, v in e.items()}
    print('Références différentes :', e or 'aucune')
    if nouveaux:
        corr = corriger(raw, {n: e[n][0] for n in nouveaux})
        lignes = [f'{n} : veille Tunisie Valeurs {fr(e[n][0])} DT, notre clôture {fr(e[n][1])} DT' + (' (écart de plus de 10 % : vérifier une opération sur le capital)' if abs(e[n][0] / e[n][1] - 1) > 0.10 else '') for n in nouveaux]
        fin = ("\nDernière clôture corrigée automatiquement avec la référence officielle." if corr else
               "\nL'appli prend la référence de Tunisie Valeurs pendant la séance ; la correction automatique de l'historique a échoué.")
        prevenir('Earn Money : référence différente', '\n'.join(lignes) + fin, True)
        etat['signales'] = etat['signales'] + nouveaux
    if nouveaux or etat['refs'] != (reglage('refs_tval') or {}).get('refs'):
        ecrire('refs_tval', etat)


if __name__ == '__main__':
    t = tunis()
    veille_silence(t)
    try:
        veille_refs(t)
    except SystemExit as e:
        print('Références :', e)
