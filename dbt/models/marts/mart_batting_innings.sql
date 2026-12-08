-- Grain: one row per batter per innings (anyone who walked out, even for 0 balls).
-- Super-over innings excluded unless var include_super_overs = true.
with fd as (
    select * from {{ ref('fact_delivery') }}
    {% if not var('include_super_overs') %} where not is_super_over {% endif %}
),

seq as (
    select
        match_key, innings_no, batter_key, non_striker_key, over_number,
        row_number() over (partition by match_key, innings_no order by over_number, delivery_seq) as rn,
        -- team wickets that fell before this delivery (retired hurt is not a wicket)
        coalesce(sum(n_dismissals) over (partition by match_key, innings_no order by over_number, delivery_seq
                                         rows between unbounded preceding and 1 preceding), 0) as wickets_before
    from fd
),

-- batting position = order of first appearance at either end (striker before non-striker);
-- entry over / wickets down = the state of the innings at that first appearance
appear as (
    select match_key, innings_no, player_key, entry_over, entry_wickets_down,
           row_number() over (partition by match_key, innings_no order by first_seen) as batting_position
    from (
        select match_key, innings_no, player_key, min(ord) as first_seen,
               arg_min(over_number, ord) as entry_over, arg_min(wickets_before, ord) as entry_wickets_down
        from (
            select match_key, innings_no, batter_key as player_key, rn * 2 as ord, over_number, wickets_before
            from seq
            union all
            select match_key, innings_no, non_striker_key, rn * 2 + 1, over_number, wickets_before from seq
        )
        group by all
    )
),

bat as (
    select
        match_key, innings_no, batter_key as player_key,
        sum(runs_batter)                         as runs,
        count(*) filter (where is_ball_faced)    as balls_faced,
        count(*) filter (where is_four)          as fours,
        count(*) filter (where is_six)           as sixes,
        count(*) filter (where is_batter_dot)    as dot_balls
    from fd
    group by all
),

outs as (
    select match_key, innings_no, player_out_key as player_key,
           arg_min(dismissal_kind, legal_ball_in_innings) as dismissal_kind,
           arg_min(bowler_key, legal_ball_in_innings) filter (where is_bowler_wicket) as dismissed_by_bowler_key
    from {{ ref('fact_wicket') }}
    where is_batter_dismissal
    {% if not var('include_super_overs') %} and not is_super_over {% endif %}
    group by all
)

select
    a.match_key,
    a.innings_no,
    a.player_key,
    p.player_name,
    fi.batting_team_key,
    bt.team_name                                          as batting_team_name,
    bt.franchise_name                                     as batting_franchise_name,
    fi.bowling_team_key,
    ot.team_name                                          as bowling_team_name,
    ctx.* exclude (match_key),
    a.batting_position,
    a.entry_over,
    a.entry_wickets_down,
    coalesce(b.runs, 0)                                   as runs,
    coalesce(b.balls_faced, 0)                            as balls_faced,
    coalesce(b.fours, 0)                                  as fours,
    coalesce(b.sixes, 0)                                  as sixes,
    coalesce(b.dot_balls, 0)                              as dot_balls,
    o.player_key is not null                              as is_out,
    o.dismissal_kind,
    o.dismissed_by_bowler_key,
    {{ safe_div('coalesce(b.runs, 0)', 'coalesce(b.balls_faced, 0)', 100) }} as strike_rate,
    coalesce(b.runs, 0) between 50 and 99                 as is_fifty,
    coalesce(b.runs, 0) >= 100                            as is_hundred,
    coalesce(b.runs, 0) = 0 and o.player_key is not null  as is_duck
from appear a
left join bat b using (match_key, innings_no, player_key)
left join outs o using (match_key, innings_no, player_key)
join {{ ref('fact_innings') }} fi using (match_key, innings_no)
join {{ ref('mart_match_context') }} ctx using (match_key)
left join {{ ref('dim_player') }} p on p.player_key = a.player_key
left join {{ ref('dim_team') }} bt on bt.team_key = fi.batting_team_key
left join {{ ref('dim_team') }} ot on ot.team_key = fi.bowling_team_key
