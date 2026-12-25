-- Bourse en direct : lecture des instantanés réservée aux abonnés Pro (et à l'administrateur).
-- Avant : tout utilisateur connecté pouvait lire la table, même sans abonnement Pro.
-- Retour en arrière : drop policy cours_seance_lecture on public.cours_seance;
--   create policy cours_seance_lecture on public.cours_seance for select to authenticated using (true);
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
notify pgrst, 'reload schema';
