# Phase 2: Data model

Star schema in the `core` schema, with aggregated `marts` on top. Every key is deterministic:
- natural Cricsheet IDs for matches and players;
- md5 of normalised attributes for teams, venues and competitions.

Rebuilds therefore never reshuffle keys, and the dashboard can cache them safely.

## Core ERD

```mermaid
erDiagram
    dim_date        ||--o{ fact_match     : date_key
    dim_season      ||--o{ fact_match     : season_key
    dim_competition ||--o{ fact_match     : competition_key
    dim_venue       ||--o{ fact_match     : venue_key
    dim_match       ||--|| fact_match     : match_key
    dim_team        ||--o{ fact_match     : "team1/team2/winner/toss"

    fact_match      ||--|{ fact_innings   : match_key
    fact_innings    ||--o{ fact_delivery  : "match_key + innings_no"
    fact_delivery   ||--o{ fact_wicket    : delivery_key

    dim_player      ||--o{ fact_delivery  : "batter/non_striker/bowler"
    dim_player      ||--o{ fact_wicket    : "player_out/bowler/fielder"
    dim_team        ||--o{ fact_delivery  : "batting/bowling team"
    dim_team        ||--o{ fact_innings   : "batting/bowling team"

    dim_match       ||--o{ bridge_match_player : match_key
    dim_player      ||--o{ bridge_match_player : player_key
    dim_team        ||--o{ bridge_match_player : team_key

    fact_delivery {
        varchar delivery_key PK
        varchar match_key FK
        int innings_no
        int over_number
        int delivery_seq
        int legal_ball_in_innings
        varchar batter_key FK
        varchar non_striker_key FK
        varchar bowler_key FK
        varchar batting_team_key FK
        varchar bowling_team_key FK
        int date_key FK
        varchar season_key FK
        varchar competition_key FK
        varchar venue_key FK
        varchar phase "powerplay|middle|death|super_over"
        int runs_batter
        int runs_extras
        int runs_total
        int bowler_runs_conceded
        bool is_legal_ball
        bool is_ball_faced
        bool is_four
        bool is_six
        bool is_dot_ball
        int n_dismissals
        int n_bowler_wickets
    }
    fact_wicket {
        varchar wicket_key PK
        varchar delivery_key FK
        varchar player_out_key FK
        varchar bowler_key FK
        varchar fielder_key FK
        varchar dismissal_kind
        bool is_bowler_wicket
        bool is_batter_dismissal
        bool is_fielder_credit
    }
    fact_innings {
        varchar innings_key PK
        varchar match_key FK
        int innings_no
        int innings_seq
        bool is_super_over
        int runs
        int wickets
        int legal_balls
        int target_runs
        double target_overs
        int powerplay_runs
        int middle_runs
        int death_runs
    }
    fact_match {
        varchar match_key PK
        varchar team1_key FK
        varchar team2_key FK
        varchar winner_team_key FK
        varchar toss_winner_team_key FK
        varchar result_type "win|tie|no_result|draw"
        varchar decided_by "runs|wickets|super_over|bowl_out|awarded"
        bool is_dls
        int inn1_runs
        int inn2_runs
        int target_runs
    }
    dim_player {
        varchar player_key PK "Cricsheet registry id"
        varchar player_name
        varchar unique_name
        varchar key_cricinfo
        date first_match_date
        date last_match_date
    }
    dim_team {
        varchar team_key PK "md5(gender, name)"
        varchar team_name
        varchar gender
        varchar franchise_key
        varchar franchise_name
    }
    dim_venue {
        varchar venue_key PK "md5(name, city)"
        varchar venue_name
        varchar city
        varchar[] raw_name_variants
    }
    dim_competition {
        varchar competition_key PK
        varchar competition_name
        varchar competition_short_name
        varchar competition_type
        varchar gender
    }
    dim_season {
        varchar season_key PK "2024 or 2023/24"
        int season_start_year
        bool is_split_season
    }
    dim_date {
        int date_key PK "yyyymmdd"
        date full_date
    }
    dim_match {
        varchar match_key PK
        varchar match_label
        varchar event_name
        varchar result_text
        varchar toss_decision
    }
    bridge_match_player {
        varchar match_key FK
        varchar team_key FK
        varchar player_key FK
        bool is_impact_player_in
        bool is_concussion_sub_in
        bool is_captain "IPL 2008-22 only, else NULL"
        bool is_keeper "IPL 2008-22 only, else NULL"
    }
```

