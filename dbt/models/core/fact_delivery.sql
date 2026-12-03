-- Grain: one row per delivery bowled, legal or not (~3.4M rows).
--
-- Counting rules (the ones most often got wrong):
--   is_legal_ball        : not a wide and not a no-ball -> counts toward the over / bowler's balls
--   is_ball_faced        : not a wide (a no-ball IS faced by the batter)
--   bowler_runs_conceded : runs off the bat + wides + no-balls (byes, leg-byes and penalties are
--                          not charged to the bowler)
--   is_four / is_six     : runs_batter = 4/6 and not flagged non_boundary (all-run fours)
--   dots                 : team dot = legal ball with 0 total; batter dot = faced ball with 0 off
--                          the bat; bowler dot = legal ball with 0 charged to the bowler
{{ config(materialized='incremental', unique_key='match_key', incremental_strategy='delete+insert',
          post_hook="{{ delete_removed_matches('match_key') }}") }}

with d as (
    select * from {{ ref('stg_cricsheet__deliveries') }}
    where true {{ changed_since_last_build('source_updated_at') }}
),

people as (
    select match_id, person_name, person_id from {{ ref('stg_cricsheet__match_people') }}
),

m as (
    select match_id, gender, match_type, match_format, team_type, season_label, start_date
    from {{ ref('stg_cricsheet__matches') }}
)

select
    {{ skey(['d.match_id', 'd.innings_no', 'd.over_number', 'd.delivery_seq']) }} as delivery_key,
    d.match_id                                                as match_key,
    d.innings_no,
    ic.innings_seq,
    d.over_number,
    d.delivery_seq,
    sum(case when d.extras_wides = 0 and d.extras_noballs = 0 then 1 else 0 end)
        over (partition by d.match_id, d.innings_no order by d.over_number, d.delivery_seq
              rows between unbounded preceding and current row) as legal_ball_in_innings,

    -- conformed dimension keys
    cast(strftime(m.start_date, '%Y%m%d') as integer)         as date_key,
    m.season_label                                            as season_key,
    c.competition_key,
    v.venue_key,
    ic.batting_team_key,
    ic.bowling_team_key,
    pb.person_id                                              as batter_key,
    pn.person_id                                              as non_striker_key,
    pw.person_id                                              as bowler_key,

    -- degenerate dimensions (cheap filters for the dashboard)
    m.gender,
    m.match_type,
    m.match_format,
    m.team_type,
    ic.is_super_over,
    case
        when ic.is_super_over then 'super_over'
        when ic.scheduled_overs is null then 'none'          -- multi-day: no overs limit, no phases
        when d.over_number <= ic.powerplay_last_over then 'powerplay'
        when d.over_number >= ic.death_first_over then 'death'
        else 'middle'
    end                                                       as phase,

    -- measures
    d.runs_batter,
    d.runs_extras,
    d.runs_total,
    d.extras_wides,
    d.extras_noballs,
    d.extras_byes,
    d.extras_legbyes,
    d.extras_penalty,
    d.is_non_boundary,
    (d.extras_wides = 0 and d.extras_noballs = 0)             as is_legal_ball,
    (d.extras_wides = 0)                                      as is_ball_faced,
    d.runs_batter + d.extras_wides + d.extras_noballs         as bowler_runs_conceded,
    (d.runs_batter = 4 and not d.is_non_boundary)             as is_four,
    (d.runs_batter = 6 and not d.is_non_boundary)             as is_six,
    (d.extras_wides = 0 and d.extras_noballs = 0 and d.runs_total = 0)          as is_dot_ball,
    (d.extras_wides = 0 and d.runs_batter = 0)                                  as is_batter_dot,
    (d.extras_wides = 0 and d.extras_noballs = 0
        and d.runs_batter + d.extras_wides + d.extras_noballs = 0)              as is_bowler_dot,

    -- wickets (detail per event in fact_wicket)
    coalesce(w.n_wicket_events, 0)                            as n_wicket_events,
    coalesce(w.n_dismissals, 0)                               as n_dismissals,
    coalesce(w.n_bowler_wickets, 0)                           as n_bowler_wickets,
    coalesce(w.n_dismissals, 0) > 0                           as is_wicket,
    coalesce(w.is_striker_dismissed, false)                   as is_striker_dismissed,
    po.person_id                                              as player_out_key,
    w.first_dismissal_kind                                    as dismissal_kind,
    d.review is not null                                      as has_review,
    d.source_updated_at
from d
join m using (match_id)
join {{ ref('int_innings_context') }} ic
    on ic.match_id = d.match_id and ic.innings_no = d.innings_no
join {{ ref('int_match_venues') }} v on v.match_id = d.match_id
join {{ ref('int_match_competitions') }} c on c.match_id = d.match_id
left join people pb on pb.match_id = d.match_id and pb.person_name = d.batter_name
left join people pn on pn.match_id = d.match_id and pn.person_name = d.non_striker_name
left join people pw on pw.match_id = d.match_id and pw.person_name = d.bowler_name
left join {{ ref('int_delivery_wickets') }} w
    on w.match_id = d.match_id and w.innings_no = d.innings_no
   and w.over_number = d.over_number and w.delivery_seq = d.delivery_seq
left join people po on po.match_id = d.match_id and po.person_name = w.first_player_out_name
