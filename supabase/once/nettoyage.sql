-- Nettoyage ponctuel : inscriptions d'essai jamais finalisées (lien de validation non reçu, mot de passe jamais choisi,
-- aucune fiche dans accounts), créées depuis moins de 2 jours. Renvoie seulement le nombre supprimé.
with cibles as (
  select u.id from auth.users u
  where coalesce(u.raw_user_meta_data->>'needPass', '') = 'true'
    and u.created_at > now() - interval '2 days'
    and not exists (select 1 from public.accounts a where a.user_id = u.id or lower(a.email) = lower(u.email))
), sup as (delete from auth.users where id in (select id from cibles) returning id)
select count(*) as supprimes from sup;
