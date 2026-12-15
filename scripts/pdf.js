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
    await p.pdf({ path: path.join(dir, f.replace(/\.html$/, '.pdf')), format: 'A4', printBackground: true,
                  margin: { top: '14mm', bottom: '14mm', left: '12mm', right: '12mm' } });
  }
  await b.close();
  console.log(files.length, 'PDF créé(s)');
})().catch(e => { console.error('PDF impossible :', e.message); process.exit(1); });
