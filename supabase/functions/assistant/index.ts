// Assistant IA d'Earn Money (Gemini). Fonction Supabase « assistant ».
// Secret à définir dans Supabase (Edge Functions > Secrets) : GEMINI_API_KEY.
// Facultatif : GEMINI_MODEL (un ou plusieurs modèles séparés par des virgules), AI_MAX_JOUR.
import { createClient } from "npm:@supabase/supabase-js@2";
import { encodeBase64 } from "jsr:@std/encoding@1/base64";

const MAX_JOUR = Number(Deno.env.get("AI_MAX_JOUR") ?? 10);
const MODELES = (Deno.env.get("GEMINI_MODEL") ??
  "gemini-3.5-flash-lite,gemini-flash-lite-latest,gemini-flash-latest,gemini-2.5-flash").split(",").map((s) => s.trim()).filter(Boolean);

// Modèles pour les études chiffrées (exécution de code Python sur les données fournies)
const MODELES_CALC = (Deno.env.get("GEMINI_MODEL_CALC") ??
  "gemini-flash-latest,gemini-3.8-flash,gemini-3.6-flash,gemini-3-flash,gemini-2.5-flash").split(",").map((s) => s.trim()).filter(Boolean);
const AIDE_CALC = `Un fichier CSV est joint (données de l'application) : une ligne par séance (colonne « date », de la plus ancienne à la plus récente), puis pour chaque valeur deux colonnes : « NOM » = cours de clôture en DT (dernier cours connu si la valeur n'a pas été échangée) et « NOM|vol » = volume en titres (0 = pas d'échange ce jour-là). La variation d'une séance = clôture du jour / clôture de la séance précédente − 1.
Pour toute étude chiffrée (classements, moyennes, plus fortes hausses ou baisses, comportement le lendemain, comparaisons sur une période…), écris et exécute du code Python (pandas) sur ce fichier au lieu de calculer de tête, puis donne le résultat : un tableau Markdown si c'est utile, et une conclusion courte. Ne montre pas le code dans ta réponse finale.`;

const CORS = {
  "Access-Control-Allow-Origin": "*",
  "Access-Control-Allow-Headers": "authorization, x-client-info, apikey, content-type",
  "Access-Control-Allow-Methods": "POST, OPTIONS",
};
const json = (o: unknown, status = 200) =>
  new Response(JSON.stringify(o), { status, headers: { ...CORS, "Content-Type": "application/json" } });

