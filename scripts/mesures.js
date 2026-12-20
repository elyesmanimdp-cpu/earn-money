// Earn Money (EM) - mesures du score de l'application, pour la page admin « Apprenti ».
// Ouvre index.html dans Chrome sans interface et, pour chaque valeur et chaque séance demandée, relève avec LE MÊME CODE
// que la page Analyse (fonction reading) l'effet de chacune des 18 mesures du score : +1, -1 ou 0 (la somme des alertes de séance peut dépasser 1).
// Astuce : on donne à chaque mesure un poids différent (puissance de 2), ce qui permet de reconnaître la mesure à partir de chaque point du score.
// Usage : node scripts/mesures.js --last 2           (les 2 dernières séances)
//         node scripts/mesures.js --dates 2026-12-17,2026-12-18
//         node scripts/mesures.js --last 260 --sortie hist.json
// Écrit mesures.json (non enregistré dans le dépôt) : { cfg, cles, jours: { date: { mkt, tun, rows: { valeur: { u, c, il } } } } }
const fs = require('fs'), path = require('path');
let pw; try { pw = require('playwright'); } catch (e) { pw = require('playwright-core'); }
const ROOT = path.resolve(__dirname, '..');
const arg = k => { const i = process.argv.indexOf(k); return i > 0 ? process.argv[i + 1] : null; };
(async () => {
  const b = await pw.chromium.launch(process.env.CI ? { channel: 'chrome' } : { executablePath: process.env.CHROME || undefined, args: ['--no-sandbox'] });
  const p = await b.newPage();
  await p.route(/jsdelivr|google|supabase/, r => r.abort());
  await p.goto('file://' + path.join(ROOT, 'index.html'));
  await p.waitForFunction(() => typeof reading === 'function' && typeof DATA !== 'undefined', null, { timeout: 30000 });
  // réglage du score choisi par l'administrateur (table settings) : l'Apprenti part du même score que l'application
  let cfg = null;
  try {
    const { url, key } = await p.evaluate(() => ({ url: SB_URL, key: SB_KEY }));
    const r = await fetch(url + '/rest/v1/settings?key=eq.score&select=value', { headers: { apikey: key, Authorization: 'Bearer ' + key } });
    const rows = r.ok ? await r.json() : [];
    cfg = rows && rows[0] ? rows[0].value : null;
  } catch (e) { console.log('Réglage du score non lu (par défaut) :', e.message); }
  await p.evaluate(c => applyScoreCfg(c), cfg);
  const dates = arg('--dates') ? arg('--dates').split(',') : null, last = +(arg('--last') || 2);
  const out = await p.evaluate(({ dates, last }) => {
    const CLES = Object.keys(W_DEF);                                   // les 18 mesures, dans l'ordre de l'application
    const REEL = { ...W_SC };
    const idx = dates ? dates.map(d => D.indexOf(d)).filter(i => i >= 0) : Array.from({ length: last }, (_, k) => LAST - last + 1 + k).filter(i => i >= 210);
    const J = {}; let ecarts = 0, total = 0;
    const TAG = {}; CLES.forEach((k, j) => TAG[k] = Math.pow(2, j));
    idx.forEach(i => {
      const rows = {};
      TRADABLE.forEach(n => {
        const x = snap(n, i); if (!x || x.c == null) return;
        const u = new Array(CLES.length).fill(0);
        Object.assign(W_SC, TAG);
        let r; try { r = reading(x) } catch (e) { Object.assign(W_SC, REEL); return }
        Object.assign(W_SC, REEL);
        r.pts.forEach(q => { const d = q[2]; if (!d) return; const j = Math.round(Math.log2(Math.abs(d))); const m = Math.abs(d) / Math.pow(2, j); if (j >= 0 && j < CLES.length && Math.abs(m - Math.round(m)) < 1e-9) u[j] += d / Math.pow(2, j) });
        // contrôle : la somme pondérée avec les vrais poids doit redonner exactement le score de l'application
        let r2; try { r2 = reading(x) } catch (e) { return }
        const s = CLES.reduce((a, k, j) => a + REEL[k] * u[j], 0); total++; if (Math.abs(s - r2.score) > 1e-6) ecarts++;
        rows[n] = { u, c: x.c, il: x.tresIlliquide ? 2 : x.illiquid ? 1 : 0, s: Math.round(r2.score * 1000) / 1000 };
      });
      const t = S('TUNINDEX');
      J[D[i]] = { mkt: mktUp(i), tun: t.c[i], mm50: t.m50[i], rows };
    });
    return { cles: CLES, W: REEL, achat: SEUIL_ACHAT, vente: SEUIL_VENTE, filtre: MKT_F, jours: J, ecarts, total };
  }, { dates, last });
  out.cfg = cfg ? (cfg.nom || cfg.id || 'réglage personnalisé') : 'par défaut';
  fs.writeFileSync(path.resolve(ROOT, arg('--sortie') || 'mesures.json'), JSON.stringify(out));
  console.log('Mesures :', Object.keys(out.jours).length, 'séance(s),', out.total, 'lectures, écarts de contrôle :', out.ecarts, '· réglage :', out.cfg);
  await b.close();
})().catch(e => { console.error('Mesures non calculées :', e.message); process.exit(1); });
