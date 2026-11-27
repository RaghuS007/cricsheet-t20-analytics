-- Attributes inferred from the ball-by-ball data itself: the fallback when no external source
-- has a value, and a sanity check against the sources that do.
--   wicket-keeper : made stumpings (only a keeper can stump)
--   bowls         : bowled in >= 60% of matches, >= 12 legal balls per match bowled
--   bats          : averages >= 15 runs per batting innings
--   role          : keeper > all-rounder (bowls and bats) > bowler > batter
-- Also: the international side a player represented most (their cricket "country").
with matches as (
    select player_key, count(distinct match_key) as matches
    from {{ ref('bridge_match_player') }}
    group by 1
),

bowl as (
    select bowler_key as player_key,
           count(distinct match_key)                         as matches_bowled,
           count(*) filter (where is_legal_ball)             as legal_balls
    from {{ ref('fact_delivery') }}
    where not is_super_over
    group by 1
),

bat as (
    select batter_key as player_key,
           count(distinct match_key || '-' || innings_no)    as batting_innings,
           sum(runs_batter)                                  as runs
    from {{ ref('fact_delivery') }}
    where not is_super_over
    group by 1
),

keeping as (
    select fielder_key as player_key, count(*) as stumpings
    from {{ ref('fact_wicket') }}
    where dismissal_kind = 'stumped' and fielder_key is not null
    group by 1
),

intl as (
    select b.player_key, t.team_name, count(*) as n
    from {{ ref('bridge_match_player') }} b
    join {{ ref('dim_team') }} t using (team_key)
    where t.team_type = 'international'
      -- invitational sides (ICC World XI, Asia XI, ...) are not a player's country
      and not regexp_matches(t.team_name, '\bXI\b')
    group by all
),

intl_top as (
    select player_key, arg_max(team_name, n) as international_team
    from intl
    group by 1
),

combined as (
    select
        m.player_key,
        m.matches,
        coalesce(bw.matches_bowled, 0)                             as matches_bowled,
        coalesce(bw.legal_balls, 0)                                as legal_balls_bowled,
        coalesce(bt.batting_innings, 0)                            as batting_innings,
        coalesce(bt.runs, 0)                                       as runs,
        coalesce(k.stumpings, 0)                                   as stumpings,
        coalesce(bw.matches_bowled, 0) >= 0.6 * m.matches
            and {{ safe_div('coalesce(bw.legal_balls, 0)', 'coalesce(bw.matches_bowled, 0)') }} >= 12
                                                                   as is_regular_bowler,
        coalesce({{ safe_div('coalesce(bt.runs, 0)', 'coalesce(bt.batting_innings, 0)') }}, 0) >= 15
                                                                   as is_run_scorer
    from matches m
    left join bowl bw using (player_key)
    left join bat bt using (player_key)
    left join keeping k using (player_key)
)

select
    c.*,
    case
        when c.stumpings >= 1 then 'wicket-keeper'
        when c.is_regular_bowler and c.is_run_scorer then 'all-rounder'
        when c.is_regular_bowler then 'bowler'
        else 'batter'
    end                                 as inferred_role,
    it.international_team
from combined c
left join intl_top it using (player_key)
