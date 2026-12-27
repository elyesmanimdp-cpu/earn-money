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
  -- test déjà passé au moment de « Créer mon compte » : on rétablit son essai, on ne le piège pas une deuxième fois
  if exists (select 1 from auth.users where id = u and coalesce(raw_user_meta_data->>'piegeOk', '') = 'true') then
    perform set_config('em.interne', '1', true);
    update public.accounts set data = (data - 'enAttente') || jsonb_build_object('plan', 'pro', 'trialPro', true, 'alerteRess', 'true',
           'expires', to_char(((acc->>'createdAt')::timestamptz + interval '14 days') at time zone 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.MS"Z"'))
     where user_id = u;
    perform set_config('em.interne', '0', true);
    return '{}'::jsonb;
  end if;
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
  if coalesce(meta->>'piegeOk', '') = 'true' then return '{}'::jsonb; end if;   -- test déjà passé au moment de « Créer mon compte »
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

-- AU CLIC SUR « Créer mon compte » (avant même l'e-mail de validation) : même piège, sans compte ni session.
-- Indices : ticket du navigateur (50), numéro de téléphone (40), empreinte (20), adresse IP (15) ; piège à partir de 30,
-- seulement si le compte ressemblant est bloqué ou échu et a un numéro à 8 chiffres.
create or replace function public._piege_suspect(p_phone text, p_vid text, p_emp text, p_ip text)
returns table(o_email text, o_phone text)
language plpgsql security definer set search_path = public as $function$
begin
  return query
  with sig as (
    select lower(a.email) as e, 50 as pts from public.appareils a where length(coalesce(p_vid, '')) >= 8 and a.vid = p_vid
    union all
    select lower(a.email), 20 from public.appareils a where coalesce(p_emp, '') <> '' and a.empreinte = p_emp
    union all
    select lower(a.email), 15 from public.appareils a where coalesce(p_ip, '') <> '' and a.ip = p_ip
    union all
    select lower(c.email), 40 from public.accounts c where coalesce(p_phone, '') ~ '^[0-9]{8}$' and c.data->>'phone' = p_phone
  ), uniq as (select distinct e, pts from sig), tot as (select e, least(100, sum(pts)) as sc from uniq group by e)
  select x.email::text, (x.data->>'phone')::text
    from tot t join public.accounts x on lower(x.email) = t.e
   where t.sc >= 30 and coalesce(x.data->>'role', '') <> 'admin'
     and (x.data->>'blocked' = 'true' or (x.data->>'expires')::timestamptz < now())
     and coalesce(x.data->>'phone', '') ~ '^[0-9]{8}$'
   order by t.sc desc limit 1;
end $function$;
revoke all on function public._piege_suspect(text, text, text, text) from public, anon, authenticated;

create or replace function public.piege_inscription(p_email text, p_phone text, p_vid text, p_emp text) returns jsonb
language plpgsql security definer set search_path = public as $function$
declare h json; v_ip text; o record;
begin
  if coalesce(p_phone, '') !~ '^[0-9]{8}$' or length(coalesce(p_vid, '')) not between 8 and 40 then return '{}'::jsonb; end if;
  begin h := current_setting('request.headers', true)::json; exception when others then h := null; end;
  v_ip := nullif(btrim(split_part(coalesce(h->>'x-forwarded-for', ''), ',', 1)), '');
  select * into o from public._piege_suspect(p_phone, p_vid, left(p_emp, 64), v_ip);
  if not found then return '{}'::jsonb; end if;
  return jsonb_build_object('piege', true, 'tel', o.o_phone || '0');
end $function$;
revoke all on function public.piege_inscription(text, text, text, text) from public;
grant execute on function public.piege_inscription(text, text, text, text) to anon, authenticated;

create or replace function public.valider_piege_inscription(p_email text, p_phone_ins text, p_vid text, p_emp text, p_phone text, p_adresse text, p_ville text) returns jsonb
language plpgsql security definer set search_path = public as $function$
declare h json; v_ip text; o record; d text := regexp_replace(coalesce(p_phone, ''), '[^0-9]', '', 'g');
        v_ad text := left(btrim(coalesce(p_adresse, '')), 200); v_vi text := left(btrim(coalesce(p_ville, '')), 80);
        v_mail text := left(lower(btrim(coalesce(p_email, ''))), 120);
begin
  if length(d) > 8 then return jsonb_build_object('ok', false, 'erreur', 'trop'); end if;
  if length(d) < 8 then return jsonb_build_object('ok', false, 'erreur', 'court'); end if;
  if v_ad = '' or v_vi = '' then return jsonb_build_object('ok', false, 'erreur', 'incomplet'); end if;
  if coalesce(p_phone_ins, '') !~ '^[0-9]{8}$' or length(coalesce(p_vid, '')) not between 8 and 40 then return jsonb_build_object('ok', true); end if;
  begin h := current_setting('request.headers', true)::json; exception when others then h := null; end;
  v_ip := nullif(btrim(split_part(coalesce(h->>'x-forwarded-for', ''), ',', 1)), '');
  select * into o from public._piege_suspect(p_phone_ins, p_vid, left(p_emp, 64), v_ip);
  if not found then return jsonb_build_object('ok', true); end if;
  -- on retient les numéros saisis (sauf celui du compte d'origine) : réutilisés avec un autre e-mail, ils seront refusés
  insert into public.numeros_vus(phone, email) select x, v_mail from unnest(array[p_phone_ins, d]) as x
   where x ~ '^[0-9]{8}$' and x <> o.o_phone and v_mail <> '' on conflict do nothing;
  if d = o.o_phone then
    insert into public.tentatives(email, phone, vid, ip, motif)
    values (v_mail, o.o_phone, p_vid, left(v_ip, 64), left('piège : a gardé le numéro d''un compte bloqué ou échu (téléphone saisi d''abord : ' || p_phone_ins || ')', 200));
    begin
      perform public.alerte_ntfy('Earn Money : piege reussi', 'Une inscription a ete refusee : elle a garde le numero d''un compte bloque ou echu. Voir la fiche du compte d''origine dans l''espace administrateur.');
    exception when others then null;
    end;
    return jsonb_build_object('ok', true, 'bloque', true);
  end if;
  insert into public.tentatives(email, phone, vid, ip, motif)
  values (v_mail, o.o_phone, p_vid, left(v_ip, 64), left('piège : test validé, pas de suspicion (téléphone saisi d''abord : ' || p_phone_ins || ', puis : ' || d || ')', 200));
  return jsonb_build_object('ok', true);
end $function$;
revoke all on function public.valider_piege_inscription(text, text, text, text, text, text, text) from public;
grant execute on function public.valider_piege_inscription(text, text, text, text, text, text, text) to anon, authenticated;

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
  -- on retient le numéro de l'inscription et celui saisi ici (sauf celui du compte d'origine) avec l'e-mail : un autre e-mail avec l'un de ces numéros sera refusé
  insert into public.numeros_vus(phone, email)
  select x, lower(btrim(em)) from unnest(array[p.tel_inscription, d]) as x, (select email as em from auth.users where id = u) m
   where x ~ '^[0-9]{8}$' and x is distinct from p.tel_suspect and coalesce(em, '') <> '' on conflict do nothing;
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
    -- aucun compte n'est créé : la tentative (nouvel e-mail et numéro d'inscription) est gardée dans la fiche du compte d'origine
    begin
      insert into public.tentatives(email, phone, vid, ip, motif)
      values ((select left(lower(email), 120) from auth.users where id = u), p.tel_suspect,
              (select vid from public.appareils where user_id = u order by derniere desc limit 1),
              (select ip from public.appareils where user_id = u order by derniere desc limit 1),
              left('piège : a gardé le numéro d''un compte bloqué ou échu (numéro tapé à l''inscription : ' || coalesce(p.tel_inscription, '?') || ')', 200));
    exception when others then null;
    end;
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

-- Reprise des numéros déjà saisis avant la mise en place de la mémoire des numéros (anciens tests du piège).
-- Rejouable sans risque : « on conflict do nothing ».
insert into public.numeros_vus(phone, email)
select p.num, lower(btrim(p.email))
  from (
    select email, tel_inscription as num, tel_suspect from public.pieges
    union all
    select email, tel_saisi, tel_suspect from public.pieges
  ) p
 where p.num ~ '^[0-9]{8}$' and coalesce(p.email, '') <> '' and p.num is distinct from p.tel_suspect
on conflict do nothing;

insert into public.numeros_vus(phone, email)
select distinct m[1], lower(btrim(t.email))
  from public.tentatives t,
       lateral regexp_matches(t.motif, '(?:saisi d''abord : |puis : )([0-9]{8})', 'g') as m
 where t.motif like 'piège%' and coalesce(t.email, '') <> '' and m[1] is distinct from t.phone
on conflict do nothing;

-- Admin : retirer une inscription refusée ou testée. Son e-mail, ses numéros (mémoire des numéros) et son test du piège sont libérés,
-- pour que cette personne puisse de nouveau s'inscrire.
create or replace function public.retirer_tentative(p_id bigint) returns jsonb
language plpgsql security definer set search_path = public as $function$
declare t record; v_mail text;
begin
  if not public.is_admin() then return jsonb_build_object('ok', false, 'erreur', 'droits'); end if;
  select * into t from public.tentatives where id = p_id;
  if not found then return jsonb_build_object('ok', false, 'erreur', 'introuvable'); end if;
  v_mail := lower(btrim(coalesce(t.email, '')));
  if v_mail <> '' then
    delete from public.numeros_vus where email = v_mail;
    delete from public.pieges where lower(email) = v_mail and not exists (select 1 from public.accounts a where lower(a.email) = v_mail);
    delete from public.tentatives where lower(btrim(coalesce(email, ''))) = v_mail;
  else
    delete from public.tentatives where id = p_id;
  end if;
  return jsonb_build_object('ok', true);
end $function$;
revoke all on function public.retirer_tentative(bigint) from public, anon;
grant execute on function public.retirer_tentative(bigint) to authenticated;
notify pgrst, 'reload schema';

-- Quand un compte d'origine est supprimé, ses inscriptions refusées, son test du piège et les e-mails / numéros retenus à cause de lui sont libérés.
create or replace function public._liberer_origine(p_phone text) returns void
language plpgsql security definer set search_path = public as $function$
declare m text[];
begin
  if coalesce(p_phone, '') !~ '^[0-9]{8}$' then return; end if;
  select array_agg(distinct lower(btrim(email))) into m from public.tentatives
   where phone = p_phone and coalesce(email, '') <> '' and (motif like 'piège%' or motif = 'même numéro de téléphone');
  m := coalesce(m, '{}') || coalesce((select array_agg(distinct lower(btrim(email))) from public.pieges where tel_suspect = p_phone and coalesce(email, '') <> ''), '{}');
  if array_length(m, 1) is null then return; end if;
  delete from public.numeros_vus where email = any(m);
  delete from public.pieges where lower(email) = any(m) and not exists (select 1 from public.accounts a where lower(a.email) = any(m));
  delete from public.tentatives where lower(btrim(coalesce(email, ''))) = any(m);
end $function$;
revoke all on function public._liberer_origine(text) from public, anon, authenticated;

create or replace function public._trg_liberer_origine() returns trigger
language plpgsql security definer set search_path = public as $function$
begin
  begin perform public._liberer_origine(old.data->>'phone'); exception when others then null; end;
  return old;
end $function$;
drop trigger if exists liberer_origine on public.accounts;
create trigger liberer_origine after delete on public.accounts for each row execute function public._trg_liberer_origine();

-- Rattrapage : origines déjà supprimées (aucun compte n'a plus ce numéro).
do $do$
declare r record;
begin
  for r in select distinct phone from public.tentatives t
            where phone ~ '^[0-9]{8}$' and (motif like 'piège%' or motif = 'même numéro de téléphone')
              and not exists (select 1 from public.accounts a where a.data->>'phone' = t.phone)
  loop
    perform public._liberer_origine(r.phone);
  end loop;
end $do$;

-- Admin : « Tester une inscription ». Dit si cet e-mail / ce numéro seraient refusés par l'inscription, pourquoi, et si la ligne est rattachée à une fiche. N'écrit rien.
create or replace function public._fiche_de(p_email text) returns text
language sql stable security definer set search_path = public as $function$
  select coalesce(
    (select a.email from public.tentatives t join public.accounts a on a.data->>'phone' = t.phone
      where lower(btrim(t.email)) = lower(btrim(p_email)) and t.phone ~ '^[0-9]{8}$' limit 1),
    (select a.email from public.tentatives t join public.appareils b on b.vid = t.vid join public.accounts a on a.user_id = b.user_id
      where lower(btrim(t.email)) = lower(btrim(p_email)) limit 1))
$function$;
revoke all on function public._fiche_de(text) from public, anon, authenticated;

create or replace function public.diagnostic_inscription(p_email text, p_phone text) returns jsonb
language plpgsql security definer set search_path = public as $function$
declare v_mail text := lower(btrim(coalesce(p_email, ''))); v_ph text := regexp_replace(coalesce(p_phone, ''), '[^0-9]', '', 'g');
        r jsonb := '[]'::jsonb; x record;
begin
  if not public.is_admin() then return jsonb_build_object('erreur', 'droits'); end if;
  if v_ph <> '' and v_ph !~ '^[0-9]{8}$' then r := r || jsonb_build_array(jsonb_build_object('t', 'Le numéro doit avoir 8 chiffres (sinon l''inscription est refusée par le formulaire).')); end if;
  if v_ph ~ '^[0-9]{8}$' then
    for x in select a.email, coalesce(a.data->>'blocked', '') = 'true' as blk from public.accounts a
              where a.data->>'phone' = v_ph and lower(a.email) <> v_mail and coalesce(a.data->>'role', '') <> 'admin' loop
      r := r || jsonb_build_array(jsonb_build_object('t', 'Ce numéro est déjà celui d''un compte existant' || case when x.blk then ' (bloqué)' else '' end || ' : ' || x.email, 'fiche', x.email));
    end loop;
    for x in select n.email, public._fiche_de(n.email) as fiche from public.numeros_vus n where n.phone = v_ph loop
      r := r || jsonb_build_array(jsonb_build_object('t', 'Ce numéro est dans la liste des inscriptions refusées ou testées, avec l''e-mail ' || x.email, 'fiche', x.fiche, 'liste', true, 'lib_email', x.email));
    end loop;
  end if;
  if v_mail <> '' then
    for x in select n.phone, public._fiche_de(n.email) as fiche from public.numeros_vus n where n.email = v_mail loop
      r := r || jsonb_build_array(jsonb_build_object('t', 'Cet e-mail est dans la liste des inscriptions refusées ou testées, avec le numéro ' || x.phone, 'fiche', x.fiche, 'liste', true, 'lib_email', v_mail));
    end loop;
    if exists (select 1 from public.accounts a where lower(a.email) = v_mail) then
      r := r || jsonb_build_array(jsonb_build_object('t', 'Un compte existe déjà avec cet e-mail.'));
    end if;
  end if;
  return jsonb_build_object('refus', jsonb_array_length(r) > 0, 'raisons', r);
end $function$;
revoke all on function public.diagnostic_inscription(text, text) from public, anon;
grant execute on function public.diagnostic_inscription(text, text) to authenticated;
notify pgrst, 'reload schema';

-- Admin : libérer un e-mail et/ou un numéro retenus dans la liste des inscriptions refusées ou testées (même si la ligne n'apparaît dans aucune fiche).
create or replace function public.liberer_inscription(p_email text, p_phone text) returns jsonb
language plpgsql security definer set search_path = public as $function$
declare v_mail text := lower(btrim(coalesce(p_email, ''))); v_ph text := regexp_replace(coalesce(p_phone, ''), '[^0-9]', '', 'g'); m text[]; n int := 0;
begin
  if not public.is_admin() then return jsonb_build_object('ok', false, 'erreur', 'droits'); end if;
  select array_agg(distinct e) into m from (
    select v_mail as e where v_mail <> ''
    union select email from public.numeros_vus where v_ph ~ '^[0-9]{8}$' and phone = v_ph
  ) q where e <> '';
  if array_length(m, 1) is null then return jsonb_build_object('ok', true, 'n', 0); end if;
  delete from public.numeros_vus where email = any(m) or (v_ph ~ '^[0-9]{8}$' and phone = v_ph);
  get diagnostics n = row_count;
  delete from public.pieges where lower(email) = any(m) and not exists (select 1 from public.accounts a where lower(a.email) = any(m));
  delete from public.tentatives where lower(btrim(coalesce(email, ''))) = any(m);
  return jsonb_build_object('ok', true, 'n', n);
end $function$;
revoke all on function public.liberer_inscription(text, text) from public, anon;
grant execute on function public.liberer_inscription(text, text) to authenticated;
notify pgrst, 'reload schema';
