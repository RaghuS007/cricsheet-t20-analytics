-- Shared match context for marts (keys + human-readable names), one row per match.
-- Denormalised names make marts directly usable by the dashboard and by the
-- text-to-SQL assistant without five joins per question.
{{ config(materialized='view') }}

select
    fm.match_key,
    fm.date_key,
    dm.start_date,
    fm.season_key,
    ds.season_start_year,
    fm.competition_key,
    dc.competition_name,
    dc.competition_short_name,
    dc.competition_type,
    fm.venue_key,
    dv.venue_name,
    dv.city                as venue_city,
    fm.gender,
    fm.match_type,
    fm.match_format,
    fm.team_type,
    -- ICC full member on either side (seeds/full_members.csv); false for domestic cricket
    fm.team_type = 'international' and exists (
        select 1 from {{ ref('dim_team') }} t join {{ ref('full_members') }} f on f.team_name = t.team_name
        where t.team_key in (fm.team1_key, fm.team2_key)
    ) as involves_full_member
from {{ ref('fact_match') }} fm
join {{ ref('dim_match') }} dm using (match_key)
join {{ ref('dim_season') }} ds on ds.season_key = fm.season_key
join {{ ref('dim_competition') }} dc on dc.competition_key = fm.competition_key
join {{ ref('dim_venue') }} dv on dv.venue_key = fm.venue_key
