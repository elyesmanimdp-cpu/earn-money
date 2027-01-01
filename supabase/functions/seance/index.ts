// Reçoit les cours pris pendant la séance par le serveur (toutes les 5 minutes) et les range dans cours_seance.
// Protégée par un mot de passe partagé (secret SEANCE_KEY) que seul le serveur connaît.
import { createClient } from "https://esm.sh/@supabase/supabase-js@2";

// ---- FUSION_DEBUT : deuxième source Tunisie Valeurs (même code dans les fonctions « seance » et « carnet ») ----
// Tunisie Valeurs est la source principale. Pour chaque titre on prend ilboursa seulement si Tunisie Valeurs n'a pas de cours,
// ou si le volume cumulé du jour d'ilboursa est plus élevé que celui du dernier relevé Tunisie Valeurs (ilboursa est alors plus à jour).
// Ligne ilboursa : [code, ouverture, haut, bas, volume, dernier] ; ligne Tval : [nom, marché, QtéA, achat, vente, QtéV, dernier, QtéE, var %, CQtéE, seuilBas, seuilHaut, veille, cmp, min, max]
const TVAL_CODES: Record<string, string> = {"TUNINDEX": "PX1", "AMEN BANK": "AB", "ARTES": "ARTES", "ASSURANCES MAGHREBIA": "ASSMA", "ATB": "ATB", "ATL": "ATL", "ATTIJARI BANK": "TJARI", "ATTIJARI LEASING": "TJL", "BH": "BH", "BIAT": "BIAT", "BNA": "BNA", "BNA ASSURANCES": "BNASS", "BT": "BT", "CARTHAGE CEMENT": "CC", "CELLCOM": "CELL", "CIL": "CIL", "CITY CARS": "CITY", "DELICE HOLDING": "DH", "ENNAKL AUTOMOBILES": "NAKL", "ESSOUKNA": "SOKNA", "EURO-CYCLES": "ECYCL", "I.C.F.": "ICF", "LAND`OR": "LNDOR", "MAGHREBIA VIE": "AMV", "MPBS": "MPBS", "NEW BODY LINE": "NBL", "OFFICEPLAST": "PLAST", "ONE TECH HOLDING": "OTH", "POULINA G H": "PGH", "SAH LILAS": "SAH", "SAM": "SAM", "SFBT": "SFBT", "SIAME": "SIAME", "SMART TUNISIE": "SMART", "SOTETEL": "SOTET", "SOTIPAPIER": "STPAP", "SOTRAPIL": "STPIL", "SOTUMAG": "MGR", "SOTUVER": "SOTUV", "SPDIT SICAF": "SPDIT", "STA": "STA", "STAR": "STAR", "STB": "STB", "TELNET HOLDING": "TLNET", "TPR": "TPR", "TUNISIE LEASING ET FACTORING": "TLS", "UIB": "UIB", "UNIMED": "UMED", "AETECH": "AETEC", "AIR LIQUIDE TUNISIE": "AL", "ALKIMIA": "ALKIM", "ASSAD": "ASSAD", "ASTREE": "AST", "BEST LEASE": "BL", "BH ASSURANCE": "BHASS", "BH LEASING": "BHL", "CIMENTS DE BIZERTE": "SCB", "HANNIBAL LEASE": "HL", "MAGASIN GENERAL": "MAG", "MONOPRIX": "MNP", "PLACEM. DE TUNISIE": "PLTU", "SANIMED": "SMD", "SIMPAR": "SIMPA", "SIPHAT": "SIPHA", "SITS": "SITS", "SOMOCER": "SOMOC", "SOTEMAIL": "SOTEM", "STIP": "STIP", "TAWASOL GH": "TGH", "TUNINVEST-SICAR": "TINV", "TUNIS RE": "TRE", "TUNISAIR": "TAIR", "UADH": "UADH", "UBCI": "UBCI", "WIFACK INTERNATIONAL BANK": "WIFAK", "BTE (ADP)": "BTE"};
function fusion(ib: any[], tv: any[]): { rows: any[]; n: number } {
  const num = (x: any) => { const v = parseFloat(String(x ?? "").replace(/\s/g, "").replace(",", ".")); return isFinite(v) ? v : 0; };
  const par: Record<string, any[]> = {};
  for (const t of tv || []) { const c = TVAL_CODES[t[0]]; if (c) par[c] = t; }
  let n = 0;
  const rows = (ib || []).map((r: any[]) => {
    const t = par[r[0]];
    if (!t) return r;
    const dernier = num(t[6]), vol = num(t[9]);
    if (t[1] === "Indice") {   // l'indice lu en haut de la page Tunisie Valeurs (ilboursa ne le met plus à jour) : on garde son volume, on remplace le niveau
      if (!(dernier > 0)) return r;
      n++;
      return [r[0], r[1], Math.max(num(r[2]), dernier).toFixed(2), [num(r[3]), dernier].filter((x) => x > 0).reduce((a, b) => Math.min(a, b), 1e12).toFixed(2), r[4], dernier.toFixed(2)];
    }
    // Tunisie Valeurs d'abord (dernier vrai échange). ilboursa seulement si Tunisie Valeurs n'a pas de cours, ou s'il a
    // plus de volume ET le même cours (ilboursa peut afficher un prix-seuil quand la valeur est réservée : 29/12/2026, MPBS 10,60 au lieu de 10,50).
    if (!(dernier > 0)) return r;
    if (num(r[4]) > vol && Math.abs(num(r[5]) - dernier) < 0.0005) return r;
    const haut = Math.max(num(r[2]), num(t[15]), dernier);
    const bas = [num(r[3]), num(t[14]), dernier].filter((x) => x > 0).reduce((a, b) => Math.min(a, b), 1e12);
    n++;
    return [r[0], r[1], haut.toFixed(2), bas.toFixed(2), String(Math.round(vol)), dernier.toFixed(2)];
  });
  return { rows, n };
}
// ---- FUSION_FIN ----

