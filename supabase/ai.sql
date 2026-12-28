-- Assistant IA (Gemini) : compteur de questions par jour et par utilisateur.
-- Seule la fonction « assistant » (clé de service) y accède.
create table if not exists public.ai_usage(
  user_id uuid not null,
  day date not null,
  n int not null default 0,
  primary key (user_id, day)
);
alter table public.ai_usage enable row level security;

-- Ajoute 1 au compteur du jour si la limite n'est pas atteinte ; renvoie le nouveau total, ou -1 si la limite est atteinte.
create or replace function public.ai_use(p_user uuid, p_day date, p_max int)
returns int language plpgsql security definer set search_path = public as $$
declare v int;
begin
  insert into ai_usage(user_id, day, n) values (p_user, p_day, 1)
  on conflict (user_id, day) do update set n = ai_usage.n + 1 where ai_usage.n < p_max
  returning n into v;
  return coalesce(v, -1);
end $$;

-- Rend la question si l'IA n'a pas pu répondre.
create or replace function public.ai_refund(p_user uuid, p_day date)
returns void language sql security definer set search_path = public as $$
  update ai_usage set n = greatest(n - 1, 0) where user_id = p_user and day = p_day;
$$;

revoke execute on function public.ai_use(uuid, date, int) from public, anon, authenticated;
revoke execute on function public.ai_refund(uuid, date) from public, anon, authenticated;

grant select, insert, update on public.ai_usage to service_role;
grant execute on function public.ai_use(uuid, date, int) to service_role;
grant execute on function public.ai_refund(uuid, date) to service_role;
notify pgrst, 'reload schema';

-- Historique des discussions avec l'assistant, partagé entre les appareils de l'utilisateur (chacun ne voit que le sien).
create table if not exists public.ai_chats(
  user_id uuid primary key default auth.uid() references auth.users(id) on delete cascade,
  convs jsonb not null default '[]'::jsonb,
  updated_at timestamptz not null default now()
);
alter table public.ai_chats enable row level security;
drop policy if exists ai_chats_own on public.ai_chats;
create policy ai_chats_own on public.ai_chats for all to authenticated
  using (user_id = auth.uid()) with check (user_id = auth.uid());
grant select, insert, update, delete on public.ai_chats to authenticated;
notify pgrst, 'reload schema';

-- L'administrateur peut lire les échanges (les clients en sont prévenus dans la fenêtre de l'assistant).
drop policy if exists ai_chats_admin_read on public.ai_chats;
create policy ai_chats_admin_read on public.ai_chats for select to authenticated using (public.is_admin());
notify pgrst, 'reload schema';

