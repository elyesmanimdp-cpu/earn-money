"""Earn Money (EM) - relevé mensuel du portefeuille fictif, envoyé par e-mail (message séparé de la lettre).

Même calcul que le bouton « Voir le relevé » de la page Portefeuille :
solde au début du mois, opérations au débit / crédit (achats, ventes, commission, TVA, timbre, dividendes),
totaux, solde de fin de mois, puis récapitulatif (capital, frais, gain ou perte réalisé, capital investi,
plus-value latente, valeur totale, performance).

Envoi automatique : par lettre.py, avec la lettre de la première séance d'un nouveau mois (relevé du mois écoulé).
Essai : python scripts/releve.py --test [AAAA-MM]   (envoie le relevé de l'administrateur à l'administrateur)
"""
import datetime as dt, html, json, os, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from lettre import accounts, send, fr, pct, SENDER_NAME, SITE, ROOT  # noqa: E402

MOIS = ['janvier', 'février', 'mars', 'avril', 'mai', 'juin', 'juillet', 'août', 'septembre', 'octobre', 'novembre', 'décembre']
CAPITAL = 40000
NB = ' '


def mois_nom(ym):
    return f"{MOIS[int(ym[5:7]) - 1]} {ym[:4]}"


def mois_precedent(ym):
    y, m = int(ym[:4]), int(ym[5:7]) - 1
    return f'{y - 1}-12' if m == 0 else f'{y}-{m:02d}'


def dfr(d):
    return f'{d[8:10]}/{d[5:7]}/{d[:4]}'


def releve(a, raw, ym):
    """Données du relevé du mois ym (AAAA-MM) pour le compte a (dict « data » de Supabase)."""
    D, st = raw['dates'], raw['stocks']
    d0, d1 = ym + '-01', ym + '-31'
    tx = [dict(x, k=i) for i, x in enumerate(a.get('tx') or [])]
    divs = [dict(v, s='D', p=v.get('m'), k=10 ** 6 + i) for i, v in enumerate(a.get('divs') or [])]
    allx = tx + divs
    cash = float(a.get('cash') or 0)

    def flux(x):
        if x['s'] == 'D':
            return x.get('net') or 0
        g = x['q'] * x['p']
        return -(g + (x.get('f') or 0)) if x['s'] == 'A' else g - (x.get('f') or 0)

    def apres(day):
        return cash - sum(flux(x) for x in allx if x['d'] > day)

    ouv, clo = apres(ym + '-00'), apres(d1)
    ops = sorted((x for x in allx if d0 <= x['d'] <= d1), key=lambda x: (x['d'], x['k']))
    lignes, solde = [], ouv
    T = {'deb': 0.0, 'cre': 0.0, 'ach': 0.0, 'ven': 0.0, 'frais': 0.0, 'div': 0.0}

    def ligne(d, lib, deb=0.0, cre=0.0, sub=False):
        nonlocal solde
        T['deb'] += deb
        T['cre'] += cre
        solde += cre - deb
        lignes.append((d, lib, deb, cre, solde, sub))

    for x in ops:
        if x['s'] == 'D':
            T['div'] += x.get('net') or 0
            ligne(x['d'], f"Dividende {x['n']} : {fr(x['q'], 0)} × {fr(x['m'])}{NB}DT", 0, x.get('b') or 0)
            ligne(None, '↳ Retenue à la source 10 %', x.get('r') or 0, 0, True)
            continue
        g = x['q'] * x['p']
        if x['s'] == 'A':
            T['ach'] += g
            ligne(x['d'], f"Achat {fr(x['q'], 0)} {x['n']} à {fr(x['p'])}{NB}DT", g, 0)
        else:
            T['ven'] += g
            ligne(x['d'], f"Vente {fr(x['q'], 0)} {x['n']} à {fr(x['p'])}{NB}DT", 0, g)
        f = x.get('f') or 0
        if f > 0:
            if x.get('fc') is None and x.get('fv') is None and x.get('fs') is None:
                parts = [('Frais', f)]
            else:
                parts = [(l, v) for l, v in (('Commission', x.get('fc')), ('Commission Bourse (C.T.B.)', x.get('fb')), ('TVA' if x.get('fb') else 'TVA sur commission', x.get('fv')), ('Droit de timbre', x.get('fs'))) if v and v > 0]
            for l, v in parts:
                T['frais'] += v
                ligne(None, '↳ ' + l, v, 0, True)

    # gain réalisé du mois et positions de fin de mois (prix de revient moyen, frais inclus)
    def calc(lst):
        q = cost = real = 0.0
        for x in lst:
            if x['s'] == 'A':
                cost += x['q'] * x['p'] + (x.get('f') or 0)
                q += x['q']
            else:
                pru = cost / q if q else 0
                real += x['q'] * x['p'] - (x.get('f') or 0) - pru * x['q']
                cost -= pru * x['q']
                q -= x['q']
        return q, cost, real

    i_fin = max((i for i, d in enumerate(D) if d <= d1), default=-1)
    real, investi, valeur = 0.0, 0.0, 0.0
    for n in {x['n'] for x in tx}:
        t = [x for x in tx if x['n'] == n]
        q, cost, r1 = calc([x for x in t if x['d'] <= d1])
        r0 = calc([x for x in t if x['d'] < d0])[2]
        real += r1 - r0
        if q > 0 and i_fin >= 0:
            investi += cost
            c = None
            s = st.get(n)
            if s:
                for j in range(i_fin, -1, -1):
                    if s['c'][j] is not None:
                        c = s['c'][j]
                        break
            valeur += q * (c or 0)
    K = float(a.get('capital') or CAPITAL)
    tot = valeur + clo
    return {'ym': ym, 'ouv': ouv, 'clo': clo, 'lignes': lignes, 'T': T, 'real': real, 'investi': investi, 'valeur': valeur,
            'K': K, 'tot': tot, 'fin': D[i_fin] if i_fin >= 0 else d1, 'nb': len(ops)}


