"""Earn Money (EM) - autodiagnostic de chaque soir (vers 19 h 47, heure de Tunis).

Vérifie que tout a bien tourné, puis range le résultat dans la table settings (clé « autodiag ») :
l'espace admin affiche une pastille verte, orange ou rouge avec le détail.
Notification ntfy seulement si c'est rouge, ou pour le rappel des jours fériés prévisionnels (Aïd).

Contrôles :
  1. Séance du jour : la clôture est arrivée (jour de séance seulement).
  2. Robots GitHub : échecs des dernières 24 h ; robots planifiés qui n'ont pas tourné.
  3. Site : earnmoney.tn répond.
  4. Base Supabase : répond, nombre de comptes.
  5. Clés : Supabase, Meta (date d'expiration du jeton), Brevo, Gemini, boîte e-mail (SMTP), ntfy.
  6. Jours fériés prévisionnels (Aïd) dans les 2 jours : rappel pour confirmer la date (data/feries.json).
Usage : python scripts/autodiag.py [--essai]   (--essai : affiche seulement, n'enregistre rien et ne prévient pas)
"""
import datetime as dt, json, os, smtplib, ssl, sys, urllib.parse, urllib.request

ICI = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.dirname(ICI)
sys.path.insert(0, ICI)
from ferie import est_ferie  # noqa: E402

SB_URL = 'https://ddlpozknvfrmnzvoloqv.supabase.co'
DEPOT = os.environ.get('GITHUB_REPOSITORY', 'elyesmanimdp-cpu/earn-money')
UA = 'EarnMoney-autodiag/1.0'
ESSAI = '--essai' in sys.argv
R = []   # contrôles : {'nom', 'etat': vert|orange|rouge, 'detail'}


def ajoute(nom, etat, detail):
    R.append({'nom': nom, 'etat': etat, 'detail': detail}); print(f'[{etat}] {nom} : {detail}')


def get(url, headers=None, timeout=30):
    req = urllib.request.Request(url, headers={'User-Agent': UA, **(headers or {})})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.status, r.read().decode('utf-8', 'replace')


def sb(method, path, body=None, extra=None):
    key = os.environ.get('SUPABASE_SECRET_KEY', '').strip()
    h = {'apikey': key, 'Authorization': 'Bearer ' + key, 'Content-Type': 'application/json', 'User-Agent': UA, **(extra or {})}
    req = urllib.request.Request(SB_URL + path, method=method, data=json.dumps(body).encode() if body is not None else None, headers=h)
    with urllib.request.urlopen(req, timeout=60) as r:
        t = r.read().decode() or 'null'
        return json.loads(t), r.headers


def essai(nom, f):
    try:
        f()
    except urllib.error.HTTPError as e:
        ajoute(nom, 'rouge', f'refusé (erreur {e.code}) : clé expirée, révoquée ou droits retirés ?')
    except Exception as e:
        ajoute(nom, 'rouge', f'ne répond pas ({type(e).__name__} : {str(e)[:120]})')


