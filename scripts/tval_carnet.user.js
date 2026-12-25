// ==UserScript==
// @name         Earn Money - carnet d'ordres Tunisie Valeurs
// @namespace    earnmoney.tn
// @version      1.3
// @description  Lit (sans rien cliquer d'autre que les onglets du marché) le tableau « Continu » et « Fixing » de Tval Trade toutes les 2 minutes pendant la séance et l'envoie à Supabase. Recharge la page chaque minute et lit un rechargement sur deux (donc toutes les 2 minutes).
// @match        https://www.tvaltrade.com/*
// @grant        GM_xmlhttpRequest
// @grant        GM_getValue
// @grant        GM_setValue
// @grant        GM_registerMenuCommand
// @connect      ddlpozknvfrmnzvoloqv.supabase.co
// ==/UserScript==
/*
  Ce script tourne DANS ton Chrome, sur la page Tval Trade que tu as ouverte et où tu es connecté toi-même.
  - Il ne connaît ni ton identifiant ni ton mot de passe Tunisie Valeurs.
  - Il ne touche à aucun bouton d'ordre : il change seulement d'onglet (Continu, Fixing) pour lire le tableau.
  - La clé d'envoi (la même que cle_seance.txt) se saisit une seule fois, par le menu de Tampermonkey
    « Saisir la clé d'envoi » : elle reste dans ton navigateur, jamais dans GitHub ni dans le chat.
  - Il travaille de 8 h 55 à 15 h 05 (heure de Tunis), du lundi au vendredi, et n'envoie que si la
    mise à jour de Tunisie Valeurs a changé depuis le dernier envoi.
*/
(function () {
  'use strict';
  const URL = 'https://ddlpozknvfrmnzvoloqv.supabase.co/functions/v1/carnet';
  const GUET_MS = 15000;      // le script regarde l'horloge toutes les 15 s
  const LECTURE_MS = 20000;   // la page se remplit pendant 20 s après un rechargement, puis on lit
  const CYCLE_MS = 60000;     // rechargement de la page chaque minute (une lecture tous les 2 rechargements)
  const ONGLETS = [['radioRes0', 'Continu'], ['radioRes1', 'Fixing']];
  // colonnes de la grille : 1 titre, 3 QtéA, 4 achat, 5 vente, 6 QtéV, 7 dernier, 8 QtéE, 10 var %, 12 CQtéE,
  // 13 seuil bas, 14 seuil haut, 15 cours veille, 16 CMP, 17 min, 18 max
  const COLS = [3, 4, 5, 6, 7, 8, 10, 12, 13, 14, 15, 16, 17, 18];

  const num = s => { s = (s || '').replace(/\s/g, '').replace(',', '.'); const v = parseFloat(s); return isFinite(v) ? v : null; };

  // ligne de cellules (textes) -> [titre, marché, QtéA, achat, vente, QtéV, dernier, QtéE, var %, CQtéE, seuilBas, seuilHaut, veille, cmp, min, max]
  function ligne(cells, marche) {
    const nom = (cells[1] || '').replace(/\s+/g, ' ').trim();
    if (!nom) return null;
    return [nom, marche].concat(COLS.map(i => num(cells[i])));
  }

  function jourEtMaj(texte) {
    const j = /Séance du\s*:?\s*(\d{2})\/(\d{2})\/(\d{4})/.exec(texte);
    const m = /mise à jour à\s*:?\s*(\d{2}:\d{2}:\d{2})/.exec(texte);
    return { jour: j ? j[3] + '-' + j[2] + '-' + j[1] : null, maj: m ? m[1] : null };
  }

  const tunis = () => new Date(new Date().toLocaleString('en-US', { timeZone: 'Africa/Tunis' }));
  function dansLaSeance() {
    const d = tunis(), h = d.getHours() * 60 + d.getMinutes(), s = d.getDay();
    return s >= 1 && s <= 5 && h >= 8 * 60 + 55 && h <= 15 * 60 + 5;
  }

  const pause = ms => new Promise(r => setTimeout(r, ms));
  const lireGrille = marche => [...document.querySelectorAll('table.pq-grid-table')[0].rows]
    .map(r => ligne([...r.cells].map(c => c.innerText.trim()), marche)).filter(Boolean);

  // indice affiché en haut de la page (« Tunindex : 19044.20  Var. % : -0.47% ») -> ligne [« TUNINDEX », « Indice », …, niveau (col. 7), …, var % (col. 10), …]
  function ligneIndice(texte) {
    const m = /Tunindex\s*:?\s*([\d\s.,]+?)\s*(?:Var|$|\n)/i.exec(texte || '');
    const niveau = m ? num(m[1]) : null;
    if (!(niveau > 1000)) return null;
    const v = /Var\.?\s*%\s*:?\s*(-?[\d.,]+)/i.exec(texte);
    const l = ['TUNINDEX', 'Indice'].concat(COLS.map(() => null));
    l[6] = niveau; l[8] = v ? num(v[1]) : null;
    return l;
  }

  async function releve() {
    const depart = ONGLETS.find(o => { const r = document.getElementById(o[0]); return r && r.checked; });
    let rows = [];
    for (const [id, nom] of ONGLETS) {
      const r = document.getElementById(id);
      if (!r) throw new Error('onglet introuvable : ' + nom);
      if (!r.checked) { r.click(); await pause(1500); }
      rows = rows.concat(lireGrille(nom));
    }
    // on remet l'onglet que tu regardais
    const reste = document.getElementById(depart ? depart[0] : 'radioRes5');
    if (reste && !reste.checked) reste.click();
    const idx = ligneIndice(document.body.innerText);
    if (idx) rows.push(idx);
    return rows;
  }

  // signal d'état seul (sans relevé) : 'ok' ou 'deconnecte' -> bandeau dans l'espace administrateur
  function signaler(etat) {
    const cle = GM_getValue('cle_envoi', '');
    if (!cle) return;
    GM_xmlhttpRequest({
      method: 'POST', url: URL, timeout: 30000,
      headers: { 'Content-Type': 'application/json', 'x-seance-key': cle },
      data: JSON.stringify({ etat }),
      onload: r => console.log('[EM carnet] état', etat, '->', r.status),
      onerror: () => console.log('[EM carnet] échec réseau (état)'),
      ontimeout: () => console.log('[EM carnet] délai dépassé (état)')
    });
  }

  function envoyer(jour, maj, rows) {
    const cle = GM_getValue('cle_envoi', '');
    if (!cle) { console.log('[EM carnet] clé d\'envoi absente : menu Tampermonkey > Saisir la clé d\'envoi'); return; }
    GM_xmlhttpRequest({
      method: 'POST', url: URL, timeout: 30000,
      headers: { 'Content-Type': 'application/json', 'x-seance-key': cle },
      data: JSON.stringify({ jour, maj, rows }),
      onload: r => console.log('[EM carnet]', jour, maj, rows.length, 'titres ->', r.status, (r.responseText || '').slice(0, 80)),
      onerror: () => console.log('[EM carnet] échec réseau'),
      ontimeout: () => console.log('[EM carnet] délai dépassé')
    });
  }

  // la page se recharge : la mémoire du script est remise à zéro, donc ces deux valeurs sont gardées par Tampermonkey
  let dernier = GM_getValue('dernier', '');
  const chargeA = Date.now();   // le rechargement relance le script : ce moment = début du cycle
  const n = GM_getValue('chargements', 0) + 1;   // numéro du chargement
  GM_setValue('chargements', n);
  const tourDeLecture = n % 2 === 0;             // un chargement sur deux => une lecture toutes les 2 minutes
  let lu = false, alerte = false;

  // quoi faire à cet instant : 'lire' (20 s après le chargement, un chargement sur deux), 'recharger' (60 s après), ou rien
  function decision(age, dejaLu, enSeance, connecte, lecture) {
    if (!enSeance || !connecte) return null;
    if (age >= CYCLE_MS) return 'recharger';
    if (lecture && age >= LECTURE_MS && !dejaLu) return 'lire';
    return null;
  }

  async function lire() {
    try {
      const { jour, maj } = jourEtMaj(document.body.innerText);
      if (!jour || !maj) return;
      if (jour + maj === dernier) { signaler('ok'); return; }   // rien de nouveau chez Tunisie Valeurs : la page est vivante, on le signale seulement
      const rows = await releve();
      if (rows.length < 30) { console.log('[EM carnet] tableau incomplet :', rows.length); return; }
      dernier = jour + maj; GM_setValue('dernier', dernier);
      envoyer(jour, maj, rows);
    } catch (e) { console.log('[EM carnet] erreur', e && e.message); }
  }

  async function guet() {
    const { jour, maj } = jourEtMaj(document.body.innerText);
    // si la session est perdue (page de connexion), on ne recharge pas : c'est toi qui te reconnectes
    // session perdue (page de connexion) : on prévient une fois par chargement, 30 s après (la page a eu le temps de se remplir)
    if (!(jour && maj) && dansLaSeance() && !alerte && Date.now() - chargeA >= 30000) { alerte = true; signaler('deconnecte'); }
    const d = decision(Date.now() - chargeA, lu, dansLaSeance(), !!(jour && maj), tourDeLecture);
    if (d === 'lire') { lu = true; await lire(); }
    else if (d === 'recharger') { console.log('[EM carnet] rechargement de la page'); location.reload(); }
  }

  if (typeof GM_registerMenuCommand === 'function') {
    GM_registerMenuCommand('Saisir la clé d\'envoi', () => {
      const v = window.prompt('Colle ici la clé d\'envoi (la même que cle_seance.txt) :');
      if (v) { GM_setValue('cle_envoi', v.trim()); console.log('[EM carnet] clé enregistrée'); }
    });
  }
  if (typeof module !== 'undefined') module.exports = { ligneIndice, ligne, jourEtMaj, num, COLS, decision, CYCLE_MS, LECTURE_MS };
  else setInterval(guet, GUET_MS);
})();
