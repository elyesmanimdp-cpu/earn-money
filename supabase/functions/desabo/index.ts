// Désabonnement en un clic des e-mails de relance : lien « Ne plus recevoir ces messages » du mail.
// Fonction publique : le lien contient un jeton secret propre au client (champ relanceToken de son compte).
// Elle pose relanceStop = true dans le compte, puis renvoie vers earnmoney.tn (qui affiche la confirmation).
import { createClient } from "https://esm.sh/@supabase/supabase-js@2";

const SITE = "https://earnmoney.tn/";
const vers = (etat: string) => new Response(null, { status: 302, headers: { Location: SITE + "?desabo=" + etat } });

Deno.serve(async (req) => {
  const jeton = new URL(req.url).searchParams.get("t") || "";
  if (!/^[A-Za-z0-9_-]{20,64}$/.test(jeton)) return vers("erreur");
  // un clic de prévisualisation d'un logiciel de messagerie (HEAD) ne doit rien changer
  if (req.method === "HEAD") return new Response(null, { status: 200 });
  const sb = createClient(Deno.env.get("SUPABASE_URL")!, Deno.env.get("SUPABASE_SERVICE_ROLE_KEY")!);
  const r = await sb.from("accounts").select("email,data").eq("data->>relanceToken", jeton).limit(1);
  if (r.error || !r.data || !r.data.length) return vers("erreur");
  const { email, data } = r.data[0] as { email: string; data: Record<string, unknown> };
  if (!data.relanceStop) {
    const u = await sb.from("accounts").update({ data: { ...data, relanceStop: true, relanceStopAt: new Date().toISOString() } }).eq("email", email);
    if (u.error) return vers("erreur");
  }
  return vers("ok");
});
