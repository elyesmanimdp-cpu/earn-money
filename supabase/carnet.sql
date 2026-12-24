-- Carnet d'ordres (meilleur prix et quantité à l'achat et à la vente) relevé sur Tunisie Valeurs pendant la séance.
-- Un relevé = une ligne : toute la page « Continu » et « Fixing » dans rows (jsonb).
-- Écriture : seulement la fonction « carnet » (clé de service). Lecture : privée (administrateur, via le tableau de bord Supabase).
create table if not exists public.carnet_seance(
  id bigint generated always as identity primary key,
  jour date not null,
  at timestamptz not null default now(),
  maj text,
  rows jsonb not null
);
create index if not exists carnet_seance_jour_at on public.carnet_seance(jour, at desc);
alter table public.carnet_seance enable row level security;
-- aucune politique de lecture : les utilisateurs de l'application ne voient pas cette table
grant select, insert, delete on public.carnet_seance to service_role;
notify pgrst, 'reload schema';
