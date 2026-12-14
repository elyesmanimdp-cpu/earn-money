"""Earn Money (EM) - corriger l'adresse e-mail de connexion d'un client (Supabase Auth).

Usage : python scripts/compte.py ANCIENNE_ADRESSE NOUVELLE_ADRESSE   (secret SUPABASE_SECRET_KEY)
La fiche du client (table accounts) est renommee ensuite par l'administrateur dans l'application,
seul autorise a le faire par la regle de protection des comptes.
"""
import json, os, sys, urllib.error, urllib.request

SB_URL = 'https://ddlpozknvfrmnzvoloqv.supabase.co'
UA = 'EarnMoney-compte/1.0'


def call(method, path, body=None):
    key = os.environ.get('SUPABASE_SECRET_KEY', '').strip()
    if not key:
        raise SystemExit('Secret SUPABASE_SECRET_KEY manquant.')
    req = urllib.request.Request(SB_URL + path, method=method, data=json.dumps(body).encode() if body is not None else None,
                                 headers={'apikey': key, 'Authorization': 'Bearer ' + key, 'Content-Type': 'application/json', 'User-Agent': UA})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.loads(r.read().decode() or 'null')
    except urllib.error.HTTPError as e:
        raise SystemExit(f'Supabase a refusé ({method}, HTTP {e.code}) : ' + e.read().decode(errors='replace')[:300])


def main():
    old, new = sys.argv[1].strip().lower(), sys.argv[2].strip().lower()
    if '@' not in new or old == new:
        raise SystemExit('Adresses invalides.')
    users, page = [], 1
    while True:
        r = call('GET', f'/auth/v1/admin/users?page={page}&per_page=200')
        lot = r.get('users', []) if isinstance(r, dict) else []
        users += lot
        if len(lot) < 200:
            break
        page += 1
    by = {(u.get('email') or '').lower(): u for u in users}
    if new in by:
        print('La nouvelle adresse est déjà celle du compte de connexion : rien à changer.')
        return
    u = by.get(old)
    if not u:
        raise SystemExit("Aucun compte de connexion avec l'ancienne adresse.")
    call('PUT', f"/auth/v1/admin/users/{u['id']}", {'email': new, 'email_confirm': True})
    print('Adresse de connexion corrigée.')


if __name__ == '__main__':
    main()
