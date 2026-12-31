-- Publications Facebook / Instagram planifiées par l'administrateur (page admin « Publications »).
-- La liste des textes est dans data/publications.json (ajoutée par Claude à la demande de l'admin) ;
-- cette table garde, pour chaque publication, le choix de l'admin et son état :
--   planifie (date et heure choisies) → en_cours (le robot publie) → publie (vérifié sur Facebook et Instagram) ou erreur ;
--   supprime = l'admin ne veut pas la publier (elle disparaît de la liste).
-- Lecture et écriture : seulement l'administrateur. Le robot GitHub passe par la clé secrète (SUPABASE_SECRET_KEY).
create table if not exists public.publications(
  id text primary key,
  statut text not null default 'planifie' check (statut in ('planifie', 'en_cours', 'publie', 'erreur', 'supprime')),
  planifie_at timestamptz,
  publie_at timestamptz,
  fb_id text,
  ig_id text,
  lien_fb text,
  lien_ig text,
  erreur text,
  maj timestamptz not null default now()
);
alter table public.publications enable row level security;
drop policy if exists publications_admin on public.publications;
create policy publications_admin on public.publications for all to authenticated
  using (public.is_admin()) with check (public.is_admin());
grant select, insert, update, delete on public.publications to authenticated;