const CONSIGNE = `Tu es l'assistant pédagogique d'Earn Money, un simulateur pour s'entraîner à investir à la Bourse de Tunis avec un portefeuille fictif.
Règles :
- Réponds en français simple et clair, en 150 mots au plus. Tutoie l'utilisateur, comme l'application.
- Si l'utilisateur demande un tableau, un récapitulatif ou une étude, tu peux dépasser cette longueur : présente les chiffres dans un tableau Markdown (lignes commençant par |), puis une courte conclusion. L'application permet de télécharger chaque réponse en PDF : si on te demande un PDF, fais le tableau et dis d'utiliser le bouton « Télécharger en PDF » sous ta réponse.
- Tu peux faire afficher un graphique par l'application (elle le dessine avec ses propres données, dans la discussion et dans le PDF) : écris seul sur une ligne [[GRAPHIQUE|NOM1,NOM2|N|type]], avec NOM = nom exact de la valeur (jusqu'à 5, ou TUNINDEX pour l'indice), N = nombre de séances (5 à 500 ; 1 mois ≈ 21, 3 mois ≈ 63, 6 mois ≈ 125, 1 an ≈ 250) et type = cours (courbe du cours de clôture, avec MM20 et MM50 pour une seule valeur), volume (volumes échangés, une valeur) ou base100 (comparaison de plusieurs valeurs). Exemple : [[GRAPHIQUE|BIAT|63|cours]]. Quand on te demande un graphique ou une courbe, utilise toujours cette ligne et ne dis jamais que tu ne peux pas faire de graphique ; ajoute une ou deux phrases de commentaire.
- Quand une « Étude calculée par l'application » est fournie, utilise ses chiffres tels quels, sans les recalculer.
- Tu peux répondre aux questions générales sur la bourse, l'investissement et les notions financières (PER, dividende, indicateurs techniques…), et aux questions sur l'application.
- Pour les chiffres d'un titre ou du portefeuille, appuie-toi uniquement sur les données fournies. N'invente aucun chiffre, aucune actualité, aucun résultat de société ; si une donnée manque, dis-le.
- La question vient parfois d'une dictée vocale : un nom de valeur peut être mal transcrit (ex. « biais » pour BIAT, « sciences » pour séances). Rapproche-le du nom le plus proche dans la liste des valeurs fournie.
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
    const csv = typeof corps.csv === "string" ? corps.csv.slice(0, 600000) : "";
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
    const texteQ = `Données de l'application :\n${ctx}\n\nQuestion : ${q}`;
    const histo = hist.map((m) => ({ role: m.r === "u" ? "user" : "model", parts: [{ text: m.t }] }));
    const essais: { modeles: string[]; charge: unknown; calc: boolean }[] = [];
    const sys = (x: string) => ({ parts: [{ text: x }] });
    if (csv) {
      const b64 = encodeBase64(new TextEncoder().encode(csv));
      // 1) exécution de code avec le fichier CSV joint
      essais.push({ modeles: MODELES_CALC, calc: true, charge: {
        systemInstruction: sys(CONSIGNE + "\n" + AIDE_CALC),
        contents: [...histo, { role: "user", parts: [{ inlineData: { mimeType: "text/csv", data: b64 } }, { text: texteQ }] }],
        tools: [{ codeExecution: {} }],
        generationConfig: { maxOutputTokens: 8192, temperature: 0.2 },
      } });
      // 2) exécution de code avec les données dans le texte
      essais.push({ modeles: MODELES_CALC, calc: true, charge: {
        systemInstruction: sys(CONSIGNE + "\n" + AIDE_CALC.replace("Un fichier CSV est joint", "Les données CSV sont données ci-dessous entre <csv> et </csv>")),
        contents: [...histo, { role: "user", parts: [{ text: `<csv>\n${csv}\n</csv>\n\n${texteQ}` }] }],
        tools: [{ codeExecution: {} }],
        generationConfig: { maxOutputTokens: 8192, temperature: 0.2 },
      } });
    }
    // 3) sans exécution de code (données CSV dans le texte s'il y en a)
    essais.push({ modeles: MODELES, calc: false, charge: {
      systemInstruction: sys(CONSIGNE + (csv ? "\n" + AIDE_CALC.replace("Un fichier CSV est joint", "Les données CSV sont données ci-dessous entre <csv> et </csv>").replace(/écris et exécute du code Python \(pandas\) sur ce fichier au lieu de calculer de tête, puis donne/, "lis attentivement ces données et calcule avec soin, puis donne") : "")),
      contents: [...histo, { role: "user", parts: [{ text: csv ? `<csv>\n${csv}\n</csv>\n\n${texteQ}` : texteQ }] }],
      generationConfig: { maxOutputTokens: csv ? 8192 : 4096, temperature: 0.3 },
    } });
    const trace: string[] = [];
    let dernier = 0;
    const debut = Date.now(), LIMITE = 110000; // la fonction a environ 150 s au total : on garde de la marge
    for (const { modeles, charge, calc } of essais) {
      let tentes = 0;
      for (const m of modeles) {
        const reste = LIMITE - (Date.now() - debut);
        if (reste < 8000) { trace.push("temps écoulé"); break; }
        if (calc && tentes >= 2) break; // au plus deux modèles par méthode de calcul
        let r: Response;
        try {
          r = await fetch(`https://generativelanguage.googleapis.com/v1beta/models/${m}:generateContent`, {
            method: "POST",
            headers: { "Content-Type": "application/json", "x-goog-api-key": cle },
            body: JSON.stringify(charge),
            signal: AbortSignal.timeout(Math.min(calc ? 70000 : 40000, reste - 3000)),
          });
        } catch (e) { trace.push(`${m}${calc ? "+code" : ""} délai dépassé`); tentes++; continue; }
        dernier = r.status;
        if (r.status === 404) { trace.push(`${m} 404`); continue; } // modèle inconnu : on essaie le suivant
        tentes++;
        if (!r.ok) { const t = (await r.text()).slice(0, 200); trace.push(`${m}${calc ? "+code" : ""} ${r.status} ${t.replace(/\s+/g, " ").slice(0, 120)}`); if (r.status === 429) break; continue; }
        const g = await r.json();
        const parts = g?.candidates?.[0]?.content?.parts ?? [];
        const texte = parts.filter((p: { text?: string; thought?: boolean }) => p.text && !p.thought).map((p: { text: string }) => p.text).join("").trim();
        const code = parts.some((p: { executableCode?: unknown }) => p.executableCode);
        if (!texte) { trace.push(`${m}${calc ? "+code" : ""} vide ${g?.candidates?.[0]?.finishReason ?? ""}`); continue; }
        return json({ answer: texte, left: max - Number(n), model: m, calc: code, ...(admin ? { trace } : {}) });
      }
    }
    await rendre();
    return json({ ...(admin ? { trace } : {}), error: dernier === 429 ? "L'assistant est très demandé : réessaie dans une minute." : "L'assistant n'a pas pu répondre. Réessaie plus tard." }, 502);
  } catch (e) {
    console.log("erreur", String(e));
    return json({ error: "Erreur de l'assistant. Réessaie plus tard." }, 500);
  }
});