def releve_html(nom, r):
    C = lambda v: '#0a7a3e' if v > 0 else '#c0392b' if v < 0 else '#555'
    td = 'padding:5px 4px;border-bottom:1px solid #eee;font-size:12px'
    num = td + ';text-align:right;white-space:nowrap'
    rows = ''.join(
        f"<tr><td style='{td};white-space:nowrap'>{(d[8:10] + '/' + d[5:7]) if d else ''}</td>"
        f"<td style='{td}{';padding-left:16px;color:#777' if sub else ''}'>{html.escape(lib)}</td>"
        f"<td style='{num};color:#c0392b'>{fr(deb) if deb else ''}</td><td style='{num};color:#0a7a3e'>{fr(cre) if cre else ''}</td>"
        f"<td style='{num}'>{fr(sol)}</td></tr>"
        for d, lib, deb, cre, sol, sub in r['lignes']) or f"<tr><td style='{td}'></td><td style='{td};color:#777' colspan='4'>Aucune opération ce mois-ci.</td></tr>"
    T = r['T']
    rec = lambda l, v, col='#222', b=False: (f"<tr><td style='padding:6px 4px;border-bottom:1px solid #eee;font-size:14px'>{'<b>' + l + '</b>' if b else l}</td>"
                                             f"<td style='padding:6px 4px;border-bottom:1px solid #eee;font-size:14px;text-align:right;white-space:nowrap;color:{col}'>{'<b>' + v + '</b>' if b else v}</td></tr>")
    sg = lambda v: ('+' if v >= 0 else '') + fr(v) + NB + 'DT'
    pv = r['valeur'] - r['investi']
    return f"""<div style="font-family:Arial,Helvetica,sans-serif;max-width:640px;margin:0 auto;color:#222">
<div style="background:#0f5b4a;color:#fff;padding:18px 20px;border-radius:10px 10px 0 0">
<div style="font-size:20px;font-weight:bold">EM · Earn Money</div>
<div style="opacity:.85;margin-top:2px">Relevé mensuel · {mois_nom(r['ym'])}</div></div>
<div style="border:1px solid #e5e5e5;border-top:0;padding:18px 16px;border-radius:0 0 10px 10px">
<p style="margin-top:0">Bonjour {html.escape(nom)},</p>
<p>Voici le relevé de votre portefeuille fictif pour le mois de <b>{mois_nom(r['ym'])}</b> (du {dfr(r['ym'] + '-01')} au {dfr(r['fin'])}). Montants en dinars.</p>
<table style="width:100%;border-collapse:collapse;table-layout:fixed">
<colgroup><col style="width:11%"><col style="width:35%"><col style="width:18%"><col style="width:18%"><col style="width:18%"></colgroup>
<tr><td style="{td};font-weight:bold;color:#777">Date</td><td style="{td};font-weight:bold;color:#777">Libellé</td><td style="{num};font-weight:bold;color:#777">Débit</td><td style="{num};font-weight:bold;color:#777">Crédit</td><td style="{num};font-weight:bold;color:#777">Solde</td></tr>
<tr><td style="{td}"></td><td style="{td};font-weight:bold">Solde au début du mois</td><td style="{td}"></td><td style="{td}"></td><td style="{num};font-weight:bold">{fr(r['ouv'])}</td></tr>
{rows}
<tr><td style="{td}"></td><td style="{td};font-weight:bold">Totaux du mois</td><td style="{num};font-weight:bold;color:#c0392b">{fr(T['deb'])}</td><td style="{num};font-weight:bold;color:#0a7a3e">{fr(T['cre'])}</td><td style="{td}"></td></tr>
<tr><td style="{td}"></td><td style="{td};font-weight:bold">Solde en fin de mois</td><td style="{td}"></td><td style="{td}"></td><td style="{num};font-weight:bold">{fr(r['clo'])}</td></tr>
</table>
<h3 style="margin:20px 0 6px">Récapitulatif au {dfr(r['fin'])}</h3>
<table style="width:100%;border-collapse:collapse">
{rec('Capital de départ', fr(r['K']) + NB + 'DT')}
{rec('Achats du mois', fr(T['ach']) + NB + 'DT')}
{rec('Ventes du mois', fr(T['ven']) + NB + 'DT')}
{rec('Frais du mois (commission, TVA, timbre)', fr(T['frais']) + NB + 'DT', '#c0392b')}
{rec('Dividendes nets reçus', fr(T['div']) + NB + 'DT', '#0a7a3e') if T['div'] else ''}
{rec('Gain / perte réalisé du mois', sg(r['real']), C(r['real']), True)}
{rec('Capital investi en titres (prix de revient)', fr(r['investi']) + NB + 'DT')}
{rec('Valeur des titres au dernier cours', fr(r['valeur']) + NB + 'DT')}
{rec('Plus / moins-value latente', sg(pv), C(pv))}
{rec('Liquidités', fr(r['clo']) + NB + 'DT')}
{rec('Valeur totale du portefeuille', fr(r['tot']) + NB + 'DT', '#222', True)}
{rec('Performance depuis le départ', f"{pct(r['tot'] / r['K'] - 1)} ({sg(r['tot'] - r['K'])})", C(r['tot'] - r['K']))}
</table>
<p style="text-align:center;margin:22px 0 6px"><a href="{SITE}#portefeuille" style="background:#0f5b4a;color:#fff;text-decoration:none;padding:10px 18px;border-radius:8px;display:inline-block">Voir mes relevés dans Earn Money</a></p>
<p style="font-size:12px;color:#777">Relevé d'un portefeuille fictif (simulateur de formation), sans valeur de conseil en investissement. Gain réalisé calculé au prix de revient moyen, frais inclus.</p>
</div></div>"""


