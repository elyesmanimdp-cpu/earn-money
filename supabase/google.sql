-- Alerte immédiate sur le téléphone (ntfy) quand un compte est créé avec Google.
-- Utilise la fonction alerte_ntfy déjà installée (appareils.sql) : le sujet secret n'est écrit nulle part ici.
-- Le message ne contient que le prénom, jamais l'adresse e-mail.
-- Sécurité : la fonction ne doit JAMAIS empêcher une inscription : toute erreur est avalée.
create or replace function public.alerte_inscrit_google() returns trigger
language plpgsql security definer set search_path = public as $function$
declare p text;
begin
  begin
    p := left(coalesce(nullif(new.raw_user_meta_data->>'given_name', ''), nullif(new.raw_user_meta_data->>'first_name', ''),
                       split_part(coalesce(new.raw_user_meta_data->>'full_name', new.raw_user_meta_data->>'name', ''), ' ', 1), ''), 30);
    perform public.alerte_ntfy('Earn Money : nouvel inscrit (Google)',
      'Nouvelle inscription avec Google' || case when p <> '' then ' : ' || p else '' end || '.');
  exception when others then
    null;
  end;
  return new;
end $function$;
revoke all on function public.alerte_inscrit_google() from public, anon, authenticated;

drop trigger if exists alerte_inscrit_google on auth.users;
create trigger alerte_inscrit_google after insert on auth.users
  for each row when (new.raw_app_meta_data->>'provider' = 'google')
  execute function public.alerte_inscrit_google();