Deno.serve(async (req) => {
  if (req.method !== "POST") return new Response("POST seulement", { status: 405 });
  const cle = Deno.env.get("SEANCE_KEY");
  if (!cle || req.headers.get("x-seance-key") !== cle) return new Response("Refusé", { status: 401 });
  let b: any;
  try { b = await req.json(); } catch { return new Response("JSON illisible", { status: 400 }); }
  const rows = b && b.rows;
  if (!Array.isArray(rows) || rows.length < 30 || !/^\d{4}-\d{2}-\d{2}$/.test(b.jour || "")) {
    return new Response("Données invalides", { status: 400 });
  }
  // Jour sans séance (week-end ou jour férié, liste de data/feries.json à tenir à jour ici) : on ne range rien.
  const JOURS_FERIES = ["2027-01-01", "2027-03-10", "2027-03-11", "2027-04-09", "2027-05-17", "2027-08-13", "2027-10-15", "2027-12-17"];
  const wj = new Date(b.jour + "T12:00:00Z").getUTCDay();
  if (wj === 0 || wj === 6 || JOURS_FERIES.includes(b.jour)) {
    return new Response(JSON.stringify({ ok: true, ignore: "jour sans séance" }), { status: 200, headers: { "Content-Type": "application/json" } });
  }
  const sb = createClient(Deno.env.get("SUPABASE_URL")!, Deno.env.get("SUPABASE_SERVICE_ROLE_KEY")!);
  // deuxième source : dernier relevé Tunisie Valeurs du jour (carnet_seance), prioritaire titre par titre, sauf si ilboursa a un volume cumulé plus élevé
  let rowsOut = rows;
  try {
    const c = await sb.from("carnet_seance").select("rows, at").eq("jour", b.jour).order("id", { ascending: false }).limit(1);
    if (c.data && c.data.length) {
      // le relevé Tunisie Valeurs n'est repris que s'il a moins de 10 minutes (sinon ilboursa fait foi)
      const frais = Date.now() - new Date(c.data[0].at).getTime() < 10 * 60 * 1000;
      rowsOut = frais ? fusion(rows, c.data[0].rows).rows : rows;
    }
  } catch (_) { /* en cas de souci, on garde ilboursa seul */ }
  const { error } = await sb.from("cours_seance").insert({ jour: b.jour, rows: rowsOut });
  if (error) return new Response(error.message, { status: 500 });
  // on ne garde que 3 jours d'historique
  const limite = new Date(Date.now() - 3 * 864e5).toISOString().slice(0, 10);
  await sb.from("cours_seance").delete().lt("jour", limite);
  return new Response("ok");
});