-- Nouvelles inscriptions : abonnement Pro d'essai pendant 14 jours (avant : 30 jours, et Standard au tout début).
-- « panier » (panier d'investissement) : seul l'administrateur peut l'activer.
-- Empreintes (md5, illisibles) de l'e-mail et du téléphone des comptes supprimés : une réinscription n'a pas de nouvel essai gratuit.
create table if not exists public.deleted_ids (h text primary key, kind text not null, created_at timestamptz not null default now());
alter table public.deleted_ids enable row level security;
revoke all on public.deleted_ids from anon, authenticated;
create or replace function public.em_empreinte(v text) returns text language sql immutable as $$ select md5('earnmoney:' || lower(trim(v))) $$;
-- lu par le déclencheur d'inscription (qui tourne avec les droits du nouvel inscrit) : fonction à droits élevés, ne renvoie que vrai/faux
create or replace function public.deja_supprime(p_email text, p_phone text) returns boolean language sql stable security definer set search_path = public as $$
  select exists (select 1 from public.deleted_ids z where z.h = public.em_empreinte(p_email)
                 or (coalesce(p_phone, '') <> '' and z.h = public.em_empreinte(p_phone))) $$;
revoke all on function public.deja_supprime(text, text) from public, anon;
grant execute on function public.deja_supprime(text, text) to authenticated;
create or replace function public.protect_account() returns trigger language plpgsql as $function$
begin
  new.updated_at := now();
  -- l'administrateur, et la détection d'essai déjà utilisé (fonction enregistrer_appareil), peuvent tout modifier
  if public.is_admin() or coalesce(current_setting('em.interne', true), '') = '1' then
    return new;
  end if;
  if tg_op = 'INSERT' then
    new.data := (new.data - 'blocked' - 'role' - 'expires' - 'plan' - 'panier' - 'essaiRefuse' - 'motifRefus' - 'enAttente')
      || jsonb_build_object('role', 'client', 'plan', 'pro', 'trialPro', true,
           'expires', to_char((now() + interval '14 days') at time zone 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.MS"Z"'));
    -- e-mail ou téléphone d'un compte déjà supprimé : pas de nouvel essai gratuit
    if public.deja_supprime(new.email, new.data->>'phone') then
      new.data := new.data || jsonb_build_object('plan', 'standard', 'trialPro', false, 'essaiRefuse', true,
           'motifRefus', 'compte supprimé auparavant avec le même e-mail ou téléphone',
           'expires', to_char((now() - interval '1 minute') at time zone 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.MS"Z"'));
    end if;
    -- même numéro de téléphone qu'un autre compte : l'essai gratuit est déjà consommé, pas de nouveaux 14 jours
    if coalesce(new.data->>'phone', '') <> '' and exists (
         select 1 from public.accounts x
          where x.email <> new.email and x.data->>'phone' = new.data->>'phone' and coalesce(x.data->>'role', '') <> 'admin') then
      new.data := new.data || jsonb_build_object('plan', 'standard', 'trialPro', false, 'essaiRefuse', true,
           'motifRefus', 'même numéro de téléphone',
           'blocked', exists (select 1 from public.accounts x where x.email <> new.email and x.data->>'phone' = new.data->>'phone'
                               and coalesce(x.data->>'role', '') <> 'admin' and x.data->>'blocked' = 'true'),
           'expires', to_char((now() - interval '1 minute') at time zone 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.MS"Z"'));
      begin
        perform public.alerte_ntfy('Earn Money : essai gratuit refuse', 'Un nouveau compte s''est vu refuser l''essai gratuit (meme numero de telephone qu''un compte plus ancien). Voir sa fiche dans l''espace administrateur.');
      exception when others then null;
      end;
    end if;
  else
    new.email := old.email;
    new.user_id := old.user_id;
    new.data := (new.data - 'blocked' - 'role' - 'expires' - 'plan' - 'panier' - 'essaiRefuse' - 'motifRefus' - 'enAttente')
      || jsonb_strip_nulls(jsonb_build_object('blocked', old.data->'blocked', 'role', old.data->'role', 'expires', old.data->'expires', 'plan', old.data->'plan', 'panier', old.data->'panier',
           'essaiRefuse', old.data->'essaiRefuse', 'motifRefus', old.data->'motifRefus', 'enAttente', old.data->'enAttente'));
  end if;
  return new;
end $function$;

-- Réglages communs de l'application (ex. pondération du score choisie par l'administrateur, page Scénarios).
-- Lisibles par tous (aucune donnée personnelle), modifiables seulement par l'administrateur.
create table if not exists public.settings (
  key text primary key,
  value jsonb not null,
  updated_at timestamptz not null default now()
);
alter table public.settings enable row level security;
drop policy if exists settings_read on public.settings;
create policy settings_read on public.settings for select to anon, authenticated using (true);
drop policy if exists settings_admin_write on public.settings;
create policy settings_admin_write on public.settings for all to authenticated using (public.is_admin()) with check (public.is_admin());
grant select on public.settings to anon, authenticated;
grant insert, update, delete on public.settings to authenticated;
notify pgrst, 'reload schema';

-- L'administrateur modifie la fiche d'un client par clés ciblées (accès, abonnement, panier, capital, liquidités),
-- sans réécrire tout le compte : un ordre passé par le client au même moment n'est plus écrasé.
create or replace function public.admin_patch(p_email text, p_set jsonb, p_drop text[] default '{}', p_cash_delta numeric default 0)
returns jsonb language plpgsql security definer set search_path = public as $function$
declare r jsonb;
begin
  if not public.is_admin() then
    raise exception 'réservé à l''administrateur';
  end if;
  update public.accounts
     set data = (coalesce(data, '{}'::jsonb) - coalesce(p_drop, '{}'::text[])) || coalesce(p_set, '{}'::jsonb)
       || case when coalesce(p_cash_delta, 0) <> 0
               then jsonb_build_object('cash', round(coalesce((data->>'cash')::numeric, 0) + p_cash_delta, 3))
               else '{}'::jsonb end
   where lower(email) = lower(p_email)
  returning data into r;
  return r;
end $function$;
revoke all on function public.admin_patch(text, jsonb, text[], numeric) from public, anon;
grant execute on function public.admin_patch(text, jsonb, text[], numeric) to authenticated;
notify pgrst, 'reload schema';

-- Suppression définitive d'un compte client par l'administrateur : fiche, échanges IA, compteur IA et accès (connexion).
-- Un compte administrateur ne peut pas être supprimé ainsi.
create or replace function public.admin_delete_account(p_email text)
returns boolean language plpgsql security definer set search_path = public, auth as $function$
declare uid uuid; d jsonb;
begin
  if not public.is_admin() then
    raise exception 'réservé à l''administrateur';
  end if;
  select user_id, data into uid, d from public.accounts where lower(email) = lower(p_email);
  if coalesce(d->>'role', '') = 'admin' then
    raise exception 'un compte administrateur ne peut pas être supprimé';
  end if;
  if uid is null then
    select id into uid from auth.users where lower(email) = lower(p_email);
  end if;
  insert into public.deleted_ids(h, kind) values (public.em_empreinte(p_email), 'email') on conflict do nothing;
  if coalesce(d->>'phone', '') <> '' then
    insert into public.deleted_ids(h, kind) values (public.em_empreinte(d->>'phone'), 'phone') on conflict do nothing;
  end if;
  if uid is not null then
    delete from public.ai_usage where user_id = uid;
    delete from public.ai_chats where user_id = uid;
  end if;
  delete from public.accounts where lower(email) = lower(p_email);
  if uid is not null then
    delete from auth.users where id = uid;
  end if;
  return true;
end $function$;
revoke all on function public.admin_delete_account(text) from public, anon;
grant execute on function public.admin_delete_account(text) to authenticated;
notify pgrst, 'reload schema';

-- La clé secrète du serveur (service_role) doit pouvoir modifier les comptes : jeton de désabonnement et date de relance.
grant select, update on public.accounts to service_role;


-- Notifications sur le téléphone (Web Push, aussi dans l'appli Android).
-- push_subs : un abonnement par appareil ; le client n'écrit et ne lit que les siens.
create table if not exists public.push_subs (
  endpoint text primary key,
  user_id uuid not null default auth.uid() references auth.users(id) on delete cascade,
  p256dh text not null,
  auth text not null,
  ua text,
  created_at timestamptz not null default now()
);
alter table public.push_subs enable row level security;
drop policy if exists push_subs_own on public.push_subs;
create policy push_subs_own on public.push_subs for all to authenticated
  using (user_id = auth.uid()) with check (user_id = auth.uid());
grant select, insert, update, delete on public.push_subs to authenticated;
grant select, insert, update, delete on public.push_subs to service_role;

-- push_cles : clé privée d'envoi (VAPID), créée par le serveur ; aucune règle d'accès = lisible seulement par la clé secrète du serveur.
create table if not exists public.push_cles (id int primary key default 1, prive text not null, public text not null, created_at timestamptz not null default now());
alter table public.push_cles enable row level security;
grant select, insert on public.push_cles to service_role;

-- push_log : une notification d'un type donné n'est envoyée qu'une fois par client et par référence (ex. date de fin d'abonnement).
create table if not exists public.push_log (email text not null, kind text not null, ref text not null, t timestamptz not null default now(), primary key (email, kind, ref));
alter table public.push_log enable row level security;
grant select, insert, delete on public.push_log to service_role;
grant select, insert, update on public.settings to service_role;
notify pgrst, 'reload schema';
