-- Grain: one ball faced (wides excluded; super overs excluded). streak = how many dot balls in a row
-- (no runs off the bat) this batter had faced immediately before this ball, in this innings.
-- Feeds mart_dot_pressure and mart_dot_streak_curve.
with b as (
    select
        match_key, innings_no, phase, batter_key, bowler_key, batting_team_key, bowling_team_key,
        runs_batter,
        runs_batter = 0              as is_dot,
        runs_batter >= 4             as is_boundary,
        is_striker_dismissed         as is_out,
        row_number() over (partition by match_key, innings_no, batter_key
                           order by over_number, delivery_seq) as rn
    from {{ ref('fact_delivery') }}
    where is_ball_faced and not is_super_over
)

select
    b.* exclude (rn),
    rn - 1 - coalesce(max(case when not is_dot then rn end) over (
        partition by match_key, innings_no, batter_key order by rn
        rows between unbounded preceding and 1 preceding), 0) as streak
from b
