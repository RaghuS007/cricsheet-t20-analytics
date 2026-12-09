-- Grain: player. Career markers for scouting: international and IPL appearances (any format,
-- from the listed XIs), and first / last season in the data. A player with no international match
-- here is uncapped, except that Cricsheet withholds every Afghanistan men's match (and their domestic
-- cricket), so players listed with country Afghanistan count as capped (is_capped); Afghan players
-- with no country on record still show as uncapped.
select
    b.player_key,
    any_value(p.player_name)                                                    as player_name,
    any_value(p.gender)                                                         as gender,
    any_value(p.birth_year)                                                     as birth_year,
    any_value(p.inferred_role)                                                  as role,
    any_value(p.latest_team_name)                                               as latest_team,
    count(distinct b.match_key) filter (where m.team_type = 'international')    as international_matches,
    count(distinct b.match_key) filter (where m.competition_short_name = 'IPL') as ipl_matches,
    count(distinct b.match_key) filter (where m.team_type = 'international') > 0
        or coalesce(any_value(p.country), '') = 'Afghanistan'                   as is_capped,
    min(m.season_start_year)                                                    as first_season,
    max(m.season_start_year)                                                    as last_season
from {{ ref('bridge_match_player') }} b
join {{ ref('mart_match_context') }} m on m.match_key = b.match_key
left join {{ ref('dim_player') }} p on p.player_key = b.player_key
group by b.player_key
