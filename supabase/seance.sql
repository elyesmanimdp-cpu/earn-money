-- Bourse en séance : instantanés des cours pris toutes les 5 minutes pendant la séance.
-- Écriture : seulement la fonction « seance » (clé de service). Lecture : abonnés Pro et administrateur (fonction is_pro).
create table if not exists public.cours_seance(
  id bigint generated always as identity primary key,
  jour date not null,
  at timestamptz not null default now(),
  rows jsonb not null
);
create index if not exists cours_seance_jour_at on public.cours_seance(jour, at desc);
alter table public.cours_seance enable row level security;
create or replace function public.is_pro() returns boolean
language sql stable security definer set search_path = public as $$
  select public.is_admin()
      or exists (select 1 from public.accounts a
                 where a.user_id = auth.uid()
                   and coalesce(a.data->>'plan', '') = 'pro'
                   and coalesce(a.data->>'blocked', 'false') <> 'true');
$$;
revoke all on function public.is_pro() from public, anon;
grant execute on function public.is_pro() to authenticated;

drop policy if exists cours_seance_lecture on public.cours_seance;
create policy cours_seance_lecture on public.cours_seance for select to authenticated using (public.is_pro());
grant select on public.cours_seance to authenticated;
grant select, insert, delete on public.cours_seance to service_role;
notify pgrst, 'reload schema';
