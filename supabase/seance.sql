-- Bourse en séance : instantanés des cours pris toutes les 5 minutes pendant la séance.
-- Écriture : seulement la fonction « seance » (clé de service). Lecture : les utilisateurs connectés.
create table if not exists public.cours_seance(
  id bigint generated always as identity primary key,
  jour date not null,
  at timestamptz not null default now(),
  rows jsonb not null
);
create index if not exists cours_seance_jour_at on public.cours_seance(jour, at desc);
alter table public.cours_seance enable row level security;
drop policy if exists cours_seance_lecture on public.cours_seance;
create policy cours_seance_lecture on public.cours_seance for select to authenticated using (true);
grant select on public.cours_seance to authenticated;
grant select, insert, delete on public.cours_seance to service_role;
notify pgrst, 'reload schema';
