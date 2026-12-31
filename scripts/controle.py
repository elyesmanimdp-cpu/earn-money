"""Earn Money (EM) - contrôle quotidien de la mise à jour (17 h, heure de Tunis, jours ouvrables).

Vérifie que la séance du jour est arrivée (envoi du serveur à 16 h) et envoie un e-mail à l'administrateur
seulement : « réussie » avec un résumé, ou « ÉCHEC » avec les causes probables et quoi faire.
Usage : python scripts/controle.py [--date AAAA-MM-JJ]
"""
import datetime as dt, json, os, sys, urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from lettre import accounts, send, fr, pct, SENDER_NAME, SITE, INDICES, UA  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEPOT = os.environ.get('GITHUB_REPOSITORY', 'elyesmanimdp-cpu/earn-money')
JOURS = ['lundi', 'mardi', 'mercredi', 'jeudi', 'vendredi', 'samedi', 'dimanche']



def titres_ligne(p):
    """Ligne du mail : nombre de titres des sociétés (data/titres.json) : lettre utilisée, dernière vérification, alerte si une lettre est illisible."""
    try:
        t = json.load(open(os.path.join(ROOT, 'data', 'titres.json'), encoding='utf-8'))
    except (OSError, ValueError):
        return ''
    def jma(d):
        return '/'.join(reversed(str(d).split('-'))) if d else '?'
    ld = t.get('lettre_date') or [0, 0]
    txt = f"{p}Nombre de titres des sociétés : {len(t.get('titres', {}))} valeurs, lettre de la Bourse {ld[1]:02d}/{ld[0]}, relevée le {jma(t.get('maj'))}, dernière vérification le {jma(t.get('verif') or t.get('maj'))}."
    il = t.get('dernier_illisible')
    if il and tuple(il) > tuple(ld):
        txt += f" <b style=\"color:#a86a00\">La lettre {il[1]:02d}/{il[0]} est parue mais le script n’a pas pu la lire : chiffres non mis à jour.</b>"
    return txt + '</p>'

def dfr(d):
    return f"{JOURS[d.weekday()]} {d.strftime('%d/%m/%Y')}"


def dernier_run(jour):
    """Exécution « Mise a jour et publication » déclenchée par l'envoi du serveur pour ce jour (ou None)."""
    tok = os.environ.get('GITHUB_TOKEN', '')
    url = f'https://api.github.com/repos/{DEPOT}/actions/workflows/mise-a-jour.yml/runs?per_page=30'
    h = {'Accept': 'application/vnd.github+json', 'User-Agent': UA}
    if tok:
        h['Authorization'] = 'Bearer ' + tok
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=h), timeout=30) as r:
            runs = json.loads(r.read().decode()).get('workflow_runs', [])
    except Exception as e:
        print('Lecture des exécutions GitHub impossible :', e)
        return None
    cle = 'Cours du ' + jour.strftime('%d/%m/%Y')
    for run in runs:
        if (run.get('head_commit') or {}).get('message', '').startswith(cle):
            return run
    return None


def site_a_jour(jour):
    """Le site publié affiche-t-il la séance du jour ? (None si impossible à vérifier)"""
    base = 'https://earnmoney.tn/'
    try:
        h = {'User-Agent': UA, 'Cache-Control': 'no-cache'}
        page = urllib.request.urlopen(urllib.request.Request(base + '?t=' + str(dt.datetime.now().timestamp()), headers=h), timeout=30).read().decode('utf-8', 'replace')
        import re
        m = re.search(r'src="(data\.js[^"]*)"', page)
        txt = urllib.request.urlopen(urllib.request.Request(base + (m.group(1) if m else 'data.js'), headers=h), timeout=60).read().decode('utf-8', 'replace') if m else page
        return '"' + jour.isoformat() + '"]' in txt[:200000] or '"' + jour.isoformat() + '"],' in txt[:200000]
    except Exception as e:
        print('Vérification du site impossible :', e)
        return None


def republier():
    """Relance « Mise a jour et publication » (sans nouvelle séance : aucune lettre n'est renvoyée)."""
    tok = os.environ.get('GITHUB_TOKEN', '')
    req = urllib.request.Request(f'https://api.github.com/repos/{DEPOT}/actions/workflows/mise-a-jour.yml/dispatches', method='POST',
                                 data=json.dumps({'ref': 'main'}).encode(),
                                 headers={'Authorization': 'Bearer ' + tok, 'Accept': 'application/vnd.github+json', 'User-Agent': UA, 'Content-Type': 'application/json'})
    try:
        urllib.request.urlopen(req, timeout=30)
        return True
    except Exception as e:
        print('Relance impossible :', e)
        return False


