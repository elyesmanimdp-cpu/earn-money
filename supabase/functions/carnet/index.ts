// Reçoit le carnet d'ordres relevé sur Tunisie Valeurs pendant la séance et le range dans carnet_seance.
// Même mot de passe partagé que la fonction « seance » (secret SEANCE_KEY), que seul le relevé connaît.
// À déployer sans contrôle de jeton : supabase functions deploy carnet --no-verify-jwt
import { createClient } from "https://esm.sh/@supabase/supabase-js@2";

const GARDER_JOURS = 90; // durée de conservation : 90 jours (choix d'Elyes, 24/12/2026)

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
  const sb = createClient(Deno.env.get("SUPABASE_URL")!, Deno.env.get("SUPABASE_SERVICE_ROLE_KEY")!);
  // signal d'état du serveur (sans relevé) : « ok » = page vivante, « deconnecte » = session Tunisie Valeurs perdue
  // notification sur le téléphone (application gratuite ntfy) quand la session Tunisie Valeurs est perdue, puis quand elle revient
  const prevenir = async (titre: string, texte: string, urgent: boolean) => {
    const sujet = Deno.env.get("NTFY_TOPIC");
    if (!sujet) return;
    try {
      await fetch("https://ntfy.sh/" + encodeURIComponent(sujet), {
        method: "POST", body: texte,
        headers: { "Title": titre, "Priority": urgent ? "high" : "default", "Tags": urgent ? "warning" : "white_check_mark" },
      });
    } catch (_) { /* la notification ne doit jamais bloquer le relevé */ }
  };
  const signal = async (etat: string) => {
    const avant = await sb.from("settings").select("value").eq("key", "tval_etat").maybeSingle();
    const e0 = avant.data && avant.data.value && avant.data.value.etat;
    if (etat === "deconnecte" && e0 !== "deconnecte") await prevenir("Earn Money : session Tunisie Valeurs perdue", "Reconnecte-toi sur le serveur : les relevés sont arrêtés.", true);
    if (etat === "ok" && e0 === "deconnecte") await prevenir("Earn Money : session rétablie", "Les relevés Tunisie Valeurs ont repris.", false);
    await sb.from("settings").upsert({ key: "tval_etat", value: { etat, at: new Date().toISOString() }, updated_at: new Date().toISOString() });
  };
  if (b && (b.etat === "ok" || b.etat === "deconnecte") && !b.rows) {
    await signal(b.etat);
    return new Response("ok");
  }
  const rows = b && b.rows;
  if (!Array.isArray(rows) || rows.length < 30 || !/^\d{4}-\d{2}-\d{2}$/.test(b.jour || "")) {
    return new Response("Données invalides", { status: 400 });
  }
  const maj = typeof b.maj === "string" ? b.maj.slice(0, 20) : null;
  const { error } = await sb.from("carnet_seance").insert({ jour: b.jour, maj, rows });
  if (error) return new Response(error.message, { status: 500 });
  const limite = new Date(Date.now() - GARDER_JOURS * 864e5).toISOString().slice(0, 10);
  await sb.from("carnet_seance").delete().lt("jour", limite);
  await signal("ok");
  // deuxième source : on fusionne ce relevé avec le dernier instantané ilboursa et, si Tunisie Valeurs a des volumes plus à jour, on l'ajoute à cours_seance
  try {
    const i = await sb.from("cours_seance").select("rows").eq("jour", b.jour).order("at", { ascending: false }).limit(1);
    if (i.data && i.data.length) {
      const f = fusion(i.data[0].rows, rows);
      if (f.n > 0) await sb.from("cours_seance").insert({ jour: b.jour, rows: f.rows });
    }
  } catch (_) { /* ilboursa seul */ }
  return new Response("ok");
});
