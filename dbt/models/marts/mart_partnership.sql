-- Grain: one row per partnership: the same two batters at the crease, from when they came
-- together until a wicket, a retirement or the end of the innings.
-- wicket_no = the wicket the stand was for (1 = opening stand). A retirement starts a new
-- partnership for the same wicket, as on scorecards.
-- runs = every run while together, extras included (scorecard convention); balls = legal balls.
-- player1 / player2 are ordered by key, so a pair has one spelling.
-- Super-over innings excluded unless var include_super_overs = true.
with fd as (
    select * from {{ ref('fact_delivery') }}
    {% if not var('include_super_overs') %} where not is_super_over {% endif %}
),

d as (
    select
        match_key, innings_no, over_number, delivery_seq, batter_key, runs_total, runs_batter,
        is_legal_ball, n_dismissals,
        least(batter_key, non_striker_key)    as p1,
        greatest(batter_key, non_striker_key) as p2,
        coalesce(sum(n_dismissals) over (w rows between unbounded preceding and 1 preceding), 0) as wickets_before
    from fd
    window w as (partition by match_key, innings_no order by over_number, delivery_seq)
),

seg as (
    select *,
           sum(is_new) over (partition by match_key, innings_no order by over_number, delivery_seq) as partnership_no
    from (
        select *,
               case when lag(p1) over w is distinct from p1 or lag(p2) over w is distinct from p2
                    then 1 else 0 end as is_new
        from d
        window w as (partition by match_key, innings_no order by over_number, delivery_seq)
    )
),

p as (
    select
        match_key, innings_no, partnership_no,
        min(wickets_before) + 1                                      as wicket_no,
        any_value(p1)                                                as player1_key,
        any_value(p2)                                                as player2_key,
        sum(runs_total)                                              as runs,
        count(*) filter (where is_legal_ball)                        as balls,
        coalesce(sum(runs_batter) filter (where batter_key = p1), 0) as player1_runs,
        coalesce(sum(runs_batter) filter (where batter_key = p2), 0) as player2_runs,
        arg_max(n_dismissals, over_number * 1000 + delivery_seq) > 0 as ended_by_wicket
    from seg
    group by all
)

select
    p.match_key,
    p.innings_no,
    p.partnership_no,
    p.wicket_no,
    p.player1_key,
    p1.player_name                                        as player1_name,
    p.player2_key,
    p2.player_name                                        as player2_name,
    fi.batting_team_key,
    bt.team_name                                          as batting_team_name,
    bt.franchise_name                                     as batting_franchise_name,
    ctx.* exclude (match_key),
    p.runs,
    p.balls,
    p.player1_runs,
    p.player2_runs,
    p.ended_by_wicket
from p
join {{ ref('fact_innings') }} fi using (match_key, innings_no)
join {{ ref('mart_match_context') }} ctx using (match_key)
left join {{ ref('dim_player') }} p1 on p1.player_key = p.player1_key
left join {{ ref('dim_player') }} p2 on p2.player_key = p.player2_key
left join {{ ref('dim_team') }} bt on bt.team_key = fi.batting_team_key