def main():
    jour = (dt.datetime.utcnow() + dt.timedelta(hours=1)).date()
    if '--date' in sys.argv:
        jour = dt.date.fromisoformat(sys.argv[sys.argv.index('--date') + 1])
    from ferie import est_ferie
    if est_ferie(jour):
        print(f'{jour} : jour férié ({est_ferie(jour)}), pas de séance : pas de contrôle ni d\'e-mail.'); return
    raw = json.load(open(os.path.join(ROOT, 'data', 'raw.json'), encoding='utf-8'))
    D, st = raw['dates'], raw['stocks']
    ok = D[-1] == jour.isoformat()
    run = dernier_run(jour)
    accs = accounts()
    donnees = [r.get('data') or {} for r in accs]
    relances = sum(1 for a in donnees if (a.get('relanceAt') or '').startswith(jour.isoformat()))
    desabo = sum(1 for a in donnees if a.get('relanceStop'))
    p = '<p style="margin:0 0 10px">'
    if ok:
        i = len(D) - 1
        ech = sum(1 for n, s in st.items() if n not in INDICES and s['v'][i] > 0)
        t = st.get('TUNINDEX')
        tun = f"TUNINDEX {fr(t['c'][i], 2)} ({pct(t['c'][i] / t['c'][i - 1] - 1)})" if t else ''
        fund = raw.get('fund') or {}
        div = raw.get('div') or {}
        dl = ''.join(f"<li>{n} : {fr(v['m']) + ' DT' if v.get('m') is not None else 'montant non précisé'}"
                     f"{' · détachement prévu le ' + dt.date.fromisoformat(v['d']).strftime('%d/%m/%Y') if v.get('d') else ''}</li>"
                     for n, v in sorted(div.items()))
        sujet = f"✅ Mise à jour réussie · séance du {jour.strftime('%d/%m/%Y')}"
        corps = (f"{p}La séance du <b>{dfr(jour)}</b> a bien été ajoutée à Earn Money.</p>"
                 f"<ul style='margin:0 0 10px;padding-left:20px'><li>{ech} valeurs échangées</li><li>{tun}</li>"
                 f"<li>Fondamentaux (BPA, dividende, PER) : {len(fund)} valeurs renseignées</li>"
                 f"<li>Dividendes annoncés : {len(div) or 'aucun pour l’instant'}</li></ul>"
                 + (f"<ul style='margin:0 0 10px;padding-left:20px'>{dl}</ul>" if dl else '')
                 + f"{p}Publication du site et lettre de clôture : "
                 + ('effectuées.' if run and run.get('conclusion') == 'success' else
                    f"à vérifier (exécution GitHub : {run.get('conclusion') or run.get('status')})." if run else 'à vérifier dans GitHub Actions.')
                 + '</p>'
                 + f"{p}Relance des clients inactifs (14 jours) : <b>{relances}</b> mail(s) envoyé(s) aujourd’hui"
                 + (f" · {desabo} client(s) désabonné(s) des relances au total" if desabo else '') + '.</p>'
                 + titres_ligne(p))
        pub = site_a_jour(jour)
        if pub is False:
            ok_r = republier()
            sujet = f"⚠️ Mise à jour faite, site à republier · séance du {jour.strftime('%d/%m/%Y')}"
            corps += (f"{p}<b>Attention :</b> le site en ligne affiche encore l'ancienne séance (publication GitHub Pages en échec). "
                      + ('La republication a été relancée automatiquement ; elle prend quelques minutes, sans renvoyer la lettre.' if ok_r
                         else 'La relance automatique a échoué : relance « Mise a jour et publication » dans GitHub Actions.') + '</p>')
        elif pub:
            corps += f"{p}Site en ligne vérifié : il affiche bien la séance du jour.</p>"
    else:
        sujet = f"❌ ÉCHEC de la mise à jour · séance du {jour.strftime('%d/%m/%Y')}"
        if run:
            cause = (f"{p}Le serveur a bien envoyé les cours, mais la mise à jour sur GitHub "
                     f"{'a échoué' if run.get('conclusion') == 'failure' else 'n’a pas ajouté de séance'} "
                     f"(résultat : {run.get('conclusion') or run.get('status')}). Si les cours étaient identiques à la veille, "
                     "c'est peut-être un jour sans séance (jour férié). Sinon, ouvre le journal de l'exécution :<br>"
                     f"<a href='{run.get('html_url')}'>{run.get('html_url')}</a></p>")
        else:
            cause = (f"{p}Aucun envoi du serveur n'est arrivé aujourd'hui. Causes possibles :</p>"
                     "<ul style='margin:0 0 10px;padding-left:20px'><li>le serveur est éteint, en veille ou sans Internet ;</li>"
                     "<li>la tâche Windows « EarnMoney cours » ne s'est pas lancée ;</li>"
                     "<li>ilboursa était inaccessible ou a changé sa page ;</li>"
                     "<li>la bourse était fermée (jour férié) : dans ce cas, ce n'est pas une erreur.</li></ul>"
                     f"{p}<b>Que faire :</b> sur le serveur, ouvre <b>C:\\EarnMoney\\journal.txt</b> (la dernière ligne donne la cause), "
                     "puis relance l'envoi à la main avec la commande :<br><code>C:\\Python38\\python C:\\EarnMoney\\serveur.py --force</code></p>")
        corps = f"{p}La séance du <b>{dfr(jour)}</b> n'a pas été ajoutée à Earn Money (dernière séance enregistrée : {D[-1]}).</p>" + cause
    html_ = (f"<div style='font-family:Arial,sans-serif;font-size:15px;color:#222;max-width:560px'>"
             f"<h2 style='font-size:18px;margin:0 0 12px'>Contrôle de 17 h · Earn Money</h2>{corps}"
             f"<p style='margin:14px 0 0;color:#777;font-size:13px'>Message réservé à l'administrateur. <a href='{SITE}'>Ouvrir Earn Money</a></p></div>")
    admin = (os.environ.get('ADMIN_EMAIL') or next((r['email'] for r in accs if (r.get('data') or {}).get('role') == 'admin'), '')).strip()
    if not admin:
        raise SystemExit('Aucun compte administrateur trouvé.')
    sender = {'Email': (os.environ.get('MAIL_FROM') or admin).strip(), 'Name': SENDER_NAME}
    print(sujet)
    send([{'From': sender, 'To': [{'Email': admin}], 'Subject': sujet, 'HTMLPart': html_}])


if __name__ == '__main__':
    main()
