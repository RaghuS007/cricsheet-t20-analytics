# Phase 4: Dashboard

Streamlit, multipage, read-only. Run from the project root:

```powershell
cricket publish                                         # build a serving snapshot (after transform)
streamlit run app/streamlit_app.py                      # http://localhost:8501
streamlit run app/streamlit_app.py --server.address 0.0.0.0   # LAN for interns (no auth: trusted network only)
```

## Global filters
The filters sit in the sidebar and persist across pages: gender, format (franchise/domestic vs international), competition, seasons (start year), team, venue and phase.
- **Internationals: full members only** (shown when International is a level) keeps only internationals with an ICC full member on at least one side (`seeds/full_members.csv`; `mart_match_context.involves_full_member`). Domestic matches are unaffected. Most men's T20Is are between associate sides, so this is the way to rank players against top-level opposition. Cricsheet withholds every match involving Afghanistan men and the Afghanistan Premier League (388 matches as of December 2026; https://cricsheet.org/withheld-matches), so in practice it is the other 11, and other teams' games against Afghanistan are missing too. Afghan players' franchise matches elsewhere (IPL, BBL, ...) are included.
- Every page states in its caption which filters it does **not** apply, so nobody misreads a number. Career KPIs ignore phase, for example; the Venue page has its own venue picker.
- The defaults are men's cricket, all formats, and the last 10 seasons.

## KPIs and chart choices, and why