## Team IPL database (SQL Server)

`cricket import-sqlserver` copies the team's IPL tables (BI-CLIENT / IPL_2022) into `raw_mssql`.
dbt cleans them in `stg_mssql__*` and links them to Cricsheet in two steps:

1. **`int_mssql_match_link`: source line-up → Cricsheet match.** The source's player-match rows
   for 2008–2013 drift away from their match IDs, and 35 line-ups are copies of an earlier game.
   Each 22-player line-up is linked to the IPL match within ±45 days that shares the most
   players (all 950 share at least 20), with ties broken by nearest date. A copy loses to the
   original (`duplicate_lineup`). Result: 915 matches linked, 588 under their own ID and 327
   re-linked.
2. **`int_mssql_player_map`: source player → `player_key`.** Names are compared only within a
   linked match. Each match is a vote, and the winner needs 60% of the player's matches.
   Result: 652 of 659 players, all exact.

Uses: `dim_player` attributes (precedence `override > team_ipl_db > Wikipedia > Wikidata > inferred`;
country prefers what Cricsheet observed), `full_name`, captain and keeper flags on
`bridge_match_player`, and `captain_name` / `keeper_name` on `mart_team_match`. The 35 duplicated
line-ups mean captaincy counts are slight undercounts (e.g. Kohli 139 vs 140).

## Grains

| Table | Grain | Rows (measured) |
|---|---|---|
| `fact_delivery` | one ball bowled, legal or not | 3,358,181 |
| `fact_wicket` | one dismissal-type event | 183,206 |
| `fact_innings` | one innings, super overs included | 29,480 |
| `fact_match` | one match | 14,745 |
| `bridge_match_player` | match × team × player | 325,425 |
| `mart_batting_innings` | batter × innings | 233,709 |
| `mart_matchups` | batter × bowler × season × competition × phase | 768,819 |

## Marts

| Mart | Grain | Used by |
|---|---|---|
| `mart_batting_innings` | batter × innings | Player Profile, leaderboards (50s/100s/HS need innings grain) |
| `mart_batting_phase` | batter × innings × phase | Phase splits, filterable by season/team/venue |
| `mart_bowling_innings` | bowler × innings | Player Profile, maidens, 3w/5w hauls |
| `mart_bowling_phase` | bowler × innings × phase | Phase splits |
| `mart_matchups` | batter × bowler × season × competition × phase | Matchups page |
| `mart_team_match` | team × match | Team, Head-to-Head (self-join on match) |
| `mart_venue_season` | venue × season × competition × gender | Venue page (par score, chase %, toss) |
| `mart_season_trends` | competition × season × gender × phase | Season Trends |

The phase and matchup marts store additive counts only. Ratios such as strike rate, economy, dot % and boundary % are computed *after* filtering: averaging per-row ratios gives wrong answers.

## Metric definitions

| Metric | Definition |
|---|---|
| Strike rate (bat) | runs_batter / balls_faced × 100. Balls faced exclude wides and include no-balls. |
| Batting average | runs / dismissals. Retired hurt and retired not out are not dismissals; retired out is. |
| Economy | bowler_runs_conceded / legal_balls × balls_per_over. Byes and leg-byes are not charged to the bowler. |
| Bowling SR / avg | legal_balls / wickets ; runs_conceded / wickets. Bowler-credited wickets only. |
| Dot % (team) | legal balls with 0 runs of any kind / legal balls |
| Dot % (batter) | faced balls with 0 off the bat / balls faced |
| Boundary % | (4s + 6s) / balls faced. All-run fours (`non_boundary`) are excluded. |
| Phases | Powerplay comes from Cricsheet's recorded mandatory powerplay, else 1–6. Death is the last 5 overs of the allotted overs. The Hundred uses 5-ball sets: 1–5 / 6–15 / 16–20. |
