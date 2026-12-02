-- Empty placeholders for the optional SQL Server import (`cricket import-sqlserver`).
-- dbt staging reads these tables; on machines (and CI) without the import they simply have no
-- rows, so the models build empty. The import replaces them with the real source columns.
CREATE SCHEMA IF NOT EXISTS raw_mssql;

CREATE TABLE IF NOT EXISTS raw_mssql.dim_player_master_2022 (
    Player_SK INTEGER, Player_Id INTEGER, Player_Name VARCHAR, "Full Name" VARCHAR, DOB DATE,
    Batting_hand VARCHAR, Bowling_skill VARCHAR, Role VARCHAR, Country_Name VARCHAR,
    _source VARCHAR, _loaded_at TIMESTAMP
);

CREATE TABLE IF NOT EXISTS raw_mssql.dim_player_match_updated_2008_2022 (
    PlayerMatch_Key BIGINT, Match_Id VARCHAR, Player_Id INTEGER, Player_Name VARCHAR, DOB DATE,
    Batting_hand VARCHAR, Bowling_skill VARCHAR, Country_Name VARCHAR, Role_Desc VARCHAR,
    Player_team VARCHAR, Opposite_team VARCHAR, Season_year VARCHAR, Man_Of_The_Match INTEGER,
    Age_As_on_match INTEGER, Is_player_team_Won INTEGER, Batting_Status VARCHAR, Bowling_Status VARCHAR,
    Player_Captain VARCHAR, Opposite_Captain VARCHAR, Player_Keeper VARCHAR, Opposite_keeper VARCHAR,
    Player_Match_SK INTEGER, _source VARCHAR, _loaded_at TIMESTAMP
);

CREATE TABLE IF NOT EXISTS raw_mssql.dim_match_2008_2022 (
    matchid VARCHAR, team1 VARCHAR, team2 VARCHAR, Match_Date VARCHAR, season VARCHAR, venue VARCHAR,
    city VARCHAR, Country_Name VARCHAR, toss_winner VARCHAR, Match_Winner VARCHAR, toss_decision VARCHAR,
    Win_Type VARCHAR, Outcome_Type VARCHAR, player_of_match VARCHAR, Win_Margin VARCHAR,
    Country_id VARCHAR, Match_SK INTEGER, _source VARCHAR, _loaded_at TIMESTAMP
);