def main():
    now = dt.datetime.now(dt.timezone.utc); tun = now + dt.timedelta(hours=1); jour = tun.date()
    seance = jour.weekday() < 5 and not est_ferie(jour)

    # 1. Séance du jour
    raw = json.load(open(os.path.join(ROOT, 'data', 'raw.json'), encoding='utf-8'))
    der = raw['dates'][-1]
    if seance:
        if der == jour.isoformat():
            ajoute('Clôture du jour', 'vert', f"séance du {jour:%d/%m/%Y} enregistrée ({len(raw['stocks'])} valeurs)")
        else:
            ajoute('Clôture du jour', 'rouge', f"la séance du {jour:%d/%m/%Y} n'est pas arrivée (dernière : {der})")
    else:
        ajoute('Clôture du jour', 'vert', f"pas de séance aujourd'hui ({est_ferie(jour) or 'week-end'}) ; dernière séance : {der}")

    # 2. Robots GitHub
    tok = os.environ.get('GITHUB_TOKEN', '')
    gh = {'Authorization': 'Bearer ' + tok, 'Accept': 'application/vnd.github+json'} if tok else {}
    try:
        depuis = (now - dt.timedelta(hours=24)).strftime('%Y-%m-%dT%H:%M:%SZ')
        _, t = get(f'https://api.github.com/repos/{DEPOT}/actions/runs?per_page=100&created=%3E{depuis}', gh)
        runs = json.loads(t).get('workflow_runs', [])
        ech = [r for r in runs if r.get('conclusion') == 'failure' and (r.get('event') == 'schedule' or r['name'].startswith('Mise a jour'))]   # les essais lancés à la main ne comptent pas
        if ech:
            noms = sorted({r['name'] for r in ech})
            ajoute('Robots GitHub', 'rouge', f"{len(ech)} échec(s) en 24 h : " + ', '.join(noms))
        else:
            ajoute('Robots GitHub', 'vert', f"{len(runs)} exécution(s) en 24 h, aucun échec")
        if seance:
            st = [r for r in runs if r['name'].startswith('Robot - stories') and r.get('event') == 'schedule']
            heure = tun.hour * 60 + tun.minute
            attendu = 2 if heure >= 18 * 60 + 45 else 1
            if len(st) < attendu:
                ajoute('Stories du jour', 'orange', f"{len(st)} story(s) lancée(s) sur {attendu} attendue(s) (GitHub en retard ou horaire sauté)")
            else:
                ajoute('Stories du jour', 'vert', f"{len(st)} lancée(s)")
    except Exception as e:
        ajoute('Robots GitHub', 'orange', f'liste des exécutions illisible ({type(e).__name__})')

    # 3. Site
    try:
        s, t = get('https://earnmoney.tn/', timeout=40)
        ajoute('Site earnmoney.tn', 'vert' if s == 200 and 'Earn Money' in t else 'rouge', f'répond (code {s}, {len(t) // 1024} Ko)')
    except Exception as e:
        ajoute('Site earnmoney.tn', 'rouge', f'ne répond pas ({type(e).__name__})')

    # 4. Base + clé Supabase
    def base():
        _, h = sb('GET', '/rest/v1/accounts?select=email', extra={'Prefer': 'count=exact', 'Range': '0-0'})
        n = (h.get('Content-Range') or '/?').split('/')[-1]
        ajoute('Base Supabase et sa clé', 'vert', f'répond ; {n} compte(s)')
    essai('Base Supabase et sa clé', base)

    # 5. Clés
    tk = os.environ.get('META_PAGE_TOKEN', '').strip()
    if tk:
        def meta():
            _, t = get('https://graph.facebook.com/v21.0/debug_token?' + urllib.parse.urlencode({'input_token': tk, 'access_token': tk}))
            d = json.loads(t).get('data', {})
            if not d.get('is_valid'):
                ajoute('Jeton Meta (Facebook, Instagram)', 'rouge', 'jeton refusé : les stories et publications ne partiront plus'); return
            exp = d.get('expires_at') or 0
            if not exp:
                ajoute('Jeton Meta (Facebook, Instagram)', 'vert', "valide, sans date d'expiration"); return
            reste = (dt.datetime.fromtimestamp(exp, dt.timezone.utc) - now).days
            ajoute('Jeton Meta (Facebook, Instagram)', 'vert' if reste > 7 else 'orange' if reste > 1 else 'rouge',
                   f"valide, expire le {dt.datetime.fromtimestamp(exp, dt.timezone.utc):%d/%m/%Y} (dans {reste} jour(s))")
        essai('Jeton Meta (Facebook, Instagram)', meta)
    else:
        ajoute('Jeton Meta (Facebook, Instagram)', 'orange', 'secret absent de ce robot')

    k = os.environ.get('BREVO_API_KEY', '').strip()
    if k:
        n0 = len(R)
        essai('Clé Brevo (e-mails, secours)', lambda: (get('https://api.brevo.com/v3/account', {'api-key': k}), ajoute('Clé Brevo (e-mails, secours)', 'vert', 'valide')))
        if R[n0:] and R[-1]['etat'] == 'rouge':   # les lettres partent par la boîte e-mail du domaine : Brevo n'est qu'un secours
            R[-1]['etat'] = 'orange'; R[-1]['detail'] += " Brevo ne sert qu'en secours : les lettres partent par la boîte e-mail du domaine."
    k = os.environ.get('GEMINI_API_KEY', '').strip()
    if k:
        essai('Clé Gemini (assistant IA)', lambda: (get('https://generativelanguage.googleapis.com/v1beta/models?pageSize=1&key=' + urllib.parse.quote(k)), ajoute('Clé Gemini (assistant IA)', 'vert', 'valide')))
    u, p = os.environ.get('SMTP_USER', '').strip(), os.environ.get('SMTP_PASSWORD', '').strip()
    if u and p:
        def smtp():
            with smtplib.SMTP_SSL((os.environ.get('SMTP_HOST') or 'ssl0.ovh.net').strip(), 465, timeout=40, context=ssl.create_default_context()) as srv:
                srv.login(u, p)
            ajoute('Boîte e-mail (lettres, stories)', 'vert', 'connexion réussie')
        try:
            smtp()
        except smtplib.SMTPAuthenticationError:
            ajoute('Boîte e-mail (lettres, stories)', 'rouge', 'mot de passe refusé : les lettres ne partiront plus')
        except Exception as e:
            ajoute('Boîte e-mail (lettres, stories)', 'orange', f'serveur injoignable ({type(e).__name__})')
    essai('ntfy (alertes sur le téléphone)', lambda: (get('https://ntfy.sh/v1/health'), ajoute('ntfy (alertes sur le téléphone)', 'vert', 'service en marche')))

    # 6. Jours fériés prévisionnels (Aïd) : rappel 2 jours avant
    rappel = []
    try:
        jours = json.load(open(os.path.join(ROOT, 'data', 'feries.json'), encoding='utf-8')).get('jours', {})
        for d, nom in sorted(jours.items()):
            ecart = (dt.date.fromisoformat(d) - jour).days
            if 'prévisionnel' in nom and 0 <= ecart <= 2:
                rappel.append(f"{nom.replace(' (prévisionnel)', '')} le {dt.date.fromisoformat(d):%d/%m/%Y}")
        if rappel:
            ajoute('Jours fériés à confirmer', 'orange', 'date prévue seulement : ' + ' ; '.join(rappel) + ". Dis à Claude la date officielle pour corriger la liste.")
        else:
            ajoute('Jours fériés', 'vert', 'aucune date prévisionnelle dans les 2 prochains jours')
    except Exception as e:
        ajoute('Jours fériés', 'orange', f'liste illisible ({type(e).__name__})')

    niveau = 'rouge' if any(c['etat'] == 'rouge' for c in R) else 'orange' if any(c['etat'] == 'orange' for c in R) else 'vert'
    print('Résultat :', niveau)
    if ESSAI:
        return
    try:
        sb('POST', '/rest/v1/settings?on_conflict=key', {'key': 'autodiag', 'value': {'at': now.isoformat(), 'niveau': niveau, 'controles': R},
                                                          'updated_at': now.isoformat()}, {'Prefer': 'resolution=merge-duplicates,return=minimal'})
    except Exception as e:
        print('Enregistrement impossible :', e)
    sujet = os.environ.get('NTFY_TOPIC', '').strip()
    msgs = []
    if niveau == 'rouge':
        msgs.append(('Earn Money : autodiagnostic ROUGE', '\n'.join(f"• {c['nom']} : {c['detail']}" for c in R if c['etat'] == 'rouge'), 'high'))
    if rappel:
        msgs.append(('Earn Money : confirmer la date de l\'Aïd', 'Date prévue seulement : ' + ' ; '.join(rappel) + '. Dis à Claude la date officielle pour mettre à jour les jours fériés.', 'high'))
    for titre, texte, prio in msgs:
        if not sujet:
            print('NTFY_TOPIC absent :', titre); continue
        import base64
        req = urllib.request.Request('https://ntfy.sh/' + sujet, data=texte.encode('utf-8'), method='POST',
                                     headers={'Title': '=?UTF-8?B?' + base64.b64encode(titre.encode()).decode() + '?=', 'Priority': prio, 'Tags': 'warning', 'User-Agent': UA})
        try:
            urllib.request.urlopen(req, timeout=30).read(); print('Notification envoyée :', titre)
        except Exception as e:
            print('Notification refusée :', e)


if __name__ == '__main__':
    main()
