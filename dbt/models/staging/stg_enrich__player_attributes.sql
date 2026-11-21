-- One row per identified player: Wikidata + Wikipedia attributes side by side, already
-- normalised in Python (src/cricket/enrich/normalize.py). Precedence is decided in dim_player.
select
    i.player_key,
    i.wikidata_qid,
    i.match_method                    as enrichment_method,
    i.confidence                      as enrichment_confidence,
    w.label                           as wikidata_label,
    w.dob                             as wd_dob,
    w.dob_precision                   as wd_dob_precision,
    coalesce(w.dob_conflict, false)   as wd_dob_conflict,
    w.gender                          as wd_gender,
    w.sport_countries                 as wd_sport_countries,
    w.citizenships                    as wd_citizenships,
    w.batting_hand                    as wd_batting_hand,
    w.bowling_arm                     as wd_bowling_arm,
    w.bowling_type                    as wd_bowling_type,
    w.bowling_style                   as wd_bowling_style,
    w.playing_role                    as wd_role,
    w.playing_role_detail             as wd_role_detail,
    w.enwiki_title,
    b.source_url                      as wikipedia_url,
    b.birth_date                      as wp_birth_date,
    b.batting_hand                    as wp_batting_hand,
    b.bowling_arm                     as wp_bowling_arm,
    b.bowling_type                    as wp_bowling_type,
    b.bowling_style                   as wp_bowling_style,
    b.bowling_raw                     as wp_bowling_raw,
    b.playing_role                    as wp_role,
    b.playing_role_detail             as wp_role_detail
from {{ source('enrich', 'player_identity') }} i
left join {{ source('enrich', 'wikidata_person') }} w using (wikidata_qid)
left join {{ source('enrich', 'wikipedia_infobox') }} b on b.enwiki_title = w.enwiki_title
