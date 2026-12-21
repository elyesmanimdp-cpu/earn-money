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
let dernier: unknown[] = []; // dernier bon résultat, même périmé
// actualités d'une société (page Analyse) : cache 30 minutes par société
const cacheSoc = new Map<string, { t: number; items: unknown[] }>();
const BON = /hausse|progress|croissance|b[ée]n[ée]fice (net )?en hausse|am[ée]lior|record|bond|augment|dividende|distribu|solide|performan|succ[eè]s|contrat|acquisition|expansion/i;
const MAUVAIS = /baisse|recul|perte|d[ée]ficit|chute|repli|d[ée]grad|difficult|sanction|suspens|litige|endettement|d[ée]clin|crise|amende|retard/i;
const sansAccent = (x: string) => x.normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase();
const ton = (t: string) => { const b = BON.test(t), m = MAUVAIS.test(t); return b && !m ? 1 : m && !b ? -1 : 0; };
async function societe(nom: string, alias: string[]) {
  const k = nom.toLowerCase();
  const c = cacheSoc.get(k);
  if (c && Date.now() - c.t < 30 * 60 * 1000) return c.items;
  const noms = [nom, ...alias].filter(Boolean);
  const lots = await Promise.allSettled(noms.slice(0, 3).map((n) => lire(`"${n}" Tunisie`, 90)));
  const vus = new Set<string>(), items: { t: string; u: string; s: string; d: number; ton: number }[] = [];
  const cle = noms.map((n) => sansAccent(n).replace(/[^a-z0-9 ]+/g, " ").trim()).filter((n) => n.length >= 2);
  const limite = Date.now() - 90 * 864e5;
  for (const l of lots) if (l.status === "fulfilled") for (const x of l.value) {
    const tt = " " + sansAccent(x.t).replace(/[^a-z0-9 ]+/g, " ") + " ";
    const kk = tt.trim().slice(0, 70);
    if (!x.t || !x.u || vus.has(kk) || x.d < limite) continue;
    if (!cle.some((n) => new RegExp(`(^|\\s)${n.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}(\\s|$)`).test(tt))) continue;
    vus.add(kk); items.push({ ...x, ton: ton(x.t) });
  }
  items.sort((a, b) => b.d - a.d);
  const out = items.slice(0, 12);
  if (out.length) cacheSoc.set(k, { t: Date.now(), items: out });
  return out;
}

const dec = (s: string) => s.replace(/<!\[CDATA\[([\s\S]*?)\]\]>/g, "$1").replace(/&amp;/g, "&").replace(/&lt;/g, "<").replace(/&gt;/g, ">")
  .replace(/&quot;/g, '"').replace(/&#39;|&apos;/g, "'").replace(/&#(\d+);/g, (_, n) => String.fromCharCode(+n)).trim();
const tag = (x: string, t: string) => { const m = x.match(new RegExp(`<${t}[^>]*>([\\s\\S]*?)</${t}>`)); return m ? dec(m[1]) : ""; };

const pause = (ms: number) => new Promise((r) => setTimeout(r, ms));
let fin = 0; // heure limite de la requête en cours (évite de dépasser le délai du client)
async function rss(u: string) {
  const reste = fin - Date.now();
  if (reste < 800) throw new Error("temps écoulé");
  const r = await fetch(u, { headers: { "User-Agent": "Mozilla/5.0 (EarnMoney actus)" }, signal: AbortSignal.timeout(Math.min(5000, reste)) });
  if (!r.ok) throw new Error("HTTP " + r.status);
  return await r.text();
}
function lireXml(xml: string) {
  return [...xml.matchAll(/<item>([\s\S]*?)<\/item>/g)].map((m) => {
    const it = m[1], src = tag(it, "source") || tag(it, "News:Source");
    let t = tag(it, "title");
    if (src && t.endsWith(" - " + src)) t = t.slice(0, -(src.length + 3));
    return { t, u: tag(it, "link"), s: src, d: Date.parse(tag(it, "pubDate")) || 0 };
  });
}
// Google Actualités (2 essais) ; si la liste reste vide ou si Google refuse : Bing Actualités en secours
async function lire(q: string, jours = 14) {
  const g = `https://news.google.com/rss/search?q=${encodeURIComponent(jours > 30 ? q : q + ` when:${jours}d`)}&hl=fr&gl=TN&ceid=TN:fr`;
  for (let k = 0; k < 2; k++) {
    try { const x = lireXml(await rss(g)); if (x.length) return x; } catch (_e) { /* on réessaie */ }
    if (k === 0) await pause(700 + Math.random() * 500);
  }
  try { const x = lireXml(await rss(`https://www.bing.com/news/search?q=${encodeURIComponent(q)}&format=rss&setmkt=fr-TN`)); if (x.length) return x; } catch (_e) { /* secours en échec */ }
  return [];
}

Deno.serve(async (req) => {
  if (req.method === "OPTIONS") return new Response("ok", { headers: CORS });
  const json = (o: unknown) => new Response(JSON.stringify(o), { headers: { ...CORS, "Content-Type": "application/json", "Cache-Control": "public, max-age=600" } });
  try {
    let corps: { societe?: string; alias?: string[] } = {};
    if (req.method === "POST") { try { corps = await req.json(); } catch { corps = {}; } }
    if (corps.societe && typeof corps.societe === "string") {
      fin = Date.now() + 22000;
      const alias = Array.isArray(corps.alias) ? corps.alias.filter((a) => typeof a === "string").slice(0, 2) : [];
      return json({ items: await societe(corps.societe.slice(0, 60), alias) });
    }
    if (cache && Date.now() - cache.t < 15 * 60 * 1000) return json({ items: cache.items, cache: true });
    fin = Date.now() + 22000;
    const lots: PromiseSettledResult<{ t: string; u: string; s: string; d: number }[]>[] = [];
    for (let i = 0; i < REQUETES.length; i += 3) {
      lots.push(...await Promise.allSettled(REQUETES.slice(i, i + 3).map((q) => lire(q, 14))));
      if (i + 3 < REQUETES.length) await pause(300);
    }
    const vus = new Set<string>(), items: { t: string; u: string; s: string; d: number }[] = [];
    const limite = Date.now() - 14 * 864e5;
    for (const l of lots) if (l.status === "fulfilled") for (const x of l.value) {
      const k = x.t.toLowerCase().replace(/[^a-z0-9à-ÿ]+/g, " ").trim().slice(0, 70);
      if (!x.t || !x.u || vus.has(k) || x.d < limite || !FINANCE.test(x.t)) continue;
      vus.add(k); items.push(x);
    }
    items.sort((a, b) => b.d - a.d);
    const out = items.slice(0, 30);
    if (out.length) { cache = { t: Date.now(), items: out }; dernier = out; return json({ items: out }); }
    return json({ items: cache?.items ?? dernier, perime: true });
  } catch (e) {
    console.log("actus", String(e));
    return json({ items: cache?.items ?? dernier, erreur: true });
  }
});
