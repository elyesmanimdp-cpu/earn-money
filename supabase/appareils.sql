-- Appareils des clients : un « ticket » tiré au hasard dans le navigateur (em_vid), une empreinte calculée avec
-- des détails du navigateur, l'adresse IP vue par le serveur. Sert à repérer qu'une même personne reprend
-- l'essai gratuit avec un autre e-mail. Lecture : seulement l'administrateur. Rien n'est bloqué automatiquement.
create table if not exists public.appareils(
  id bigint generated always as identity primary key,
  user_id uuid not null,
  email text,
  vid text not null,            -- le ticket gardé dans le navigateur
  empreinte text,               -- signature courte calculée avec les détails de l'appareil
  infos jsonb,                  -- navigateur, système, écran, langue, fuseau horaire...
  ip text,                      -- adresse IP vue par le serveur
  premiere timestamptz not null default now(),
  derniere timestamptz not null default now(),
  nb int not null default 1,
  unique (user_id, vid)
);
create index if not exists appareils_email on public.appareils(email);
create index if not exists appareils_vid on public.appareils(vid);
alter table public.appareils enable row level security;
drop policy if exists appareils_lecture on public.appareils;
create policy appareils_lecture on public.appareils for select to authenticated using (public.is_admin());
revoke all on public.appareils from anon, authenticated;
grant select on public.appareils to authenticated;

-- Historique des connexions : une ligne par session, avec l'adresse IP du moment (maison le matin, café l'après-midi...).
create table if not exists public.connexions(
  id bigint generated always as identity primary key,
  t timestamptz not null default now(),
  user_id uuid not null,
  email text,
  vid text,
  ip text
);
create index if not exists connexions_email on public.connexions(email, t desc);
alter table public.connexions enable row level security;
drop policy if exists connexions_lecture on public.connexions;
create policy connexions_lecture on public.connexions for select to authenticated using (public.is_admin());
revoke all on public.connexions from anon, authenticated;
grant select on public.connexions to authenticated;

-- Notification sur ton téléphone (ntfy). Le sujet secret est lu dans la fonction alerte_nouvel_inscrit déjà installée :
-- il n'est écrit nulle part ici. Le message ne contient aucune adresse e-mail de client.
create or replace function public.alerte_ntfy(p_titre text, p_msg text) returns void
language plpgsql security definer set search_path = public as $function$
declare src text; topic text;
begin
  select prosrc into src from pg_proc where proname = 'alerte_nouvel_inscrit' and pronamespace = 'public'::regnamespace limit 1;
  topic := substring(src from 'https://ntfy\.sh/([A-Za-z0-9_-]+)');
  if topic is null then return; end if;
  begin
    perform net.http_post(url := 'https://ntfy.sh/' || topic, body := to_jsonb(p_msg),
                          headers := jsonb_build_object('Title', p_titre, 'Tags', 'warning'));
  exception when others then null;
  end;
end $function$;
revoke all on function public.alerte_ntfy(text, text) from public, anon, authenticated;

-- Inscription refusée AVANT la création du compte : même numéro de téléphone ou même ticket qu'un compte existant.
-- Appelée par le formulaire d'inscription (même sans compte). Renvoie aussi le ticket du compte d'origine,
-- que le site glisse dans le navigateur (au cas où la mémoire aurait été effacée).
create table if not exists public.tentatives(
  id bigint generated always as identity primary key,
  t timestamptz not null default now(),
  email text, phone text, vid text, ip text, motif text
);
create index if not exists tentatives_phone on public.tentatives(phone);
create index if not exists tentatives_vid on public.tentatives(vid);
alter table public.tentatives enable row level security;
drop policy if exists tentatives_lecture on public.tentatives;
create policy tentatives_lecture on public.tentatives for select to authenticated using (public.is_admin());
revoke all on public.tentatives from anon, authenticated;
grant select on public.tentatives to authenticated;

-- Journal des contrôles de ressemblance (pour comprendre une décision) : lu par l'administrateur seulement.
create table if not exists public.controles(
  id bigint generated always as identity primary key,
  t timestamptz not null default now(),
  user_id uuid, email text, passage int, ip text, score int, autre_bloque boolean, decision text
);
create index if not exists controles_email on public.controles(email);
alter table public.controles enable row level security;
drop policy if exists controles_lecture on public.controles;
create policy controles_lecture on public.controles for select to authenticated using (public.is_admin());
revoke all on public.controles from anon, authenticated;
grant select on public.controles to authenticated;

