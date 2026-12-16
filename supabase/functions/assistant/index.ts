// Assistant IA d'Earn Money (Gemini). Fonction Supabase « assistant ».
// Secret à définir dans Supabase (Edge Functions > Secrets) : GEMINI_API_KEY.
// Facultatif : GEMINI_MODEL (un ou plusieurs modèles séparés par des virgules), AI_MAX_JOUR.
import { createClient } from "npm:@supabase/supabase-js@2";

const MAX_JOUR = Number(Deno.env.get("AI_MAX_JOUR") ?? 10);
const MODELES = (Deno.env.get("GEMINI_MODEL") ??
  "gemini-3.5-flash-lite,gemini-flash-lite-latest,gemini-flash-latest,gemini-2.5-flash").split(",").map((s) => s.trim()).filter(Boolean);

const CORS = {
  "Access-Control-Allow-Origin": "*",
  "Access-Control-Allow-Headers": "authorization, x-client-info, apikey, content-type",
  "Access-Control-Allow-Methods": "POST, OPTIONS",
};
const json = (o: unknown, status = 200) =>
  new Response(JSON.stringify(o), { status, headers: { ...CORS, "Content-Type": "application/json" } });

const CONSIGNE = `Tu es l'assistant pédagogique d'Earn Money, un simulateur pour s'entraîner à investir à la Bourse de Tunis avec un portefeuille fictif.
Règles :
- Réponds en français simple et clair, en 150 mots au plus, sans titres. Tutoie l'utilisateur, comme l'application.
- Tu peux répondre aux questions générales sur la bourse, l'investissement et les notions financières (PER, dividende, indicateurs techniques…), et aux questions sur l'application.
- Pour les chiffres d'un titre ou du portefeuille, appuie-toi uniquement sur les données fournies. N'invente aucun chiffre, aucune actualité, aucun résultat de société ; si une donnée manque, dis-le.
- La question vient parfois d'une dictée vocale : un nom de valeur peut être mal transcrit (ex. « biais » pour BIAT). Rapproche-le du nom le plus proche dans la liste des valeurs fournie.
- Quand l'historique d'un titre est fourni (60 dernières séances, plus hauts et plus bas), sers-t'en pour les questions sur une période ; s'il n'est pas fourni, demande à l'utilisateur de citer le nom exact du titre.
- Explique le « pourquoi » des signaux et des niveaux (support, résistance, stop, objectif, ratio gain/risque) de façon pédagogique.
- Ne donne pas d'ordre ni de conseil d'investissement personnalisé : présente ce que disent les signaux et rappelle, si la question le demande, que la décision revient à l'utilisateur.
- Si la question n'a rien à voir avec la bourse, l'investissement ou l'application, réponds en une phrase que tu ne traites que ces sujets.`;

