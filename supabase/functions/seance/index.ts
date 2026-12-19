// Reçoit les cours pris pendant la séance par le serveur (toutes les 5 minutes) et les range dans cours_seance.
// Protégée par un mot de passe partagé (secret SEANCE_KEY) que seul le serveur connaît.
import { createClient } from "https://esm.sh/@supabase/supabase-js@2";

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
  const sb = createClient(Deno.env.get("SUPABASE_URL")!, Deno.env.get("SUPABASE_SERVICE_ROLE_KEY")!);
  const { error } = await sb.from("cours_seance").insert({ jour: b.jour, rows });
  if (error) return new Response(error.message, { status: 500 });
  // on ne garde que 3 jours d'historique
  const limite = new Date(Date.now() - 3 * 864e5).toISOString().slice(0, 10);
  await sb.from("cours_seance").delete().lt("jour", limite);
  return new Response("ok");
});