-- Numéros saisis à l'écran « Complète ta fiche » (piège) : retenus pour refuser leur réutilisation avec une autre adresse e-mail.
create table if not exists public.numeros_vus(
  phone text not null,
  email text not null,
  t timestamptz not null default now(),
  primary key (phone, email)
);
alter table public.numeros_vus enable row level security;
revoke all on public.numeros_vus from anon, authenticated;

create or replace function public.inscription_autorisee(p_email text, p_phone text, p_vid text) returns jsonb
language plpgsql security definer set search_path = public as $function$
declare h json; v_ip text; v_mail text := lower(btrim(coalesce(p_email, ''))); x record; motif text; v_old text; v_liste boolean := false;
begin
  if coalesce(p_phone, '') !~ '^[0-9]{8}$' or length(coalesce(p_vid, '')) not between 8 and 40 then
    return jsonb_build_object('ok', true);
  end if;
  select a.email, a.user_id, a.data->>'blocked' = 'true' as bloque into x from public.accounts a
   where a.data->>'phone' = p_phone and a.email <> v_mail and coalesce(a.data->>'role', '') <> 'admin' limit 1;
  if not found then
    -- numéro déjà saisi à l'écran « Complète ta fiche » par une autre adresse e-mail (inscription non terminée ou test validé)
    -- liste des inscriptions refusées ou testées : un numéro OU un e-mail déjà présent est refusé, quelle que soit l'autre donnée
    select n.email, null::uuid as user_id, true as bloque into x from public.numeros_vus n
     where n.phone = p_phone or n.email = v_mail order by (n.phone = p_phone) desc limit 1;
    if found then v_liste := true; end if;
  end if;
  if found then
    motif := case when v_liste and x.email = v_mail then 'même e-mail déjà refusé' else 'même numéro de téléphone' end;
    select vid into v_old from public.appareils where email = lower(x.email) order by premiere limit 1;
  else
    select a.email, a.user_id, a.data->>'blocked' = 'true' as bloque into x
      from public.appareils b join public.accounts a on a.user_id = b.user_id
     where b.vid = p_vid and a.email <> v_mail and coalesce(a.data->>'role', '') <> 'admin' limit 1;
    if found then motif := 'même ticket du navigateur'; end if;
  end if;
  if motif is null then return jsonb_build_object('ok', true); end if;
  begin h := current_setting('request.headers', true)::json; exception when others then h := null; end;
  v_ip := nullif(btrim(split_part(coalesce(h->>'x-forwarded-for', ''), ',', 1)), '');
  insert into public.tentatives(email, phone, vid, ip, motif) values (left(v_mail, 120), p_phone, p_vid, left(v_ip, 64), motif);
  -- on garde les nouvelles données de la tentative : ce numéro et cet e-mail seront refusés à leur tour
  if v_mail <> '' then insert into public.numeros_vus(phone, email) values (p_phone, v_mail) on conflict do nothing; end if;
  -- ce navigateur est désormais rattaché au compte d'origine (même s'il n'avait encore aucun appareil enregistré,
  -- par exemple un compte bloqué qui ne peut plus se connecter) : un nouvel essai avec un autre numéro sera reconnu.
  if x.user_id is not null then
    insert into public.appareils(user_id, email, vid, ip) values (x.user_id, lower(x.email), p_vid, left(v_ip, 64))
    on conflict (user_id, vid) do nothing;
  end if;
  begin
    perform public.alerte_ntfy('Earn Money : inscription refusee', 'Une inscription a ete refusee (' || motif || '). Voir la fiche du compte d''origine dans l''espace administrateur.');
  exception when others then null;
  end;
  return jsonb_build_object('ok', false, 'bloque', coalesce(x.bloque, false), 'ticket', coalesce(v_old, p_vid));
end $function$;
revoke all on function public.inscription_autorisee(text, text, text) from public;
grant execute on function public.inscription_autorisee(text, text, text) to anon, authenticated;