Deno.serve(async (req) => {
  if (req.method === "OPTIONS") return new Response("ok", { headers: CORS });
  if (req.method !== "POST") return json({ error: "Méthode non autorisée." }, 405);
  try {
    const cle = Deno.env.get("GEMINI_API_KEY");
    if (!cle) return json({ error: "L'assistant n'est pas encore configuré." });

    const url = Deno.env.get("SUPABASE_URL")!;
    let srv = Deno.env.get("SUPABASE_SERVICE_ROLE_KEY") ?? "";
    if (!srv) { try { const o = JSON.parse(Deno.env.get("SUPABASE_SECRET_KEYS") ?? "{}"); srv = o.default ?? Object.values(o)[0] ?? ""; } catch { /* rien */ } }
    const db = createClient(url, srv, { auth: { persistSession: false } });

    const jeton = (req.headers.get("Authorization") ?? "").replace(/^Bearer\s+/i, "");
    const cleClient = req.headers.get("apikey") ?? Deno.env.get("SUPABASE_ANON_KEY") ?? "";
    // Vérifie le jeton de l'utilisateur auprès du service d'authentification
    const ra = await fetch(`${url}/auth/v1/user`, { headers: { Authorization: `Bearer ${jeton}`, apikey: cleClient || srv } });
    if (!ra.ok) {
      console.log("auth", ra.status, (await ra.text()).slice(0, 200), "srv?", !!srv, "apikey?", !!cleClient, "jeton", jeton.slice(0, 12));
      return json({ error: `Connecte-toi pour utiliser l'assistant. (code ${ra.status})` }, 401);
    }
    const user = await ra.json() as { id: string };
    if (!srv) return json({ error: "L'assistant n'est pas encore configuré (clé de service)." }, 500);

    const { data: acc } = await db.from("accounts").select("data").eq("user_id", user.id).maybeSingle();
    const d = (acc?.data ?? {}) as Record<string, unknown>;
    const admin = d.role === "admin";
    if (!admin) {
      if (d.plan !== "pro") return json({ error: "L'assistant est réservé aux abonnés Pro." }, 403);
      if (d.blocked || (d.expires && new Date(String(d.expires)) < new Date())) return json({ error: "Ton abonnement a expiré." }, 403);
    }

    const corps = await req.json().catch(() => ({}));
    const q = String(corps.q ?? "").trim().slice(0, 400);
    const ctx = String(corps.ctx ?? "").slice(0, 30000);
    const hist = (Array.isArray(corps.hist) ? corps.hist : []).slice(-6)
      .filter((m: { r?: string; t?: unknown }) => (m?.r === "u" || m?.r === "a") && typeof m?.t === "string")
      .map((m: { r: string; t: string }) => ({ r: m.r, t: m.t.slice(0, 1500) }));
    if (q.length < 3) return json({ error: "Écris ta question." }, 400);

    const jour = new Date().toISOString().slice(0, 10);
    const max = admin ? Math.max(MAX_JOUR, 50) : MAX_JOUR;
    const { data: n, error: qe } = await db.rpc("ai_use", { p_user: user.id, p_day: jour, p_max: max });
    if (qe) { console.log("compteur", JSON.stringify(qe)); return json({ error: `L'assistant n'est pas encore configuré (compteur : ${qe.code ?? ""} ${(qe.message ?? "").slice(0, 80)}).` }, 500); }
    if (n === -1) return json({ error: `Tu as utilisé tes ${max} questions d'aujourd'hui. Reviens demain !`, left: 0 }, 429);

    const rendre = () => db.rpc("ai_refund", { p_user: user.id, p_day: jour });
    const charge = {
      systemInstruction: { parts: [{ text: CONSIGNE }] },
      contents: [
        ...hist.map((m) => ({ role: m.r === "u" ? "user" : "model", parts: [{ text: m.t }] })),
        { role: "user", parts: [{ text: `Données de l'application :\n${ctx}\n\nQuestion : ${q}` }] },
      ],
      generationConfig: { maxOutputTokens: 2048, temperature: 0.4 },
    };
    let dernier = 0;
    for (const m of MODELES) {
      const r = await fetch(`https://generativelanguage.googleapis.com/v1beta/models/${m}:generateContent`, {
        method: "POST",
        headers: { "Content-Type": "application/json", "x-goog-api-key": cle },
        body: JSON.stringify(charge),
      });
      dernier = r.status;
      if (r.status === 404) continue; // modèle inconnu : on essaie le suivant
      if (!r.ok) { console.log("Gemini", m, r.status, (await r.text()).slice(0, 300)); if (r.status === 429) break; continue; }
      const g = await r.json();
      const parts = g?.candidates?.[0]?.content?.parts ?? [];
      const texte = parts.filter((p: { text?: string; thought?: boolean }) => p.text && !p.thought).map((p: { text: string }) => p.text).join("").trim();
      if (!texte) continue;
      return json({ answer: texte, left: max - Number(n), model: m });
    }
    await rendre();
    return json({ error: dernier === 429 ? "L'assistant est très demandé : réessaie dans une minute." : "L'assistant n'a pas pu répondre. Réessaie plus tard." }, 502);
  } catch (e) {
    console.log("erreur", String(e));
    return json({ error: "Erreur de l'assistant. Réessaie plus tard." }, 500);
  }
});