def pdfs(pages):
    """{nom: html} -> {nom: octets PDF} via scripts/pdf.js (Chrome sans interface)."""
    import base64, subprocess, tempfile
    with tempfile.TemporaryDirectory() as d:
        for k, h in pages.items():
            open(os.path.join(d, k + '.html'), 'w', encoding='utf-8').write(
                '<!doctype html><meta charset="utf-8"><style>@page{size:A4}body{margin:0}</style>' + h)
        subprocess.run(['node', os.path.join(ROOT, 'scripts', 'pdf.js'), d], check=True, cwd=ROOT)
        return {k: base64.b64encode(open(os.path.join(d, k + '.pdf'), 'rb').read()).decode() for k in pages}


def corps(nom, r):
    """Texte court de l'e-mail : le relevé complet est en pièce jointe PDF."""
    sg = lambda v: ('+' if v >= 0 else '') + fr(v) + NB + 'DT'
    col = lambda v: '#0a7a3e' if v > 0 else '#c0392b' if v < 0 else '#555'
    return f"""<div style="font-family:Arial,Helvetica,sans-serif;max-width:560px;color:#222;font-size:15px">
<div style="background:#0f5b4a;color:#fff;padding:16px 18px;border-radius:10px 10px 0 0"><b style="font-size:19px">EM · Earn Money</b><br><span style="opacity:.85">Relevé mensuel · {mois_nom(r['ym'])}</span></div>
<div style="border:1px solid #e5e5e5;border-top:0;padding:16px 18px;border-radius:0 0 10px 10px">
<p style="margin-top:0">Bonjour {html.escape(nom)},</p>
<p>Vous trouverez en pièce jointe (PDF) le relevé de votre portefeuille fictif pour le mois de <b>{mois_nom(r['ym'])}</b> : opérations au débit et au crédit, frais, soldes et récapitulatif.</p>
<p style="margin:0">En résumé : {r['nb']} opération(s) · gain / perte réalisé <b style="color:{col(r['real'])}">{sg(r['real'])}</b> · valeur du portefeuille <b>{fr(r['tot'])}{NB}DT</b> au {dfr(r['fin'])}.</p>
<p style="margin:16px 0 0"><a href="{SITE}#portefeuille" style="color:#0f5b4a">Voir tous mes relevés dans Earn Money</a></p>
<p style="font-size:12px;color:#777;margin-bottom:0">Portefeuille fictif (simulateur de formation), sans valeur de conseil en investissement.</p></div></div>"""


