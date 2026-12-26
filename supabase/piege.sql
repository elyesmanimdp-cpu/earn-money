-- Piège « Complète ta fiche » : pour un compte récent qui ressemble à un compte bloqué ou échu (celui que enregistrer_appareil
-- aurait mis « en attente »), on le laisse entrer mais il ne voit qu'un écran de fiche : adresse vide, téléphone pré-rempli avec
-- le numéro de l'autre compte suivi d'un zéro. S'il enlève le zéro, c'est le numéro de l'autre compte : compte bloqué.
-- S'il met un autre numéro : « test validé, pas de suspicion », le compte reste actif. Tout est gardé dans la table pieges.
-- Fichier indépendant : si ce fichier n'est pas installé, l'ancien comportement (mise en attente) continue de fonctionner.
create table if not exists public.pieges(
  id bigint generated always as identity primary key,
  t timestamptz not null default now(),
  user_id uuid not null unique,
  email text,
  tel_inscription text,        -- numéro saisi à l'inscription (gardé en mémoire)
  adresse_inscription text,    -- adresse saisie à l'inscription (effacée à l'écran)
  autre_email text,            -- compte bloqué ou échu auquel il ressemble
  tel_suspect text,            -- numéro de ce compte
  resultat text not null default 'en cours',   -- en cours | piégé | test validé
  tel_saisi text, adresse_saisie text, ville_saisie text, t_fin timestamptz
);
alter table public.pieges enable row level security;
drop policy if exists pieges_lecture on public.pieges;
create policy pieges_lecture on public.pieges for select to authenticated using (public.is_admin());
revoke all on public.pieges from anon, authenticated;
grant select on public.pieges to authenticated;

