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
alter table public.visites enable row level security;
drop policy if exists visites_ecriture on public.visites;
create policy visites_ecriture on public.visites for insert to anon, authenticated
  with check (length(vid) between 8 and 40 and length(page) <= 30 and length(coalesce(ref,'')) <= 160
              and length(coalesce(src,'')) <= 60 and length(coalesce(camp,'')) <= 80 and length(coalesce(ecran,'')) <= 12);
drop policy if exists visites_lecture on public.visites;
create policy visites_lecture on public.visites for select to authenticated using (public.is_admin());
grant insert on public.visites to anon, authenticated;
grant select on public.visites to authenticated;

-- Resume pour l'espace admin (calcule dans la base : rapide meme avec beaucoup de lignes).
create or replace function public.stats_visites(jours int default 30) returns jsonb
language plpgsql security definer set search_path = public as $function$
declare d0 timestamptz := now() - make_interval(days => greatest(1, least(jours, 365)));
begin
  if not public.is_admin() then raise exception 'reserve a l''administrateur'; end if;
  return jsonb_build_object(
    'jours', (select coalesce(jsonb_agg(x order by x.d), '[]'::jsonb) from (
        select (t at time zone 'Africa/Tunis')::date as d, count(distinct vid) as visiteurs, count(*) as vues,
               count(distinct vid) filter (where not connecte) as sans_compte
        from visites where t >= d0 group by 1) x),
    'total', (select jsonb_build_object('visiteurs', count(distinct vid), 'vues', count(*),
               'sans_compte', count(distinct vid) filter (where not connecte),
               'inscription', count(distinct vid) filter (where page = 'inscription')) from visites where t >= d0),
    'pages', (select coalesce(jsonb_agg(x), '[]'::jsonb) from (
        select page, count(*) as vues, count(distinct vid) as visiteurs from visites where t >= d0
        group by page order by 2 desc limit 15) x),
    'sources', (select coalesce(jsonb_agg(x), '[]'::jsonb) from (
        select coalesce(nullif(src,''), 'direct') as src, count(distinct vid) as visiteurs from visites where t >= d0
        group by 1 order by 2 desc limit 15) x),
    'origines', (select coalesce(jsonb_agg(x), '[]'::jsonb) from (
        select ref, count(distinct vid) as visiteurs from visites where t >= d0 and coalesce(ref,'') <> ''
        group by ref order by 2 desc limit 15) x),
    'campagnes', (select coalesce(jsonb_agg(x), '[]'::jsonb) from (
        select camp, count(distinct vid) as visiteurs from visites where t >= d0 and coalesce(camp,'') <> ''
        group by camp order by 2 desc limit 10) x),
    'ecrans', (select coalesce(jsonb_agg(x), '[]'::jsonb) from (
        select coalesce(ecran,'?') as ecran, count(distinct vid) as visiteurs from visites where t >= d0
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
