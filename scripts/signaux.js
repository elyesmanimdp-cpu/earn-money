// Earn Money (EM) - signaux de la lecture technique du jour pour la lettre de clôture.
// Ouvre index.html dans Chrome sans interface, calcule la lecture (même code que la page Analyse)
// pour chaque valeur à la dernière séance et écrit signaux.json (non enregistré dans le dépôt).
const fs = require('fs'), path = require('path');
let pw; try { pw = require('playwright'); } catch (e) { pw = require('playwright-core'); }
const ROOT = path.resolve(__dirname, '..');
(async () => {
  const b = await pw.chromium.launch(process.env.CI ? { channel: 'chrome' } : {});
  const p = await b.newPage();
  await p.route(/jsdelivr|google|supabase/, r => r.abort());
  await p.goto('file://' + path.join(ROOT, 'index.html'));
  await p.waitForFunction(() => typeof readingAt === 'function' && typeof DATA !== 'undefined', null, { timeout: 30000 });
  // réglage du score choisi par l'administrateur (table settings), pour que la lettre utilise le même score que l'application
  try {
    const { url, key } = await p.evaluate(() => ({ url: SB_URL, key: SB_KEY }));
    const r = await fetch(url + '/rest/v1/settings?key=eq.score&select=value', { headers: { apikey: key, Authorization: 'Bearer ' + key } });
    const rows = r.ok ? await r.json() : [];
    const cfg = rows && rows[0] ? rows[0].value : null;
    await p.evaluate(c => applyScoreCfg(c), cfg);
    console.log('Réglage du score :', cfg ? (cfg.nom + ' · achat ≥ ' + cfg.achat + ' · filtre ' + (cfg.filtre !== false ? 'oui' : 'non')) : 'par défaut');
  } catch (e) { console.log('Réglage du score non lu (par défaut) :', e.message); }
  const out = await p.evaluate(() => {
    const R = {}, txt = s => String(s || '').replace(/<[^>]*>/g, '');
    for (const n of TRADABLE) {
      const r = readingAt(n, D[LAST]); if (!r) continue;
      const f = c => txt((r.pts.find(q => q[0] === c) || ['', ''])[1]);
      R[n] = { concl: r.concl, score: r.score, c: DATA.stocks[n].c[LAST], up: f('up'), dn: f('down') };
    }
    return { date: D[LAST], rows: R };
  });
  fs.writeFileSync(path.join(ROOT, 'signaux.json'), JSON.stringify(out));
  const k = Object.values(out.rows).reduce((a, x) => (a[x.concl] = (a[x.concl] || 0) + 1, a), {});
  console.log('Signaux du', out.date, ':', JSON.stringify(k));
  await b.close();
})().catch(e => { console.error('Signaux non calculés :', e.message); process.exit(0); });
