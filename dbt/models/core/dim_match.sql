-- Descriptive attributes of a match (the "who/where/what"). Measures live in fact_match.
with m as (select * from {{ ref('stg_cricsheet__matches') }})

select
    m.match_id                                                     as match_key,
    m.match_id,
    m.team1_name || ' v ' || m.team2_name                          as match_label,
    m.match_type,
    m.match_format,
    m.match_type_number,
    m.is_official_international,
    m.gender,
    m.team_type,
    m.season_label                                                 as season_key,
    c.competition_key,
    m.event_name,
    m.event_stage,
    m.event_group,
    m.event_match_number,
    m.start_date,
    m.end_date,
    cast(strftime(m.start_date, '%Y%m%d') as integer)              as date_key,
    v.venue_key,
    v.venue_city                                                   as city,
    m.team1_name,
    m.team2_name,
    m.toss_winner_name,
    m.toss_decision,
    m.is_toss_uncontested,
    m.balls_per_over,
    m.scheduled_overs,
    case
        when m.outcome_result = 'no result' then 'No result'
        when m.outcome_result = 'tie' and m.outcome_eliminator_name is not null
            then 'Tied; ' || m.outcome_eliminator_name || ' won the super over'
        when m.outcome_result = 'tie' and m.outcome_bowl_out_name is not null
            then 'Tied; ' || m.outcome_bowl_out_name || ' won the bowl-out'
        when m.outcome_result = 'tie' then 'Tied'
        when m.win_by_innings is not null
            then m.outcome_winner_name || ' won by an innings and ' || coalesce(m.win_by_runs, 0) || ' run'
                 || case when m.win_by_runs = 1 then '' else 's' end
        when m.win_by_runs is not null
            then m.outcome_winner_name || ' won by ' || m.win_by_runs || ' run' || case when m.win_by_runs = 1 then '' else 's' end
                 || case when m.outcome_method is not null then ' (' || m.outcome_method || ')' else '' end
        when m.win_by_wickets is not null
            then m.outcome_winner_name || ' won by ' || m.win_by_wickets || ' wicket' || case when m.win_by_wickets = 1 then '' else 's' end
                 || case when m.outcome_method is not null then ' (' || m.outcome_method || ')' else '' end
        when m.outcome_winner_name is not null
            then m.outcome_winner_name || ' won' || coalesce(' (' || m.outcome_method || ')', '')
        else coalesce(m.outcome_result, 'Unknown')
    end                                                            as result_text,
    m.player_of_match_names,
    m.has_missing_info,
    m.has_supersubs,
    m.source_revision,
    m.source_data_version
from m
join {{ ref('int_match_venues') }} v using (match_id)
join {{ ref('int_match_competitions') }} c using (match_id)
