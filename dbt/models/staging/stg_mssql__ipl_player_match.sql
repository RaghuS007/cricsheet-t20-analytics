-- One row per (source match, player) from the team's IPL player-match table, with captain,
-- wicket-keeper and player-of-the-match flags. Only rows whose match exists in the source's own
-- match table are kept (215 orphan match IDs, mostly 2014-2016 duplicates, are dropped).
-- NOTE: source_match_id is NOT reliable for 2008-2013 (IDs drift); use int_mssql_match_link.
with m as (
    select
        trim(matchid)                                                              as source_match_id,
        coalesce(try_strptime(trim(Match_Date), '%m/%d/%Y'),
                 try_strptime(trim(Match_Date), '%Y-%m-%d'))::date                 as source_match_date
    from {{ source('raw_mssql', 'dim_match_2008_2022') }}
)

select
    trim(p.Match_Id)                                                               as source_match_id,
    m.source_match_date,
    p.Player_Id                                                                    as source_player_id,
    trim(regexp_replace(p.Player_Name, '[[:space:]\x{00A0}]+', ' ', 'g'))         as player_name,
    {{ norm_text('p.Player_Name') }}                                               as name_norm,
    trim(p.Player_team)                                                            as team_name,
    trim(p.Opposite_team)                                                          as opposition_name,
    lower(trim(p.Role_Desc)) in ('captain', 'captainkeeper')                       as is_captain,
    lower(trim(p.Role_Desc)) in ('keeper', 'captainkeeper')                        as is_keeper,
    coalesce(p.Man_Of_The_Match, 0) = 1                                            as is_player_of_match
from {{ source('raw_mssql', 'dim_player_match_updated_2008_2022') }} p
join m on m.source_match_id = trim(p.Match_Id)
