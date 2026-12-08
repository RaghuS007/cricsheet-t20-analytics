-- Grain: one row per delivery of a chase: the second regulation innings of a T20 or one-day
-- match with a target (DLS-revised where it applies). The state of the chase before and after
-- the ball: runs needed, balls left, wickets in hand. The dashboard's win-probability model is
-- fitted on these rows and scores them.
-- chasing_won: true / false; null for ties (even if a super over or bowl-out followed),
-- no results and awarded matches, which say nothing about the chase.
with m as (
    select
        fm.match_key, fm.chasing_team_key, fm.target_runs, fm.is_dls,
        floor(fm.target_overs)::int * dm.balls_per_over
          + round((fm.target_overs - floor(fm.target_overs)) * 10)::int    as balls_available,
        case when fm.result_type = 'win' and fm.decided_by <> 'awarded'
             then fm.winner_team_key = fm.chasing_team_key end             as chasing_won
    from {{ ref('fact_match') }} fm
    join {{ ref('dim_match') }} dm using (match_key)
    where fm.match_format in ('t20', 'odi')
      and fm.target_runs is not null and fm.target_overs is not null
),

d as (
    select
        fd.*, m.target_runs, m.balls_available, m.chasing_won, m.is_dls,
        sum(fd.runs_total) over w                as runs_after,
        sum(fd.n_dismissals) over w              as wickets_after
    from {{ ref('fact_delivery') }} fd
    join m on m.match_key = fd.match_key and m.chasing_team_key = fd.batting_team_key
    where fd.innings_no = 2 and not fd.is_super_over
    window w as (partition by fd.match_key order by fd.over_number, fd.delivery_seq
                 rows between unbounded preceding and current row)
)

select
    d.delivery_key,
    d.match_key,
    d.over_number,
    d.delivery_seq,
    d.legal_ball_in_innings,
    d.batter_key,
    d.non_striker_key,
    d.bowler_key,
    d.runs_total,
    d.runs_batter,
    d.is_legal_ball,
    d.n_dismissals,
    d.dismissal_kind,
    d.player_out_key,
    d.target_runs,
    d.balls_available,
    d.is_dls,
    d.chasing_won,
    d.target_runs - (d.runs_after - d.runs_total)                                      as runs_needed_before,
    d.target_runs - d.runs_after                                                        as runs_needed_after,
    greatest(d.balls_available - (d.legal_ball_in_innings - d.is_legal_ball::int), 0)   as balls_left_before,
    greatest(d.balls_available - d.legal_ball_in_innings, 0)                            as balls_left_after,
    greatest(10 - (d.wickets_after - d.n_dismissals), 0)                                as wickets_in_hand_before,
    greatest(10 - d.wickets_after, 0)                                                   as wickets_in_hand_after,
    ctx.* exclude (match_key)
from d
join {{ ref('mart_match_context') }} ctx using (match_key)
