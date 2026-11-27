-- Each Cricsheet match is described by at most one source line-up, and each Cricsheet player
-- by at most one accepted source player.
select 'match' as what, match_key as k from {{ ref('int_mssql_match_link') }}
where link_status = 'linked' group by match_key having count(*) > 1
union all
select 'player', player_key from {{ ref('int_mssql_player_map') }}
where is_accepted group by player_key having count(*) > 1
