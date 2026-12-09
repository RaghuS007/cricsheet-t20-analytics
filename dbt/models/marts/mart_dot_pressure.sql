-- Grain: player x innings x phase x role (batting / bowling). Runs of dot balls, from the batter's
-- side: a ball is "stuck" when it is at least the third dot in a row the batter has faced
-- (int_faced_streak). Batting: how often the batter gets stuck. Bowling: how often the bowler's
-- balls keep a batter stuck (the earlier dots may have come from the other bowler).
-- pressure_balls / pressure_outs: balls faced after 3+ dots in a row, and dismissals on them.
-- exp_stuck_balls: what an average player would have from the same balls, at the stuck rate of the
-- same role x gender x format x competition x season x phase (so openers, finishers and leagues
-- compare fairly). Counts are additive; compute percentages after filtering.
with r as (
{% for role, who, own in [('batting', 'batter_key', 'batting_team_key'), ('bowling', 'bowler_key', 'bowling_team_key')] %}
select
    s.match_key, s.innings_no, s.{{ who }} as player_key, any_value(p.player_name) as player_name, s.phase,
    '{{ role }}' as role, any_value(t.franchise_name) as franchise_name,
    count(*)                                          as balls,
    count(*) filter (where s.is_dot)                  as dots,
    count(*) filter (where s.is_dot and s.streak >= 2) as stuck_balls,
    count(*) filter (where s.streak >= 3)             as pressure_balls,
    count(*) filter (where s.streak >= 3 and s.is_out) as pressure_outs,
    count(*) filter (where s.is_out)                  as outs,
    sum(s.runs_batter)                                as runs
from {{ ref('int_faced_streak') }} s
left join {{ ref('dim_player') }} p on p.player_key = s.{{ who }}
left join {{ ref('dim_team') }} t on t.team_key = s.{{ own }}
group by s.match_key, s.innings_no, s.{{ who }}, s.phase
{% if not loop.last %}union all{% endif %}
{% endfor %}
)
select r.*,
    r.balls * sum(r.stuck_balls) over c / nullif(sum(r.balls) over c, 0) as exp_stuck_balls
from r
join {{ ref('mart_match_context') }} m on m.match_key = r.match_key
window c as (partition by r.role, m.gender, m.match_format, m.competition_key, m.season_key, r.phase)
