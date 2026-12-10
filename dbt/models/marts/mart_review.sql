-- Grain: one row per DRS review (int_review) with the teams, who reviewed and the match context.
-- Reviews are recorded for most men's Tests since 2015 but only some limited-overs matches.
-- technical failures are kept (decision 'technical failure'); count them out of success rates.
select
    r.*,
    fi.batting_team_key,
    bt.team_name                                as batting_team_name,
    fi.bowling_team_key,
    ft.team_name                                as bowling_team_name,
    r.review_by_name = bt.team_name             as is_batting_review,
    d.dismissal_kind,
    m.* exclude (match_key)
from {{ ref('int_review') }} r
join {{ ref('fact_innings') }} fi on fi.match_key = r.match_key and fi.innings_no = r.innings_no
join {{ ref('mart_match_context') }} m on m.match_key = r.match_key
left join {{ ref('dim_team') }} bt on bt.team_key = fi.batting_team_key
left join {{ ref('dim_team') }} ft on ft.team_key = fi.bowling_team_key
left join {{ ref('fact_delivery') }} d
    on d.match_key = r.match_key and d.innings_no = r.innings_no
   and d.over_number = r.over_number and d.delivery_seq = r.delivery_seq
