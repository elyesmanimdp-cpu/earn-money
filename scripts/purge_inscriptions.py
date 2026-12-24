"""Earn Money (EM) - effacer chaque nuit les adresses e-mail jamais validees depuis plus de 24 h (Supabase Auth).

Usage : python scripts/purge_inscriptions.py [--essai]     (secret SUPABASE_SECRET_KEY)
--essai : compte seulement, n'efface rien.
Ne touche jamais a un compte valide, ni a un compte qui a une fiche (table accounts), ni a un compte deja connecte.
N'ecrit aucune adresse dans le journal : seulement des nombres. Resultat dans data/purge.json (affiche dans l'espace admin).
"""
import datetime as dt, json, os, sys, urllib.error, urllib.request

SB_URL = 'https://ddlpozknvfrmnzvoloqv.supabase.co'
UA = 'EarnMoney-purge/1.0'
DELAI_H = 24
FICHIER = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'data', 'purge.json')


def call(method, path):
    key = os.environ.get('SUPABASE_SECRET_KEY', '').strip()
    if not key:
        raise SystemExit('Secret SUPABASE_SECRET_KEY manquant.')
    req = urllib.request.Request(SB_URL + path, method=method,
                                 headers={'apikey': key, 'Authorization': 'Bearer ' + key, 'User-Agent': UA})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.loads(r.read().decode() or 'null')
    except urllib.error.HTTPError as e:
        raise SystemExit(f'Supabase a refusé ({method} {path.split("?")[0]}, HTTP {e.code}) : ' + e.read().decode(errors='replace')[:200])


def parse(s):
    return dt.datetime.fromisoformat(s.replace('Z', '+00:00'))


def main():
    essai = '--essai' in sys.argv
    users, page = [], 1
    while True:
        r = call('GET', f'/auth/v1/admin/users?page={page}&per_page=200')
        lot = r.get('users', []) if isinstance(r, dict) else []
        users += lot
        if len(lot) < 200:
            break
        page += 1
    fiches = {a.get('user_id') for a in (call('GET', '/rest/v1/accounts?select=user_id') or [])}
    limite = dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=DELAI_H)
    cibles = [u for u in users
              if not u.get('email_confirmed_at') and not u.get('confirmed_at') and not u.get('last_sign_in_at')
              and u.get('id') not in fiches and u.get('created_at') and parse(u['created_at']) < limite]
    print(f'{len(users)} compte(s) de connexion, {len(cibles)} adresse(s) jamais validée(s) depuis plus de {DELAI_H} h.')
    if essai:
        print('Essai : rien n’est effacé.')
        return
    n = 0
    for u in cibles:
        call('DELETE', '/auth/v1/admin/users/' + u['id'])
        n += 1
    try:
        d = json.load(open(FICHIER, encoding='utf-8'))
    except Exception:
        d = {}
    hist = (d.get('hist') or []) + [{'date': dt.datetime.now(dt.timezone.utc).astimezone(dt.timezone(dt.timedelta(hours=1))).strftime('%Y-%m-%d'), 'n': n}]
    d = {'maj': dt.datetime.now(dt.timezone.utc).isoformat(timespec='minutes'), 'dernier': n,
         'total': int(d.get('total', 0)) + n, 'hist': hist[-30:]}
    json.dump(d, open(FICHIER, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    print(f'{n} effacée(s).')


if __name__ == '__main__':
    main()