def messages(accs, raw, ym, sender, cible=None):
    """Un message par client (cible = liste d'adresses autorisées, ou None pour tous), relevé en PDF joint."""
    lst = []
    for row in accs:
        em, a = (row.get('email') or '').lower(), row.get('data') or {}
        if cible is not None and em not in cible:
            continue
        nom = (a.get('prenom') or a.get('name') or 'cher client').strip()
        lst.append((em, nom, releve(a, raw, ym)))
    if not lst:
        return []
    pdf = pdfs({f'r{i}': releve_html(nom, r) for i, (em, nom, r) in enumerate(lst)})
    fichier = f"Releve-EarnMoney-{ym}.pdf"
    return [{'From': sender, 'To': [{'Email': em, 'Name': nom}],
             'Subject': f"Earn Money · Relevé mensuel de {mois_nom(ym)}",
             'HTMLPart': corps(nom, r),
             'Attachments': [{'ContentType': 'application/pdf', 'Filename': fichier, 'Base64Content': pdf[f'r{i}']}]}
            for i, (em, nom, r) in enumerate(lst)]


def main():
    accs = accounts()
    admin = (os.environ.get('ADMIN_EMAIL') or next((r['email'] for r in accs if (r.get('data') or {}).get('role') == 'admin'), '')).strip().lower()
    sender = {'Email': (os.environ.get('MAIL_FROM') or admin).strip(), 'Name': SENDER_NAME}
    raw = json.load(open(os.path.join(ROOT, 'data', 'raw.json'), encoding='utf-8'))
    args = [x for x in sys.argv[1:] if not x.startswith('--')]
    ym = args[0] if args else mois_precedent(raw['dates'][-1][:7])
    msgs = messages(accs, raw, ym, sender, [admin])
    for m in msgs:
        m['Subject'] += ' (test)'
    print(len(msgs), 'relevé(s) de', mois_nom(ym), 'à envoyer (essai administrateur)')
    if msgs:
        send(msgs)


if __name__ == '__main__':
    main()