-- Le client enregistre son appareil (le serveur ajoute l'adresse IP). Aucun droit d'écriture direct.
create or replace function public.enregistrer_appareil(p_vid text, p_emp text, p_info jsonb) returns jsonb
language plpgsql security definer set search_path = public as $function$
declare u uuid := auth.uid(); h json; v_ip text; em text; acc jsonb; v_old text; v_autre text;
        res jsonb := '{}'::jsonb; ancien boolean := false; bloque boolean := false; v_score int := 0; v_att boolean := false; v_alerte boolean := false; v_nb int := 0;
begin
  if u is null or length(coalesce(p_vid, '')) not between 8 and 40 or public.is_admin() then return res; end if;
  if p_info is not null and length(p_info::text) > 2000 then p_info := null; end if;
  begin h := current_setting('request.headers', true)::json; exception when others then h := null; end;
  v_ip := nullif(btrim(split_part(coalesce(h->>'x-forwarded-for', ''), ',', 1)), '');
  select email into em from auth.users where id = u;
  insert into public.appareils(user_id, email, vid, empreinte, infos, ip)
  values (u, lower(em), p_vid, left(p_emp, 64), p_info, left(v_ip, 64))
  on conflict (user_id, vid) do update
    set derniere = now(), nb = public.appareils.nb + 1, empreinte = excluded.empreinte, infos = excluded.infos,
        ip = coalesce(excluded.ip, public.appareils.ip);
  if not exists (select 1 from public.connexions where user_id = u and ip is not distinct from left(v_ip, 64) and t > now() - interval '10 minutes') then
    insert into public.connexions(user_id, email, vid, ip) values (u, lower(em), p_vid, left(v_ip, 64));
  end if;

  select data into acc from public.accounts where user_id = u;
  if acc is null then return res; end if;

  -- 1) compte déjà refusé à la création (même numéro de téléphone) : on glisse dans ce navigateur le ticket
  --    du compte d'origine, au cas où la mémoire du navigateur aurait été effacée, et on le note dans la fiche.
  if acc->>'essaiRefuse' = 'true' then
    select b.email into v_autre from public.accounts b
     where b.user_id <> u and b.data->>'phone' = acc->>'phone' and coalesce(b.data->>'role', '') <> 'admin'
     order by b.data->>'createdAt' limit 1;
    select vid into v_old from public.appareils where email = lower(v_autre) order by premiere limit 1;
    if v_old is not null and v_old <> p_vid then
      insert into public.appareils(user_id, email, vid, empreinte, infos, ip)
      values (u, lower(em), v_old, left(p_emp, 64), p_info, left(v_ip, 64)) on conflict (user_id, vid) do nothing;
    end if;
    return jsonb_build_object('refuse', true, 'ticket', coalesce(v_old, p_vid));
  end if;

  -- 2) compte encore en essai, connecté avec le même ticket qu'un compte plus ancien (essai déjà consommé)
  --    ou qu'un compte que l'administrateur a bloqué : même traitement. Un compte déjà payant n'est jamais touché.
  if acc->>'trialPro' = 'true' then
    select exists (select 1 from public.appareils b join public.accounts x on x.user_id = b.user_id
                    where b.vid = p_vid and b.user_id <> u and coalesce(x.data->>'role', '') <> 'admin'
                      and (x.data->>'createdAt') < (acc->>'createdAt'))
      into ancien;
    select exists (select 1 from public.appareils b join public.accounts x on x.user_id = b.user_id
                    where b.vid = p_vid and b.user_id <> u and x.data->>'blocked' = 'true')
      into bloque;
    if ancien or bloque then
      perform set_config('em.interne', '1', true);
      update public.accounts set data = data || jsonb_build_object('plan', 'standard', 'trialPro', false, 'essaiRefuse', true,
           'motifRefus', case when bloque then 'même ticket qu''un compte bloqué' else 'même ticket du navigateur' end,
           'blocked', bloque,
           'expires', to_char((now() - interval '1 minute') at time zone 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.MS"Z"'))
       where user_id = u;
      perform set_config('em.interne', '0', true);
      perform public.alerte_ntfy('Earn Money : essai gratuit refuse', 'Un compte s''est vu refuser l''essai gratuit (meme ticket du navigateur qu''un autre compte, ou compte bloque). Voir sa fiche dans l''espace administrateur.');
      return jsonb_build_object('refuse', true, 'ticket', p_vid);
    end if;
  end if;
  -- 3) compte récent qui ressemble à un autre (empreinte + IP = 35 points...) : pas de blocage, une alerte une seule fois
  begin
  if (acc->>'createdAt')::timestamptz > now() - interval '3 days' and coalesce(acc->>'enAttente', '') <> 'true' then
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
    -- v_att : un compte à 30 % ou plus est déjà bloqué ou échu (l'essai de celui-ci attendra l'activation par l'administrateur)
    select coalesce(max(t.sc), 0),
           coalesce(bool_or(t.sc >= 30 and coalesce(o.data->>'role', '') <> 'admin'
                            and (o.data->>'blocked' = 'true' or (o.data->>'expires')::timestamptz < now())), false)
      into v_score, v_att
      from tot t left join public.accounts o on lower(o.email) = t.e;
    -- nombre de passages de ce client : 1 = création du compte, 2 = première vraie connexion. Après, il est déjà entré dans l'application :
    -- on ne le met plus en attente tout seul, on prévient l'administrateur qui décide.
    select coalesce(sum(nb), 0) into v_nb from public.appareils where user_id = u;
    if v_score >= 30 then
      perform set_config('em.interne', '1', true);
      if v_att and coalesce(acc->>'trialPro', '') = 'true' and v_nb <= 2 then
        update public.accounts set data = data || jsonb_build_object('alerteRess', 'true', 'enAttente', true, 'trialPro', false, 'plan', 'standard',
            'expires', to_char((now() - interval '1 minute') at time zone 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.MS"Z"')) where user_id = u;
        res := jsonb_build_object('attente', true);
      elsif coalesce(acc->>'alerteRess', '') <> 'true' then
        update public.accounts set data = data || jsonb_build_object('alerteRess', 'true') where user_id = u;
        v_alerte := true;
      end if;
      perform set_config('em.interne', '0', true);
      if (res->>'attente') = 'true' then
        perform public.alerte_ntfy('Earn Money : compte en attente', 'Un compte recent ressemble a un compte bloque ou echu (score ' || v_score || ' %). Son essai attend ton activation. Voir sa fiche dans l''espace administrateur.');
      elsif v_alerte and v_att then
        perform public.alerte_ntfy('Earn Money : compte a traiter', 'Un compte deja entre dans l''application ressemble a un compte bloque ou echu (score ' || v_score || ' %). Rien n''est bloque : a toi de decider. Voir sa fiche dans l''espace administrateur.');
      elsif v_alerte then
        perform public.alerte_ntfy('Earn Money : compte qui ressemble', 'Un compte recent ressemble a un autre (score ' || v_score || ' %). Rien n''est bloque. Voir sa fiche dans l''espace administrateur.');
      end if;
    end if;
    insert into public.controles(user_id, email, passage, ip, score, autre_bloque, decision)
    values (u, lower(em), v_nb, v_ip, v_score, v_att,
            case when (res->>'attente') = 'true' then 'mise en attente'
                 when v_alerte then 'alerte envoyée'
                 when v_score >= 30 then 'score atteint, rien de nouveau (déjà alerté ou plus d''essai gratuit)'
                 else 'score trop bas, entre normalement' end);
  else
    insert into public.controles(user_id, email, ip, decision)
    values (u, lower(em), v_ip, 'pas de contrôle : compte de plus de 3 jours, déjà en attente, ou date de création illisible');
  end if;
  exception when others then
    insert into public.controles(user_id, email, ip, decision) values (u, lower(em), v_ip, 'ERREUR : ' || sqlerrm);
  end;
  return res;
end $function$;
revoke all on function public.enregistrer_appareil(text, text, jsonb) from public, anon;
grant execute on function public.enregistrer_appareil(text, text, jsonb) to authenticated;

-- Pour l'espace admin : les autres comptes qui ressemblent à celui-ci, avec un score de correspondance (0 à 100).
-- Indices et points : même ticket du navigateur 50 · même numéro de téléphone 40 · même empreinte d'appareil 20 ·
-- même adresse IP 15 (seule, elle ne compte pas : plusieurs personnes partagent une IP en 4G). Un compte n'apparaît qu'à partir de 20.
create or replace function public.comptes_lies(p_email text) returns jsonb
language plpgsql security definer set search_path = public as $function$
declare r jsonb;
begin
  if not public.is_admin() then raise exception 'reserve a l''administrateur'; end if;
  with moi as (select ap.* from appareils ap where ap.user_id in (select user_id from accounts where lower(email) = lower(p_email))),
  sig as (
    select b.email, 50 as pts, 'même ticket du navigateur' as motif
      from moi a join appareils b on exists (select 1 from accounts xx where xx.user_id = b.user_id) and b.vid = a.vid and b.email <> a.email
    union all
    select b.email, 20, 'même empreinte d''appareil'
      from moi a join appareils b on exists (select 1 from accounts xx where xx.user_id = b.user_id) and b.empreinte = a.empreinte and b.email <> a.email and coalesce(a.empreinte, '') <> ''
    union all
    select b.email, 15, 'même adresse IP'
      from moi a join appareils b on exists (select 1 from accounts xx where xx.user_id = b.user_id) and b.ip = a.ip and b.email <> a.email and coalesce(a.ip, '') <> ''
    union all
    select lower(c.email), 40, 'même numéro de téléphone'
      from accounts a join accounts c on c.data->>'phone' = a.data->>'phone' and c.email <> a.email
     where a.email = lower(p_email) and coalesce(a.data->>'phone', '') <> ''
  ),
  uniq as (select distinct email, pts, motif from sig),
  tot as (select email, least(100, sum(pts))::int as score, string_agg(motif, ', ' order by pts desc) as motifs,
                 bool_or(pts >= 20) as fort
            from uniq group by email)
  select coalesce(jsonb_agg(jsonb_build_object('email', email, 'score', score, 'motif', motifs) order by score desc), '[]'::jsonb)
    into r from tot where fort and score >= 20;
  return r;
end $function$;
revoke all on function public.comptes_lies(text) from public, anon;
grant execute on function public.comptes_lies(text) to authenticated;
-- Pour la liste des clients : le meilleur score de ressemblance de chaque client (mêmes points que comptes_lies).
create or replace function public.scores_ressemblance() returns jsonb
language plpgsql security definer set search_path = public as $function$
declare r jsonb;
begin
  if not public.is_admin() then raise exception 'reserve a l''administrateur'; end if;
  with appareils as (select ap.* from public.appareils ap where exists (select 1 from accounts xa where xa.user_id = ap.user_id)),
  sig as (
    select a.email as e, b.email as autre, 50 as pts
      from appareils a join appareils b on exists (select 1 from accounts xx where xx.user_id = b.user_id) and b.vid = a.vid and b.email <> a.email
    union all
    select a.email, b.email, 20
      from appareils a join appareils b on exists (select 1 from accounts xx where xx.user_id = b.user_id) and b.empreinte = a.empreinte and b.email <> a.email and coalesce(a.empreinte, '') <> ''
    union all
    select a.email, b.email, 15
      from appareils a join appareils b on exists (select 1 from accounts xx where xx.user_id = b.user_id) and b.ip = a.ip and b.email <> a.email and coalesce(a.ip, '') <> ''
    union all
    select lower(a.email), lower(c.email), 40
      from accounts a join accounts c on c.data->>'phone' = a.data->>'phone' and c.email <> a.email
     where coalesce(a.data->>'phone', '') <> ''
  ),
  uniq as (select distinct e, autre, pts from sig),
  tot as (select e, autre, least(100, sum(pts))::int as score, bool_or(pts >= 20) as fort from uniq group by e, autre),
  best as (select distinct on (e) e, autre, score from tot where fort and score >= 20 order by e, score desc)
  select coalesce(jsonb_agg(jsonb_build_object('email', e, 'score', score, 'avec', autre)), '[]'::jsonb) into r from best;
  return r;
end $function$;
revoke all on function public.scores_ressemblance() from public, anon;
grant execute on function public.scores_ressemblance() to authenticated;
notify pgrst, 'reload schema';
