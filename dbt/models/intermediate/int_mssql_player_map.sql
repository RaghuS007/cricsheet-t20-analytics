-- Maps each source player (team IPL database) to a Cricsheet player_key.
-- Names are compared only *within a re-linked match* (~22 candidates), never across the whole
-- register, so 'Y Rao' can't be confused with another Rao. Per match: exact name (Cricsheet name,
-- unique name, any alternative name) first; otherwise the closest unclaimed name in that match
-- with the same surname or Jaro-Winkler >= 0.9. Each match is a vote; the player_key with most
-- votes wins, accepted when it has >= 60% of the player's matches.
with rows_ as (
    select l.match_key, p.source_player_id, p.name_norm
    from {{ ref('stg_mssql__ipl_player_match') }} p
    join {{ ref('int_mssql_match_link') }} l using (source_match_id)
    where l.link_status = 'linked'
),

names as (
    select person_id, lower(name) as name_norm from {{ ref('stg_cricsheet__people') }}
    union
    select person_id, lower(unique_name) from {{ ref('stg_cricsheet__people') }} where unique_name is not null
    union
    select person_id, lower(alt_name) from {{ ref('stg_cricsheet__person_names') }}
    union
    select distinct player_id, lower(player_name) from {{ ref('stg_cricsheet__match_players') }}
),

cand as (
    select mp.match_id as match_key, mp.player_id as player_key, n.name_norm
    from {{ ref('stg_cricsheet__match_players') }} mp
    join names n on n.person_id = mp.player_id
    where mp.match_id in (select match_key from rows_)
),

exact as (
    select distinct r.match_key, r.source_player_id, c.player_key
    from rows_ r join cand c on c.match_key = r.match_key and c.name_norm = r.name_norm
),

unmatched as (
    select r.* from rows_ r
    where not exists (select 1 from exact e where e.match_key = r.match_key and e.source_player_id = r.source_player_id)
),

fuzzy_scored as (
    select u.match_key, u.source_player_id, c.player_key,
           max(jaro_winkler_similarity(u.name_norm, c.name_norm))                    as score,
           bool_or(split_part(u.name_norm, ' ', -1) = split_part(c.name_norm, ' ', -1)) as same_surname
    from unmatched u
    join cand c on c.match_key = u.match_key
    where not exists (select 1 from exact e where e.match_key = u.match_key and e.player_key = c.player_key)
    group by u.match_key, u.source_player_id, c.player_key
),

fuzzy as (
    select * from fuzzy_scored
    where same_surname or score >= 0.9
    qualify row_number() over (partition by match_key, source_player_id
                               order by same_surname desc, score desc) = 1
),

votes as (
    select match_key, source_player_id, player_key, 'exact' as how from exact
    union all
    select match_key, source_player_id, player_key, 'fuzzy' from fuzzy
),

tally as (
    select source_player_id, player_key, count(*) as n_votes,
           count(*) filter (where how = 'exact') as n_exact
    from votes group by all
),

totals as (
    select source_player_id, count(distinct match_key) as n_matches from rows_ group by 1
),

top as (
    select t.*, tt.n_matches, round(t.n_votes / tt.n_matches, 3) as vote_share
    from tally t join totals tt using (source_player_id)
    qualify row_number() over (partition by source_player_id order by n_votes desc, n_exact desc) = 1
)

select
    source_player_id,
    player_key,
    n_votes,
    n_matches,
    vote_share,
    case when n_exact = n_votes then 'exact' when n_exact = 0 then 'fuzzy' else 'mixed' end as match_method,
    vote_share >= 0.6
      -- one source player per Cricsheet player: the better-supported one wins
      and row_number() over (partition by player_key, vote_share >= 0.6 order by n_votes desc) = 1
                                                                                     as is_accepted
from top
