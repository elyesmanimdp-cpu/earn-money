-- Questionnaire de satisfaction des clients : une ligne par réponse (à la 1re déconnexion, puis après 20 connexions).
-- Écriture : un client connecté n'écrit que pour lui-même. Lecture : seulement l'administrateur.
create table if not exists public.avis(
  id bigint generated always as identity primary key,
  t timestamptz not null default now(),
  uid uuid not null default auth.uid(),
  email text default lower(auth.jwt() ->> 'email'),   -- pour retrouver la fiche du client
  lu boolean not null default false,                   -- l'administrateur a vu la suggestion
  rang smallint not null,            -- 1 = première déconnexion, 20 = après 20 connexions
  globale smallint not null,         -- satisfaction globale, 1 à 5
  facilite smallint,                 -- facilité d'utilisation, 1 à 5
  infos smallint,                    -- qualité des informations (cours, analyses), 1 à 5
  recommande text,                   -- oui, peut-etre, non
  suggestion text                    -- idée d'amélioration (facultatif)
);
create index if not exists avis_t on public.avis(t desc);
alter table public.avis enable row level security;
drop policy if exists avis_ecriture on public.avis;
create policy avis_ecriture on public.avis for insert to authenticated
  with check (uid = auth.uid() and lu = false and rang in (1, 20) and globale between 1 and 5
              and (facilite is null or facilite between 1 and 5) and (infos is null or infos between 1 and 5)
              and coalesce(recommande, 'oui') in ('oui', 'peut-etre', 'non') and length(coalesce(suggestion, '')) <= 600);
drop policy if exists avis_lecture on public.avis;
create policy avis_lecture on public.avis for select to authenticated using (public.is_admin());
grant insert on public.avis to authenticated;
grant select on public.avis to authenticated;
drop policy if exists avis_maj on public.avis;
create policy avis_maj on public.avis for update to authenticated using (public.is_admin()) with check (public.is_admin());
grant update (lu) on public.avis to authenticated;
