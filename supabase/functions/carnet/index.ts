// Reçoit le carnet d'ordres relevé sur Tunisie Valeurs pendant la séance et le range dans carnet_seance.
// Même mot de passe partagé que la fonction « seance » (secret SEANCE_KEY), que seul le relevé connaît.
// À déployer sans contrôle de jeton : supabase functions deploy carnet --no-verify-jwt
import { createClient } from "https://esm.sh/@supabase/supabase-js@2";

const GARDER_JOURS = 30; // durée de conservation : à confirmer après la capture « Database size »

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
  const maj = typeof b.maj === "string" ? b.maj.slice(0, 20) : null;
  const sb = createClient(Deno.env.get("SUPABASE_URL")!, Deno.env.get("SUPABASE_SERVICE_ROLE_KEY")!);
  const { error } = await sb.from("carnet_seance").insert({ jour: b.jour, maj, rows });
  if (error) return new Response(error.message, { status: 500 });
  const limite = new Date(Date.now() - GARDER_JOURS * 864e5).toISOString().slice(0, 10);
  await sb.from("carnet_seance").delete().lt("jour", limite);
  return new Response("ok");
});
