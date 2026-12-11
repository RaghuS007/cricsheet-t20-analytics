-- One row per person who played (listed in a team or took the field as a substitute fielder).
-- player_key = Cricsheet registry identifier: stable across name spellings and teams.
--
-- Demographics (Phase 3). For every attribute, the first available source wins:
--   seeds/player_overrides.csv  >  team IPL database (SQL Server)  >  Wikipedia infobox  >  Wikidata
--   >  inferred from Cricsheet data
-- and a *_source column records which one was used ('team_ipl_db' for the SQL Server source).
-- Country is the exception: what Cricsheet observed (international team) beats the team database.
with appearances as (
    select p.match_id, p.player_id as person_id, p.team_name, m.gender, m.start_date
    from {{ ref('stg_cricsheet__match_players') }} p
    join {{ ref('stg_cricsheet__matches') }} m using (match_id)
    union all
    -- substitute fielders who are not in the listed XI
    select w.match_id, mp.person_id, null, m.gender, m.start_date
    from {{ ref('stg_cricsheet__wickets') }} w
    join {{ ref('stg_cricsheet__match_people') }} mp
      on mp.match_id = w.match_id and mp.person_name = w.fielder1_name
    join {{ ref('stg_cricsheet__matches') }} m on m.match_id = w.match_id
    where w.fielder1_is_substitute
),

agg as (
    select
        person_id,
        mode(gender)                                              as gender,
        min(start_date)                                           as first_match_date,
        max(start_date)                                           as last_match_date,
        count(distinct match_id)                                  as n_matches,
        arg_max(team_name, start_date) filter (where team_name is not null) as latest_team_name,
        list(distinct team_name order by team_name) filter (where team_name is not null) as team_names
    from appearances
    where person_id is not null
    group by person_id
),

alt_names as (
    select person_id, list(distinct alt_name order by alt_name) as alt_names
    from {{ ref('stg_cricsheet__person_names') }}
    group by person_id
),

o as (
    select * from {{ ref('player_overrides') }}
),

team_db as (
    select m.player_key, s.*
    from {{ ref('int_mssql_player_map') }} m
    join {{ ref('stg_mssql__ipl_players') }} s using (source_player_id)
    where m.is_accepted
),

attrs as (
    select
        a.person_id,
        e.*  exclude (player_key),
        d.*  exclude (player_key),
        o.dob            as o_dob,
        o.batting_hand   as o_batting_hand,
        o.bowling_arm    as o_bowling_arm,
        o.bowling_type   as o_bowling_type,
        o.bowling_style  as o_bowling_style,
        o.playing_role   as o_role,
        o.country        as o_country,
        t.source_player_id     as t_source_player_id,
        t.full_name            as t_full_name,
        t.date_of_birth        as t_dob,
        t.batting_hand         as t_batting_hand,
        t.bowling_arm          as t_bowling_arm,
        t.bowling_type         as t_bowling_type,
        t.bowling_style        as t_bowling_style,
        t.playing_role         as t_role,
        t.playing_role_detail  as t_role_detail,
        t.country              as t_country,
        -- which source supplies the bowling triple (arm/type/style are taken together)
        case
            when o.bowling_style is not null then 'override'
            when t.bowling_style is not null then 'team_ipl_db'
            when e.wp_bowling_style is not null then 'wikipedia'
            when e.wd_bowling_style is not null then 'wikidata'
        end                                                           as bowling_source,
        case
            when try_cast(o.dob as date) is not null then 'override'
            when t.date_of_birth is not null then 'team_ipl_db'
            when e.wd_dob_precision >= 11 and not e.wd_dob_conflict then 'wikidata'
            when e.wp_birth_date is not null then 'wikipedia'
        end                                                           as dob_source
    from agg a
    left join {{ ref('stg_enrich__player_attributes') }} e on e.player_key = a.person_id
    left join {{ ref('int_player_profile_from_data') }} d on d.player_key = a.person_id
    left join o on o.player_key = a.person_id
    left join team_db t on t.player_key = a.person_id
),

-- Birth date from the chosen source. A date that makes the player under 11 or over 70 at their
-- first match is a source error (e.g. Wikidata gave Tom Latham 1923), so it is treated as unknown.
dob as (
    select
        x.person_id,
        case x.dob_source when 'override' then try_cast(x.o_dob as date)
                          when 'team_ipl_db' then x.t_dob
                          when 'wikidata' then x.wd_dob when 'wikipedia' then x.wp_birth_date end as raw_dob,
        case when x.wd_dob_precision >= 9 then year(x.wd_dob) end                                  as wd_year
    from attrs x
),

