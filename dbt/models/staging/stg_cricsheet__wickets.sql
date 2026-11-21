-- One row per dismissal-type event. A delivery can carry more than one (e.g. a run-out
-- plus a retirement), so the grain is (match_id, innings_no, over_number, delivery_seq, wicket_seq).
with w as (
    select
        match_id,
        innings_no,
        over_number,
        delivery_seq,
        batter_name,
        non_striker_name,
        bowler_name,
        unnest(wickets)                 as w,
        generate_subscripts(wickets, 1) as wicket_seq
    from {{ ref('stg_cricsheet__deliveries') }}
    where wickets is not null
)

select
    match_id,
    innings_no,
    over_number,
    delivery_seq,
    wicket_seq,
    w.player_out                       as player_out_name,
    lower(trim(w.kind))                as dismissal_kind,
    bowler_name,
    w.player_out = batter_name         as is_striker_out,
    w.fielders[1].name                 as fielder1_name,
    coalesce(w.fielders[1].substitute, false) as fielder1_is_substitute,
    len(coalesce(w.fielders, []))      as n_fielders,
    w.fielders                         as fielders
from w
