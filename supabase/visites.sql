-- Statistiques de visiteurs maison (sans cookie, sans adresse IP) : une ligne par page vue, y compris pour
-- les visiteurs sans compte (page de connexion / d'inscription). Lecture : seulement l'administrateur.
create table if not exists public.visites(
  id bigint generated always as identity primary key,
  t timestamptz not null default now(),
  vid text not null,          -- identifiant anonyme tire au hasard dans le navigateur
  page text not null,         -- connexion, inscription, accueil, marche, ...
  connecte boolean not null default false,
  ref text,                   -- site / page d'ou vient le visiteur (sans parametres)
  src text,                   -- source resumee : direct, google.com, facebook, tiktok, ...
  camp text,                  -- campagne publicitaire (utm_campaign)
  ecran text                  -- mobile ou ordinateur
);
create index if not exists visites_t on public.visites(t desc);
alter table public.visites add column if not exists pays text;      -- pays (2 lettres), lu côté serveur
alter table public.visites add column if not exists appareil text;  -- navigateur et système, ex. « Chrome · Android »
alter table public.visites add column if not exists fuseau text;     -- fuseau horaire du navigateur (ex. Africa/Tunis), sert à deviner le pays si le serveur ne le donne pas
alter table public.visites add column if not exists robot text;     -- nom du robot reconnu (Google, Bing...), sinon vide
alter table public.visites enable row level security;
drop policy if exists visites_ecriture on public.visites;
create policy visites_ecriture on public.visites for insert to anon, authenticated
  with check (length(vid) between 8 and 40 and length(page) <= 30 and length(coalesce(ref,'')) <= 160
              and length(coalesce(src,'')) <= 60 and length(coalesce(camp,'')) <= 80 and length(coalesce(ecran,'')) <= 12);
drop policy if exists visites_lecture on public.visites;
create policy visites_lecture on public.visites for select to authenticated using (public.is_admin());
grant insert on public.visites to anon, authenticated;
grant select on public.visites to authenticated;
-- L'assistant (clé serveur) lit les visites anonymes pour l'administrateur.
grant select on public.visites to service_role;

-- Resume pour l'espace admin (calcule dans la base : rapide meme avec beaucoup de lignes).
create or replace function public.stats_visites(jours int default 30) returns jsonb
language plpgsql security definer set search_path = public as $function$
declare d0 timestamptz := case when coalesce(jours, 30) <= 0 then (date_trunc('day', now() at time zone 'Africa/Tunis')) at time zone 'Africa/Tunis'
                                 else now() - make_interval(days => least(jours, 365)) end;  -- 0 = aujourd'hui (depuis minuit, heure de Tunis)
begin
  if not public.is_admin() then raise exception 'reserve a l''administrateur'; end if;
  return jsonb_build_object(
    'jours', (select coalesce(jsonb_agg(x order by x.d), '[]'::jsonb) from (
        select (t at time zone 'Africa/Tunis')::date as d, count(distinct vid) as visiteurs, count(*) as vues,
               count(distinct vid) filter (where not connecte) as sans_compte
        from visites where robot is null and t >= d0 group by 1) x),
    'total', (select jsonb_build_object('visiteurs', count(distinct vid), 'vues', count(*),
               'sans_compte', count(distinct vid) filter (where not connecte),
               'inscription', count(distinct vid) filter (where page = 'inscription')) from visites where robot is null and t >= d0),
    'pages', (select coalesce(jsonb_agg(x), '[]'::jsonb) from (
        select page, count(*) as vues, count(distinct vid) as visiteurs from visites where robot is null and t >= d0
        group by page order by 2 desc limit 15) x),
    'sources', (select coalesce(jsonb_agg(x), '[]'::jsonb) from (
        select coalesce(nullif(src,''), 'direct') as src, count(distinct vid) as visiteurs from visites where robot is null and t >= d0
        group by 1 order by 2 desc limit 15) x),
    'origines', (select coalesce(jsonb_agg(x), '[]'::jsonb) from (
        select ref, count(distinct vid) as visiteurs from visites where robot is null and t >= d0 and coalesce(ref,'') <> ''
        group by ref order by 2 desc limit 15) x),
    'campagnes', (select coalesce(jsonb_agg(x), '[]'::jsonb) from (
        select camp, count(distinct vid) as visiteurs from visites where robot is null and t >= d0 and coalesce(camp,'') <> ''
        group by camp order by 2 desc limit 10) x),
    'pays', (select coalesce(jsonb_agg(x), '[]'::jsonb) from (
        select coalesce(nullif(pays,''), 'inconnu') as pays, count(distinct vid) as visiteurs from visites where robot is null and t >= d0
        group by 1 order by 2 desc limit 15) x),
    'robots', (select coalesce(jsonb_agg(x), '[]'::jsonb) from (
        select robot, count(*) as vues from visites where robot is not null and t >= d0
        group by 1 order by 2 desc limit 10) x),
    'ecrans', (select coalesce(jsonb_agg(x), '[]'::jsonb) from (
        select coalesce(ecran,'?') as ecran, count(distinct vid) as visiteurs from visites where robot is null and t >= d0
        group by 1 order by 2 desc) x)
  );
end $function$;
revoke all on function public.stats_visites(int) from public, anon;
grant execute on function public.stats_visites(int) to authenticated;
notify pgrst, 'reload schema';

-- L'administrateur efface les visites d'un navigateur (les siennes, comptées avant sa connexion ou lors de ses essais).
create or replace function public.effacer_visites(p_vid text) returns int
language plpgsql security definer set search_path = public as $function$
declare n int;
begin
  if not public.is_admin() then raise exception 'reserve a l''administrateur'; end if;
  delete from public.visites where vid = p_vid;
  get diagnostics n = row_count;
  return n;
end $function$;
revoke all on function public.effacer_visites(text) from public, anon;
grant execute on function public.effacer_visites(text) to authenticated;
notify pgrst, 'reload schema';


-- Renseigne pays, appareil et robot côté serveur (le visiteur ne peut pas les truquer) ; l'adresse IP n'est jamais enregistrée.
create or replace function public.visites_infos() returns trigger
language plpgsql security definer set search_path = public as $function$
declare h jsonb; ua text; os text; nav text;
begin
  begin h := coalesce(nullif(current_setting('request.headers', true), ''), '{}')::jsonb; exception when others then h := '{}'::jsonb; end;
  ua := left(coalesce(h->>'user-agent', ''), 300);
  new.pays := nullif(upper(left(coalesce(h->>'cf-ipcountry', ''), 2)), '');
  if new.pays in ('XX', 'T1') then new.pays := null; end if;
  new.fuseau := left(nullif(new.fuseau, ''), 40);
  if new.pays is null and new.fuseau is not null then
    new.pays := case new.fuseau
      when 'Africa/Tunis' then 'TN' when 'Africa/Algiers' then 'DZ' when 'Africa/Casablanca' then 'MA' when 'Africa/Tripoli' then 'LY'
      when 'Africa/Cairo' then 'EG' when 'Europe/Paris' then 'FR' when 'Europe/Brussels' then 'BE' when 'Europe/Berlin' then 'DE'
      when 'Europe/Rome' then 'IT' when 'Europe/Madrid' then 'ES' when 'Europe/London' then 'GB' when 'Europe/Zurich' then 'CH'
      when 'Europe/Amsterdam' then 'NL' when 'Europe/Istanbul' then 'TR' when 'Asia/Dubai' then 'AE' when 'Asia/Riyadh' then 'SA'
      when 'Asia/Qatar' then 'QA' when 'America/Montreal' then 'CA' when 'America/Toronto' then 'CA' when 'America/New_York' then 'US'
      else null end;
  end if;
  new.robot := case
    when ua ~* 'googlebot|google-inspectiontool|googleother|adsbot-google|mediapartners-google|storebot-google|apis-google' then 'Google'
    when ua ~* 'bingbot|msnbot|bingpreview' then 'Bing'
    when ua ~* 'facebookexternalhit|facebot|meta-externalagent' then 'Facebook (aperçu de lien)'
    when ua ~* 'twitterbot|linkedinbot|whatsapp|telegrambot|slackbot|discordbot|pinterestbot|tiktok.*(bot|spider)|bytespider' then 'Aperçu de lien / réseau social'
    when ua ~* 'applebot' then 'Apple'
    when ua ~* 'yandex|baiduspider|duckduckbot|petalbot|semrush|ahrefs|mj12bot|dotbot|seznambot' then 'Moteur ou outil SEO'
    when ua ~* 'headlesschrome|python-requests|python-urllib|curl/|wget/|go-http-client|libwww|scrapy|node-fetch|axios/|java/' then 'Script automatique'
    when ua ~* 'bot|crawl|spider|slurp|scanner|monitor|lighthouse|pingdom|uptime|preview' then 'Robot (autre)'
    when ua = '' then 'Sans identité (probablement un robot)'
    else null end;
  os := case when ua ~* 'iphone|ipad|ipod' then 'iPhone/iPad' when ua ~* 'android' then 'Android' when ua ~* 'windows' then 'Windows'
             when ua ~* 'macintosh|mac os' then 'Mac' when ua ~* 'linux|x11' then 'Linux' else '?' end;
  nav := case when ua ~* 'fban|fbav|fb_iab' then 'App Facebook' when ua ~* 'instagram' then 'App Instagram'
              when ua ~* 'musical_ly|bytedance|tiktok' then 'App TikTok' when ua ~* 'edg/|edga/|edgios/' then 'Edge'
              when ua ~* 'opr/|opera' then 'Opera' when ua ~* 'samsungbrowser' then 'Samsung' when ua ~* 'firefox|fxios' then 'Firefox'
              when ua ~* 'chrome|crios' then 'Chrome' when ua ~* 'safari' then 'Safari' else '?' end;
  new.appareil := left(nav || ' · ' || os, 40);
  return new;
end $function$;
drop trigger if exists visites_infos on public.visites;
create trigger visites_infos before insert on public.visites for each row execute function public.visites_infos();

-- Dernières visites pour l'espace admin (sans identité : seulement d'où, quand, avec quoi). Les 4 premiers caractères du navigateur
-- permettent de reconnaître un même visiteur d'une ligne à l'autre.
create or replace function public.dernieres_visites(n int default 40) returns jsonb
language plpgsql security definer set search_path = public as $function$
begin
  if not public.is_admin() then raise exception 'reserve a l''administrateur'; end if;
  return (select coalesce(jsonb_agg(x order by x.t desc), '[]'::jsonb) from (
    select t, page, coalesce(nullif(src, ''), 'direct') as src, ref, camp, ecran, pays, appareil, robot, left(vid, 4) as nav, connecte
      from visites order by t desc limit greatest(1, least(coalesce(n, 40), 200))) x);
end $function$;
revoke all on function public.dernieres_visites(int) from public, anon;
grant execute on function public.dernieres_visites(int) to authenticated;
notify pgrst, 'reload schema';
