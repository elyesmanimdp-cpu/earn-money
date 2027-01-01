-- Essai public de la voix Labo Plus (page essai-voix.html, sans connexion).
-- On garde UNIQUEMENT les phrases mal comprises : aucune donnée personnelle, aucun enregistrement audio.
-- Écriture : tout visiteur peut ajouter une ligne, avec des limites strictes. Lecture : seulement l'administrateur.
create table if not exists public.essai_voix(
  id bigint generated always as identity primary key,
  t timestamptz not null default now(),
  ordre smallint not null,          -- numéro de l'ordre dans la liste (1 à 19)
  attendu text not null,            -- l'ordre à dire
  entendu text not null,            -- ce que l'outil a compris
  autres text[] default '{}',       -- autres hypothèses de la reconnaissance
  session text,                     -- numéro au hasard de l'essai, sans lien avec la personne
  appareil text,                    -- mobile ou ordinateur
  traite boolean not null default false   -- l'administrateur a déjà mis ce mot dans le dictionnaire
);
create index if not exists essai_voix_t on public.essai_voix(t desc);
alter table public.essai_voix enable row level security;

-- Limite anti-abus : 600 lignes par heure pour tout le site (lecture par une fonction réservée).
create or replace function public.essai_voix_place() returns boolean
language sql security definer set search_path = public as $$
  select count(*) < 600 from public.essai_voix where t > now() - interval '1 hour'
$$;
revoke all on function public.essai_voix_place() from public;
grant execute on function public.essai_voix_place() to anon, authenticated;

drop policy if exists essai_voix_ecriture on public.essai_voix;
create policy essai_voix_ecriture on public.essai_voix for insert to anon, authenticated
  with check (ordre between 1 and 19 and traite = false
              and length(attendu) <= 200 and length(entendu) <= 300
              and coalesce(array_length(autres, 1), 0) <= 4
              and length(coalesce(session, '')) <= 32 and coalesce(appareil, 'ordinateur') in ('mobile', 'ordinateur')
              and public.essai_voix_place());
drop policy if exists essai_voix_lecture on public.essai_voix;
create policy essai_voix_lecture on public.essai_voix for select to authenticated using (public.is_admin());
drop policy if exists essai_voix_maj on public.essai_voix;
create policy essai_voix_maj on public.essai_voix for update to authenticated using (public.is_admin()) with check (public.is_admin());
grant insert on public.essai_voix to anon, authenticated;
grant select on public.essai_voix to authenticated;
grant update (traite) on public.essai_voix to authenticated;

-- L'administrateur peut supprimer des phrases de test (bouton « Supprimer » de la page admin).
drop policy if exists essai_voix_suppr on public.essai_voix;
create policy essai_voix_suppr on public.essai_voix for delete to authenticated using (public.is_admin());
grant delete on public.essai_voix to authenticated;
