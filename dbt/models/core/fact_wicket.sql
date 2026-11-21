-- Grain: one row per dismissal-type event (a delivery can hold more than one).
-- Needed because fact_delivery keeps only the first wicket of a delivery, and fielding
-- credit (catches, run-outs, stumpings) lives here.
with people as (
    select match_id, person_name, person_id from {{ ref('stg_cricsheet__match_people') }}
)

select
    {{ skey(['w.match_id', 'w.innings_no', 'w.over_number', 'w.delivery_seq', 'w.wicket_seq']) }} as wicket_key,
    {{ skey(['w.match_id', 'w.innings_no', 'w.over_number', 'w.delivery_seq']) }}                 as delivery_key,
    w.match_id                                     as match_key,
    w.innings_no,
    w.over_number,
    w.delivery_seq,
    w.wicket_seq,
    fd.date_key,
    fd.season_key,
    fd.competition_key,
    fd.venue_key,
    fd.batting_team_key,
    fd.bowling_team_key,
    fd.gender,
    fd.phase,
    fd.is_super_over,
    fd.legal_ball_in_innings,
    po.person_id                                   as player_out_key,
    pb.person_id                                   as bowler_key,
    pf.person_id                                   as fielder_key,
    w.fielder1_is_substitute                       as is_fielder_substitute,
    w.n_fielders,
    w.dismissal_kind,
    w.is_striker_out,
    coalesce(k.is_bowler_wicket, false)            as is_bowler_wicket,
    coalesce(k.is_batter_dismissal, false)         as is_batter_dismissal,
    coalesce(k.is_fielder_credit, false) and w.dismissal_kind <> 'caught and bowled'
                                                   as is_fielder_credit
from {{ ref('stg_cricsheet__wickets') }} w
join {{ ref('fact_delivery') }} fd
    on fd.match_key = w.match_id and fd.innings_no = w.innings_no
   and fd.over_number = w.over_number and fd.delivery_seq = w.delivery_seq
left join {{ ref('dismissal_kinds') }} k on k.dismissal_kind = w.dismissal_kind
left join people po on po.match_id = w.match_id and po.person_name = w.player_out_name
left join people pb on pb.match_id = w.match_id and pb.person_name = w.bowler_name
left join people pf on pf.match_id = w.match_id and pf.person_name = w.fielder1_name
