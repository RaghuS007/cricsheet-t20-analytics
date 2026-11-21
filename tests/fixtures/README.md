# Test fixtures

`cricsheet_sample.zip`, `people.csv` and `names.csv` are unmodified extracts of
[Cricsheet](https://cricsheet.org) data, used under the
[Open Data Commons Attribution License](https://opendatacommons.org/licenses/by/1-0/).

The 12 matches were chosen to exercise the edge cases end to end (CI runs the whole
pipeline on them):

| Match | Why |
|---|---|
| 1473469 | IPL 2025 tie decided by super over, impact players |
| 980999 | DLS result |
| 951319 | No result after one innings |
| 1521264 | The Hundred (5-ball sets) |
| 951419 | Women's T20I |
| 287862 | Tie decided by bowl-out |
| 980931 | Retired hurt |
| 1473438, 1473439, 1422119 | IPL 2024/2025 (team/season pages, head-to-head) |
| 895821, 951363 | Men's T20Is |

`people.csv` / `names.csv` contain only the register rows for people in these matches.