-- Appelée par le client juste après enregistrer_appareil quand celle-ci a mis le compte en attente.
create or replace function public.piege_fiche() returns jsonb
language plpgsql security definer set search_path = public as $function$
declare u uuid := auth.uid(); acc jsonb; v_em text; o record;
begin
  if u is null or public.is_admin() then return '{}'::jsonb; end if;
  select data, lower(email) into acc, v_em from public.accounts where user_id = u;
  if acc is null then return '{}'::jsonb; end if;
  if exists (select 1 from public.pieges where user_id = u) then
    -- test déjà validé avant la création du compte : si la détection d'appareil l'a quand même mis en attente, on rétablit son essai
    if exists (select 1 from public.pieges where user_id = u and resultat = 'test validé') and coalesce(acc->>'enAttente', '') = 'true' then
      perform set_config('em.interne', '1', true);
      update public.accounts set data = (data - 'enAttente') || jsonb_build_object('plan', 'pro', 'trialPro', true, 'alerteRess', 'true',
             'expires', to_char(((acc->>'createdAt')::timestamptz + interval '14 days') at time zone 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.MS"Z"'))
       where user_id = u;
      perform set_config('em.interne', '0', true);
    end if;
    return jsonb_build_object('piege', exists (select 1 from public.pieges where user_id = u and resultat = 'en cours'));
  end if;
  if coalesce(acc->>'enAttente', '') <> 'true' or coalesce(acc->>'blocked', '') = 'true' then return '{}'::jsonb; end if;
  -- compte bloqué ou échu qui lui ressemble le plus (mêmes indices que enregistrer_appareil), avec un numéro à 8 chiffres
  with sig as (
    select b.email as e, 50 as pts from appareils a join appareils b on exists (select 1 from accounts xx where xx.user_id = b.user_id) and b.vid = a.vid and b.user_id <> a.user_id where a.user_id = u
    union all
    select b.email, 20 from appareils a join appareils b on exists (select 1 from accounts xx where xx.user_id = b.user_id) and b.empreinte = a.empreinte and b.user_id <> a.user_id
     where a.user_id = u and coalesce(a.empreinte, '') <> ''
    union all
    select b.email, 15 from appareils a join appareils b on exists (select 1 from accounts xx where xx.user_id = b.user_id) and b.ip = a.ip and b.user_id <> a.user_id
     where a.user_id = u and coalesce(a.ip, '') <> ''
    union all
    select lower(c.email), 40 from accounts a join accounts c on c.data->>'phone' = a.data->>'phone' and c.user_id <> a.user_id
     where a.user_id = u and coalesce(a.data->>'phone', '') <> ''
  ), uniq as (select distinct e, pts from sig), tot as (select e, least(100, sum(pts)) as sc from uniq group by e)
  select x.email, x.data->>'phone' as phone into o
    from tot t join public.accounts x on lower(x.email) = t.e
   where t.sc >= 30 and coalesce(x.data->>'role', '') <> 'admin'
     and (x.data->>'blocked' = 'true' or (x.data->>'expires')::timestamptz < now())
     and coalesce(x.data->>'phone', '') ~ '^[0-9]{8}$'
   order by t.sc desc limit 1;
  if o.email is null then return '{}'::jsonb; end if;
  insert into public.pieges(user_id, email, tel_inscription, adresse_inscription, autre_email, tel_suspect)
  values (u, v_em, acc->>'phone', acc->>'address', lower(o.email), o.phone);
  -- le compte reste actif (essai Pro rétabli jusqu'à la fin des 14 jours) : le client est seulement enfermé sur l'écran de fiche
  perform set_config('em.interne', '1', true);
  update public.accounts set data = (data - 'enAttente') || jsonb_build_object('plan', 'pro', 'trialPro', true, 'alerteRess', 'true',
         'expires', to_char(((acc->>'createdAt')::timestamptz + interval '14 days') at time zone 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.MS"Z"'))
   where user_id = u;
  perform set_config('em.interne', '0', true);
  begin
    perform public.alerte_ntfy('Earn Money : piege tendu', 'Un compte recent ressemble a un compte bloque ou echu. Il doit completer sa fiche. Resultat dans sa fiche, espace administrateur.');
  exception when others then null;
  end;
  return jsonb_build_object('piege', true);
end $function$;
revoke all on function public.piege_fiche() from public, anon;
grant execute on function public.piege_fiche() to authenticated;

-- AVANT la création du compte (juste après le clic sur le lien de l'e-mail, avant le choix du mot de passe) : même piège.
-- L'appareil du client vient d'être enregistré (enregistrer_appareil le fait même sans compte). Le téléphone vient des données d'inscription.
create or replace function public.piege_pre_compte() returns jsonb
language plpgsql security definer set search_path = public as $function$
declare u uuid := auth.uid(); v_em text; meta jsonb; v_ph text; o record; p record;
begin
  if u is null or public.is_admin() then return '{}'::jsonb; end if;
  if exists (select 1 from public.accounts where user_id = u) then return '{}'::jsonb; end if;
  select lower(email), raw_user_meta_data into v_em, meta from auth.users where id = u;
  if v_em is null or coalesce(meta->>'needPass', '') <> 'true' then return '{}'::jsonb; end if;
  select * into p from public.pieges where user_id = u;
  if found then
    if p.resultat = 'piégé' then return jsonb_build_object('bloque', true); end if;
    if p.resultat = 'en cours' then return jsonb_build_object('piege', true); end if;
    return '{}'::jsonb;
  end if;
  v_ph := regexp_replace(coalesce(meta->>'phone', ''), '[^0-9]', '', 'g');
  with sig as (
    select b.email as e, 50 as pts from appareils a join appareils b on exists (select 1 from accounts xx where xx.user_id = b.user_id) and b.vid = a.vid and b.user_id <> a.user_id where a.user_id = u
    union all
    select b.email, 20 from appareils a join appareils b on exists (select 1 from accounts xx where xx.user_id = b.user_id) and b.empreinte = a.empreinte and b.user_id <> a.user_id
     where a.user_id = u and coalesce(a.empreinte, '') <> ''
    union all
    select b.email, 15 from appareils a join appareils b on exists (select 1 from accounts xx where xx.user_id = b.user_id) and b.ip = a.ip and b.user_id <> a.user_id
     where a.user_id = u and coalesce(a.ip, '') <> ''
    union all
    select lower(c.email), 40 from accounts c where v_ph ~ '^[0-9]{8}$' and c.data->>'phone' = v_ph
  ), uniq as (select distinct e, pts from sig), tot as (select e, least(100, sum(pts)) as sc from uniq group by e)
  select x.email, x.data->>'phone' as phone into o
    from tot t join public.accounts x on lower(x.email) = t.e
   where t.sc >= 30 and coalesce(x.data->>'role', '') <> 'admin'
     and (x.data->>'blocked' = 'true' or (x.data->>'expires')::timestamptz < now())
     and coalesce(x.data->>'phone', '') ~ '^[0-9]{8}$'
   order by t.sc desc limit 1;
  if o.email is null then return '{}'::jsonb; end if;
  insert into public.pieges(user_id, email, tel_inscription, adresse_inscription, autre_email, tel_suspect)
  values (u, v_em, v_ph, meta->>'address', lower(o.email), o.phone);
  begin
    perform public.alerte_ntfy('Earn Money : piege tendu', 'Une inscription ressemble a un compte bloque ou echu. Elle doit completer sa fiche avant de choisir son mot de passe. Resultat dans la fiche, espace administrateur.');
  exception when others then null;
  end;
  return jsonb_build_object('piege', true);
end $function$;
revoke all on function public.piege_pre_compte() from public, anon;
grant execute on function public.piege_pre_compte() to authenticated;

-- Une fois la fiche du piégé créée par le site (pour qu'elle figure dans la liste des comptes bloqués), on la bloque.
create or replace function public.bloquer_piege() returns jsonb
language plpgsql security definer set search_path = public as $function$
declare u uuid := auth.uid();
begin
  if u is null or not exists (select 1 from public.pieges where user_id = u and resultat = 'piégé') then return jsonb_build_object('ok', false); end if;
  perform set_config('em.interne', '1', true);
  update public.accounts set data = data || jsonb_build_object('plan', 'standard', 'trialPro', false, 'essaiRefuse', true, 'blocked', true,
         'motifRefus', 'même numéro qu''un compte bloqué ou échu (test de la fiche)',
         'expires', to_char((now() - interval '1 minute') at time zone 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.MS"Z"'))
   where user_id = u;
  perform set_config('em.interne', '0', true);
  return jsonb_build_object('ok', true);
end $function$;
revoke all on function public.bloquer_piege() from public, anon;
grant execute on function public.bloquer_piege() to authenticated;

-- Ce que l'écran de fiche affiche : téléphone pré-rempli (numéro de l'autre compte + 0).
create or replace function public.fiche_a_valider() returns jsonb
language plpgsql security definer set search_path = public as $function$
declare u uuid := auth.uid(); p record;
begin
  if u is null then return jsonb_build_object('actif', false); end if;
  select * into p from public.pieges where user_id = u and resultat = 'en cours';
  if not found then return jsonb_build_object('actif', false); end if;
  return jsonb_build_object('actif', true, 'tel', p.tel_suspect || '0');
end $function$;
revoke all on function public.fiche_a_valider() from public, anon;
grant execute on function public.fiche_a_valider() to authenticated;

-- Le client valide sa fiche. Renvoie ok, ou une erreur à afficher, ou bloque=true si c'était le numéro de l'autre compte.
create or replace function public.valider_fiche(p_phone text, p_adresse text, p_ville text) returns jsonb
language plpgsql security definer set search_path = public as $function$
declare u uuid := auth.uid(); p record; v_cpt boolean; d text := regexp_replace(coalesce(p_phone, ''), '[^0-9]', '', 'g');
        v_ad text := left(btrim(coalesce(p_adresse, '')), 200); v_vi text := left(btrim(coalesce(p_ville, '')), 80);
begin
  if u is null then return jsonb_build_object('ok', false, 'erreur', 'connexion'); end if;
  select * into p from public.pieges where user_id = u and resultat = 'en cours';
  if not found then return jsonb_build_object('ok', true); end if;
  if length(d) > 8 then return jsonb_build_object('ok', false, 'erreur', 'trop'); end if;
  if length(d) < 8 then return jsonb_build_object('ok', false, 'erreur', 'court'); end if;
  if v_ad = '' or v_vi = '' then return jsonb_build_object('ok', false, 'erreur', 'incomplet'); end if;
  if d = p.tel_suspect then
    v_cpt := exists (select 1 from public.accounts where user_id = u);
    if v_cpt then
      perform set_config('em.interne', '1', true);
      update public.accounts set data = data || jsonb_build_object('plan', 'standard', 'trialPro', false, 'essaiRefuse', true, 'blocked', true,
             'motifRefus', 'même numéro qu''un compte bloqué ou échu (test de la fiche)',
             'expires', to_char((now() - interval '1 minute') at time zone 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.MS"Z"'))
       where user_id = u;
      perform set_config('em.interne', '0', true);
    end if;
    update public.pieges set resultat = 'piégé', tel_saisi = d, adresse_saisie = v_ad, ville_saisie = v_vi, t_fin = now() where user_id = u;
    begin
      perform public.alerte_ntfy('Earn Money : piege reussi', 'Un compte a ete bloque : il a garde le numero d''un compte bloque ou echu. Voir sa fiche dans l''espace administrateur.');
    exception when others then null;
    end;
    return jsonb_build_object('ok', true, 'bloque', true, 'creer', not v_cpt);
  end if;
  perform set_config('em.interne', '1', true);
  update public.accounts set data = data || jsonb_build_object('phone', d, 'address', v_ad, 'city', v_vi, 'testFiche', 'validé') where user_id = u;
  perform set_config('em.interne', '0', true);
  -- pas encore de compte : on met à jour les données d'inscription pour que la fiche soit créée avec ces valeurs
  update auth.users set raw_user_meta_data = coalesce(raw_user_meta_data, '{}'::jsonb) || jsonb_build_object('phone', d, 'address', v_ad, 'city', v_vi) where id = u;
  update public.pieges set resultat = 'test validé', tel_saisi = d, adresse_saisie = v_ad, ville_saisie = v_vi, t_fin = now() where user_id = u;
  return jsonb_build_object('ok', true);
end $function$;
revoke all on function public.valider_fiche(text, text, text) from public, anon;
grant execute on function public.valider_fiche(text, text, text) to authenticated;
notify pgrst, 'reload schema';
