-- Re-links each source line-up (22 players under one source match ID) to the Cricsheet match it
-- really describes. Needed because the source's player-match rows for 2008-2013 drift away from
-- their match IDs, and 35 line-ups are copies of an earlier match.
--
-- Rule: the IPL match within +-45 days of the source date sharing the most players (names as
-- Cricsheet writes them); ties -> nearest date. When several line-ups claim the same match,
-- the closest in date keeps it and the rest are marked 'duplicate_lineup' and not used.
with src as (
    select distinct source_match_id, source_match_date, name_norm
    from {{ ref('stg_mssql__ipl_player_match') }}
),

ipl as (
    select mp.match_id, m.start_date, lower(mp.player_name) as name_norm
    from {{ ref('stg_cricsheet__match_players') }} mp
    join {{ ref('stg_cricsheet__matches') }} m using (match_id)
    where m.event_name like 'Indian Premier League%' and m.gender = 'male'
),

overlap as (
    select s.source_match_id, i.match_id,
           count(*)                                              as n_shared_players,
           abs(any_value(i.start_date) - any_value(s.source_match_date)) as day_gap
    from src s
    join ipl i
      on i.name_norm = s.name_norm
     and i.start_date between s.source_match_date - 45 and s.source_match_date + 45
    group by s.source_match_id, i.match_id
),

best as (
    select *
    from overlap
    qualify row_number() over (partition by source_match_id
                               order by n_shared_players desc, day_gap, (match_id = source_match_id) desc) = 1
),

ranked as (
    select *,
           row_number() over (partition by match_id
                              order by day_gap, n_shared_players desc, (match_id = source_match_id) desc) as claim_rank
    from best
)

select
    s.source_match_id,
    r.match_id                                                     as match_key,
    r.n_shared_players,
    r.day_gap,
    r.match_id = s.source_match_id                                 as is_same_id,
    case
        when r.match_id is null or r.n_shared_players < 16 then 'no_match'
        when r.claim_rank > 1 then 'duplicate_lineup'
        else 'linked'
    end                                                            as link_status
from (select distinct source_match_id from src) s
left join ranked r using (source_match_id)