dob_checked as (
    select
        d.person_id,
        case when date_diff('day', d.raw_dob, a.first_match_date) / 365.25 between 11 and 70
             then d.raw_dob end                                                                    as date_of_birth,
        case when year(a.first_match_date) - d.wd_year between 11 and 70 then d.wd_year end        as wd_year
    from dob d
    join agg a on a.person_id = d.person_id
)

select
    a.person_id                         as player_key,
    coalesce(p.name, a.person_id)       as player_name,
    p.unique_name,
    x.t_full_name                       as full_name,
    a.gender,
    a.first_match_date,
    a.last_match_date,
    a.n_matches,
    a.latest_team_name,
    a.team_names,
    n.alt_names,

    -- demographics ---------------------------------------------------------------------------
    dc.date_of_birth,
    case when dc.date_of_birth is not null then x.dob_source end      as dob_source,
    coalesce(year(dc.date_of_birth), dc.wd_year)                      as birth_year,
    coalesce(x.o_batting_hand, x.t_batting_hand, x.wp_batting_hand, x.wd_batting_hand) as batting_hand,
    case when x.o_batting_hand is not null then 'override'
         when x.t_batting_hand is not null then 'team_ipl_db'
         when x.wp_batting_hand is not null then 'wikipedia'
         when x.wd_batting_hand is not null then 'wikidata' end      as batting_hand_source,
    case x.bowling_source when 'override' then x.o_bowling_arm
         when 'team_ipl_db' then x.t_bowling_arm when 'wikipedia' then x.wp_bowling_arm when 'wikidata' then x.wd_bowling_arm end   as bowling_arm,
    case x.bowling_source when 'override' then x.o_bowling_type
         when 'team_ipl_db' then x.t_bowling_type when 'wikipedia' then x.wp_bowling_type when 'wikidata' then x.wd_bowling_type end as bowling_type,
    case x.bowling_source when 'override' then x.o_bowling_style
         when 'team_ipl_db' then x.t_bowling_style when 'wikipedia' then x.wp_bowling_style when 'wikidata' then x.wd_bowling_style end as bowling_style,
    x.bowling_source,
    coalesce(x.o_role, x.t_role, x.wp_role, x.wd_role, x.inferred_role) as playing_role,
    case when x.o_role is not null then 'override'
         when x.t_role is not null then 'team_ipl_db'
         when x.wp_role is not null then 'wikipedia'
         when x.wd_role is not null then 'wikidata'
         when x.inferred_role is not null then 'inferred' end        as playing_role_source,
    coalesce(x.t_role_detail, x.wp_role_detail, x.wd_role_detail)    as playing_role_detail,
    x.inferred_role,
    coalesce(x.o_country, x.international_team, x.t_country, x.wd_sport_countries[1], x.wd_citizenships[1])
                                                                      as country,
    case when x.o_country is not null then 'override'
         when x.international_team is not null then 'cricsheet_international_team'
         when x.t_country is not null then 'team_ipl_db'
         when x.wd_sport_countries[1] is not null then 'wikidata_country_for_sport'
         when x.wd_citizenships[1] is not null then 'wikidata_citizenship' end as country_source,
    x.international_team,
    x.wd_citizenships                                                 as citizenships,

    -- provenance -----------------------------------------------------------------------------
    x.wikidata_qid,
    x.wikipedia_url,
    x.enrichment_method,
    x.enrichment_confidence,
    x.t_source_player_id                as team_db_player_id,

    -- registry cross-references --------------------------------------------------------------
    p.key_cricinfo,
    p.key_cricketarchive,
    p.key_cricbuzz,
    p.key_bcci,
    p.* exclude (person_id, name, unique_name, key_cricinfo, key_cricketarchive, key_cricbuzz, key_bcci),
    p.person_id is null                 as is_missing_from_registry
from agg a
join attrs x on x.person_id = a.person_id
join dob_checked dc on dc.person_id = a.person_id
left join {{ ref('stg_cricsheet__people') }} p on p.person_id = a.person_id
left join alt_names n on n.person_id = a.person_id
