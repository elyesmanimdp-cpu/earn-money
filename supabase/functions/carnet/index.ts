// Reçoit le carnet d'ordres relevé sur Tunisie Valeurs pendant la séance et le range dans carnet_seance.
// Même mot de passe partagé que la fonction « seance » (secret SEANCE_KEY), que seul le relevé connaît.
// À déployer sans contrôle de jeton : supabase functions deploy carnet --no-verify-jwt
import { createClient } from "https://esm.sh/@supabase/supabase-js@2";

const GARDER_JOURS = 90; // durée de conservation : 90 jours (choix d'Elyes, 24/12/2026)

Deno.serve(async (req) => {
  if (req.method !== "POST") return new Response("POST seulement", { status: 405 });
  const cle = Deno.env.get("SEANCE_KEY");
  if (!cle || req.headers.get("x-seance-key") !== cle) return new Response("Refusé", { status: 401 });
  let b: any;
  try { b = await req.json(); } catch { return new Response("JSON illisible", { status: 400 }); }
  const sb = createClient(Deno.env.get("SUPABASE_URL")!, Deno.env.get("SUPABASE_SERVICE_ROLE_KEY")!);
  // signal d'état du serveur (sans relevé) : « ok » = page vivante, « deconnecte » = session Tunisie Valeurs perdue
  const signal = async (etat: string) => {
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
  return new Response("ok");
});
