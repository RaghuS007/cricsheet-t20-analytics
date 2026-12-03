-- Grain: one row per match. Result semantics:
--   result_type     : win | tie | no_result | draw | unknown
--   winner_team_key : includes the super-over / bowl-out winner of a tied match
--   decided_by      : innings | runs | wickets | super_over | bowl_out | awarded | lost_fewer_wickets | none
--   is_dls          : D/L or VJD method applied (revised target in target_runs/target_overs)
with m as (select * from {{ ref('stg_cricsheet__matches') }}),

inn as (
    select * from {{ ref('fact_innings') }}
),

reg as (
    select
        match_key,
        max(case when innings_seq = 1 then batting_team_key end) as batting_first_team_key,
        max(case when innings_seq = 2 then batting_team_key end) as chasing_team_key,
        max(case when innings_seq = 1 then runs end)        as inn1_runs,
        max(case when innings_seq = 1 then wickets end)     as inn1_wickets,
        max(case when innings_seq = 1 then legal_balls end) as inn1_legal_balls,
        max(case when innings_seq = 2 then runs end)        as inn2_runs,
        max(case when innings_seq = 2 then wickets end)     as inn2_wickets,
        max(case when innings_seq = 2 then legal_balls end) as inn2_legal_balls,
        max(case when innings_seq = 2 then target_runs end) as target_runs,
        max(case when innings_seq = 2 then target_overs end) as target_overs,
        count(*)                                             as n_regulation_innings
    from inn
    where not is_super_over
    group by match_key
),

so as (
    select match_key, count(*) as n_super_over_innings
    from inn
    where is_super_over
    group by match_key
)

select
    m.match_id                                                        as match_key,
    dm.date_key,
    dm.season_key,
    dm.competition_key,
    dm.venue_key,
    m.gender,
    m.match_type,
    m.match_format,
    m.team_type,
    {{ team_key('m.team1_name', 'm.gender') }}                        as team1_key,
    {{ team_key('m.team2_name', 'm.gender') }}                        as team2_key,
    {{ team_key('m.toss_winner_name', 'm.gender') }}                  as toss_winner_team_key,
    m.toss_decision,
    {{ team_key('coalesce(m.outcome_winner_name, m.outcome_eliminator_name, m.outcome_bowl_out_name)', 'm.gender') }}
                                                                      as winner_team_key,
    case
        when m.outcome_result = 'no result' then 'no_result'
        when m.outcome_result = 'tie'       then 'tie'
        when m.outcome_result = 'draw'      then 'draw'
        when m.outcome_winner_name is not null then 'win'
        else 'unknown'
    end                                                               as result_type,
    case
        when m.outcome_eliminator_name is not null     then 'super_over'
        when m.outcome_bowl_out_name is not null       then 'bowl_out'
        when m.outcome_method = 'Awarded'              then 'awarded'
        when m.outcome_method = 'Lost fewer wickets'   then 'lost_fewer_wickets'
        when m.win_by_innings is not null              then 'innings'
        when m.win_by_runs is not null                 then 'runs'
        when m.win_by_wickets is not null              then 'wickets'
        else 'none'
    end                                                               as decided_by,
    m.win_by_runs,
    m.win_by_wickets,
    m.win_by_innings,
    m.outcome_method,
    coalesce(m.outcome_method in ('D/L', 'VJD'), false)               as is_dls,
    coalesce(so.n_super_over_innings, 0) > 0                          as has_super_over,
    coalesce(so.n_super_over_innings, 0)                              as n_super_over_innings,
    r.n_regulation_innings,
    r.batting_first_team_key,
    r.chasing_team_key,
    r.inn1_runs, r.inn1_wickets, r.inn1_legal_balls,
    r.inn2_runs, r.inn2_wickets, r.inn2_legal_balls,
    r.target_runs,
    r.target_overs,
    -- convenience flags for toss / chasing analysis (NULL when there was no winner)
    case when m.outcome_winner_name is null and m.outcome_eliminator_name is null then null
         else {{ team_key('m.toss_winner_name', 'm.gender') }}
              = {{ team_key('coalesce(m.outcome_winner_name, m.outcome_eliminator_name, m.outcome_bowl_out_name)', 'm.gender') }}
    end                                                               as toss_winner_won,
    case when m.outcome_winner_name is null and m.outcome_eliminator_name is null then null
         else r.batting_first_team_key
              = {{ team_key('coalesce(m.outcome_winner_name, m.outcome_eliminator_name, m.outcome_bowl_out_name)', 'm.gender') }}
    end                                                               as batting_first_won,
    1                                                                 as match_count
from m
join {{ ref('dim_match') }} dm on dm.match_key = m.match_id
left join reg r on r.match_key = m.match_id
left join so on so.match_key = m.match_id
