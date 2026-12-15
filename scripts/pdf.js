// Earn Money (EM) - convertit chaque fichier .html d'un dossier en .pdf (A4) avec Chrome sans interface.
// Usage : node scripts/pdf.js DOSSIER
const fs = require('fs'), path = require('path');
let pw; try { pw = require('playwright'); } catch (e) { pw = require('playwright-core'); }
(async () => {
  const dir = path.resolve(process.argv[2] || '.');
  const files = fs.readdirSync(dir).filter(f => f.endsWith('.html'));
  const b = await pw.chromium.launch(process.env.CI ? { channel: 'chrome' } : {});
  const p = await b.newPage();
  for (const f of files) {
    await p.goto('file://' + path.join(dir, f));
    // une seule page A4 si possible : réduit l'échelle pas à pas (jusqu'à 50 %) tant que le PDF fait plus d'une page
    const out = path.join(dir, f.replace(/\.html$/, '.pdf'));
    for (let scale = 1; ; scale = Math.round((scale - 0.05) * 100) / 100) {
      const buf = await p.pdf({ format: 'A4', printBackground: true, scale,
                                margin: { top: '10mm', bottom: '10mm', left: '10mm', right: '10mm' } });
      const pages = (buf.toString('latin1').match(/\/Type\s*\/Page[^s]/g) || []).length;
      if (pages <= 1 || scale <= 0.5) { fs.writeFileSync(out, buf); break; }
    }
  }
  await b.close();
  console.log(files.length, 'PDF créé(s)');
})().catch(e => { console.error('PDF impossible :', e.message); process.exit(1); });
