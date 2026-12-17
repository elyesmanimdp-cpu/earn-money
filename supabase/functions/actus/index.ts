// Fil d'actualité d'Earn Money : derniers titres de presse sur la Bourse de Tunis et les sociétés cotées (Google Actualités).
// Fonction Supabase « actus » : publique (titres de presse publics), mise en cache 15 minutes.
const CORS = {
  "Access-Control-Allow-Origin": "*",
  "Access-Control-Allow-Headers": "authorization, x-client-info, apikey, content-type",
  "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
};
const REQUETES = [
  '"Bourse de Tunis"', "Tunindex", "BVMT bourse", '"société cotée" Tunisie bourse',
  "ilboursa", "dividende Tunisie société cotée", "résultats semestriels Tunisie société cotée",
];
const FINANCE = /bourse|tunindex|bvmt|cot[ée]e?s?\b|dividende|action(s|naires?)?\b|b[ée]n[ée]fice|r[ée]sultats?|chiffre d.affaires|revenus|ipo|introduction|augmentation de capital|banque|bank|leasing|assurance|cmf|fcp|sicav|obligataire|emprunt|semestre|trimestre|indicateurs d.activit[ée]|capitalisation|march[ée] financier|ilboursa|investissement|investisseurs?/i;
let cache: { t: number; items: unknown[] } | null = null;

const dec = (s: string) => s.replace(/<!\[CDATA\[([\s\S]*?)\]\]>/g, "$1").replace(/&amp;/g, "&").replace(/&lt;/g, "<").replace(/&gt;/g, ">")
  .replace(/&quot;/g, '"').replace(/&#39;|&apos;/g, "'").replace(/&#(\d+);/g, (_, n) => String.fromCharCode(+n)).trim();
const tag = (x: string, t: string) => { const m = x.match(new RegExp(`<${t}[^>]*>([\\s\\S]*?)</${t}>`)); return m ? dec(m[1]) : ""; };

async function lire(q: string) {
  const u = `https://news.google.com/rss/search?q=${encodeURIComponent(q + " when:14d")}&hl=fr&gl=TN&ceid=TN:fr`;
  const r = await fetch(u, { headers: { "User-Agent": "Mozilla/5.0 (EarnMoney actus)" }, signal: AbortSignal.timeout(8000) });
  if (!r.ok) return [];
  const xml = await r.text();
  return [...xml.matchAll(/<item>([\s\S]*?)<\/item>/g)].map((m) => {
    const it = m[1], src = tag(it, "source");
    let t = tag(it, "title");
    if (src && t.endsWith(" - " + src)) t = t.slice(0, -(src.length + 3));
    return { t, u: tag(it, "link"), s: src, d: Date.parse(tag(it, "pubDate")) || 0 };
  });
}

Deno.serve(async (req) => {
  if (req.method === "OPTIONS") return new Response("ok", { headers: CORS });
  const json = (o: unknown) => new Response(JSON.stringify(o), { headers: { ...CORS, "Content-Type": "application/json", "Cache-Control": "public, max-age=600" } });
  try {
    if (cache && Date.now() - cache.t < 15 * 60 * 1000) return json({ items: cache.items, cache: true });
    const lots = await Promise.allSettled(REQUETES.map(lire));
    const vus = new Set<string>(), items: { t: string; u: string; s: string; d: number }[] = [];
    const limite = Date.now() - 14 * 864e5;
    for (const l of lots) if (l.status === "fulfilled") for (const x of l.value) {
      const k = x.t.toLowerCase().replace(/[^a-z0-9à-ÿ]+/g, " ").trim().slice(0, 70);
      if (!x.t || !x.u || vus.has(k) || x.d < limite || !FINANCE.test(x.t)) continue;
      vus.add(k); items.push(x);
    }
    items.sort((a, b) => b.d - a.d);
    const out = items.slice(0, 30);
    if (out.length) cache = { t: Date.now(), items: out };
    return json({ items: out });
  } catch (e) {
    console.log("actus", String(e));
    return json({ items: cache?.items ?? [], erreur: true });
  }
});