| Page | KPIs (tiles) | Charts | Why this form |
|---|---|---|---|
| **Overview** | Matches, run rate, boundary %, dot %, average 1st-innings score, bat-first win % | Run rate by season (line); matches by season (columns); most runs / wickets (ranked bars); how matches were decided (ranked bars) | Headline numbers are tiles, not one-bar charts. Run rate and match count have different scales, so they get **two charts, never two y-axes**. Outcome shares are ranked bars rather than a pie, because the parts need comparing. |
| **Player Profile** | Batting: innings, runs, average, SR, 50s/100s, HS. Bowling: wickets, economy, average, SR, best | Runs by season (columns); SR / economy / wickets by phase (3 bars in the fixed phase colours, labelled); how dismissed (ranked bars); SR vs pace/spin; starting an innings: SR and balls per dismissal by balls faced (columns), innings by entry over and by wickets down on arrival (columns); best batting partners (ranked bars); recent innings (table) | Career totals are tiles. Phase is a small fixed category set and is coloured the same on every page, so "death" always looks the same. Dismissal types are ranked by frequency. Early vulnerability is balls per dismissal in the first 10 balls, not "% of innings out within 10 balls", which penalises finishers who rarely get 10 balls before the innings ends. |
| **Team** | Played / won / lost / tied & NR / win % / bat-first vs chase win % | Win % by season (line); win % by opponent, 3+ matches (ranked bars); top batters / bowlers (ranked bars); who bowls at the death: each bowler's share of the team's death-over balls, with economy and wickets, and the team's death economy against all teams (ranked bars; not for Test); partnerships: average stand by wicket (columns), most runs together, 3+ stands (ranked bars); recent results (table) | Win % is a rate over time, so a line. Opponent records are compared, so ranked bars. A minimum-matches threshold stops 1-0 records topping the list, and the 3-stand minimum does the same for pairs. |
| **Venue** | Matches, par score, chase win %, % of toss winners fielding, run rate, sixes/match | Run rate by phase: this venue vs all venues (grouped bars: **accent vs gray**); par score by season (line); venue ranking by par (ranked bars, selected venue highlighted) | The question is "how is this ground different", which is **emphasis**: one accent colour against a gray baseline, not two competing colours. |
| **Head-to-Head** | Meetings, wins each, tied/NR, average score each | Wins by season (grouped bars: team A slot 1, team B slot 2); top performers in the fixture (ranked bars); all results (table) | Two series, so two categorical slots, fixed to the pick order and never re-coloured by rank. |
| **Match Centre** | Each innings' score; in a chase: chance at the start, lowest and highest point, biggest single-ball swing | Score by over (one line per innings, team colours, hollow markers = wickets); runs per over (grouped bars); chasing side's win % ball by ball (step line, 50% reference); biggest swings (table); win probability added per player (diverging bars, team colours, value in the label); scorecards | One match, read as a story. Win probability is a state-only logistic model (runs needed, balls left, wickets in hand) fitted per format and gender in `mart_chase_wp`; on seasons held out of training, men's predictions were within ~5 points of actual win rates, women's within ~10–16, and the page says so. Diverging bars put the value in the label because left-pointing bars collided with outside labels. |
| **Impact** | none: a leaderboard | Most win probability added, total and per chase (ranked bars, minimum-chases slider); biggest single-chase impacts (table); one player's best and worst chases (tables) | Uses `mart_chase_impact` (WPA per player per chase; bowling WPA reconciles with each chase's swing in a dbt test). Chases only, so the page says first-innings work is not measured. Per-chase needs a minimum, or one-match wonders top the list. |
| **Above Average** | none: a leaderboard | Batting: runs above average, strike-rate index, average index. Bowling: runs saved, economy index, wickets above average (ranked bars; index lists need a minimum number of balls); all players (table). The Player page shows the same three numbers under each KPI row | Raw strike rates mix eras, leagues and phases. Every ball is compared with its own competition × season × phase average (`mart_player_context`; a dbt test checks actual minus expected sums to zero in every context). Indexes all read 100 = average, higher = better, so no chart needs a reversed scale. An "Adjust for opposition" switch (on by default; the Player page always uses it) scales expectations by the opponent's strength from `mart_opponent_strength`: batting and bowling strength fitted together per season, pooled with the seasons either side, because one season has too few associate-v-full-member games. Not adjusted for venue, and the page explains why strong associate batters still rank high in T20Is (the low T20I average, not weak attacks: associate attacks concede only ~5–8% more than full members'). |
| **Dot-ball pressure** | none | Do dots bring wickets? Out % and boundary % on a ball by the dots in a row the batter had just faced, 0–5+ (columns). Who gets stuck (batting) / keeps batters stuck (bowling): stuck % (share of balls that are at least the third dot in a row) in points above or below the average for the same competition × season × phase (ranked bars, most and least, minimum balls); all players (table) | Tests the cricket truism that dot balls build pressure that brings wickets: in men's T20 the out rate does not rise after a run of dots (5.5% after a scoring shot, 5.1% after three). A player's out rate after 3+ dots does not repeat between odd and even seasons (split-half correlation 0.12 batters, 0.02 bowlers), so there is deliberately no "cracks under pressure" ranking; stuck % against the context average does (0.47 batters, 0.38 bowlers; 0.83–0.84 before allowing for context, which mostly measured batting position). From `int_faced_streak` (each ball faced with the batter's preceding dot run), `mart_dot_pressure` and `mart_dot_streak_curve`; a dbt test reconciles balls with `mart_batting_phase`. IPL 2017–26 check: slow starters Watson, Gayle, Morgan, Russell and Dhoni get stuck most; Parthiv Patel, Shaw, Stokes, Head and Kohli least; Archer, Bumrah and Siraj keep batters stuck. |
| **Matchups** | Balls, runs, SR, dismissals, dot %, boundary % | SR by phase (phase bars); dismissed most by / scores fastest against (ranked bars, minimum-balls slider) | Small samples mislead, so there's a minimum-balls control and a warning under 30 balls. |
| **Style Matchups** | none: three views, each a comparison | Batter: strike rate and balls per dismissal by bowling type (ranked bars), strike rate by type × phase (grouped bars, phase colours). Bowler: the same against left- vs right-handers. Leaders: best batters against one bowling type, best bowlers against one hand (ranked bars, minimum-balls slider) | One batter against one bowler is rarely 30 balls; against a bowling type it is hundreds, so analysts plan with these. Types under 30 balls are left out of charts (kept in the tables), and the share of balls with an unknown style or hand is stated, because coverage depends on enrichment. |
| **Season Trends** | none: this page is about change | Run rate by phase (3 lines, legend + end labels); boundary % and dot % (separate lines); average 1st-innings score (line); competition × season run rate (**heatmap**, one-hue blue) | Change over time means lines. A grid of magnitudes means a sequential heatmap, darker = faster; never a rainbow. |
| **Review queue** | Pending / approved / rejected | Candidate cards with evidence and Wikidata links | A workflow, not analytics. Writes go to SQLite, never DuckDB. |

## Visual rules applied (data-viz method)
- **Colour has a job.** Categorical identity (phases, the two teams) uses validated slots in a fixed order. Magnitude uses one hue, light→dark. Emphasis is accent vs gray.
- **Palette validated** with the colourblind/contrast validator in light and dark mode:

  | Mode | Worst colourblind ΔE | Worst normal-vision ΔE |
  |---|---|---|
  | Light | 9.2 | 24.0 |
  | Dark | 9.4 | 20.9 |

  In light mode the aqua slot sits below 3:1 contrast, so **every chart has a legend or direct labels plus a "View data" table**.
- **Dark mode uses its own selected colour steps**, read from Streamlit's active theme (`st.context.theme`), rather than an automatic inversion.
- **Marks:** 2px lines, 8px markers, 4px rounded bar ends, solid hairline gridlines, no dual axes, and values on bars only where there are few of them.
- **Ratios are computed after filtering** from additive counts, never averaged from per-row ratios.
- **Rendered and inspected** in light and dark mode with headless Chrome. That pass caught clipped axis labels, a mistake tests can't see.

## How the app reads data (single-writer safety)
The app reads `data/serving/CURRENT` and opens that snapshot with `read_only=True`. It never touches the warehouse.
- `cricket publish` builds a new snapshot file and then repoints `CURRENT`, so publishing never conflicts with open dashboards.
- Open sessions switch to the new snapshot within 60 seconds.
- Query caches are keyed by snapshot path.

## Testing
`pytest tests/test_app_smoke.py` runs every page with men's and women's filters through Streamlit's `AppTest` (16 cases). It fails on any exception or `st.error`. It is skipped when no snapshot exists, as in CI before Phase 5 adds a fixture build.
