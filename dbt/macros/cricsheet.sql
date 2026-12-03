{#-
  Helpers for parsing Cricsheet JSON with DuckDB's json_transform().

  json_transform() converts a JSON document into typed STRUCTs/LISTs in one vectorised pass:
    * keys missing from a document become NULL (Cricsheet omits optional keys),
    * keys not named in the type are ignored (new Cricsheet fields never break the build),
    * a value that cannot be cast becomes NULL (json_transform_strict would raise instead).
  This is much faster and safer than thousands of individual path lookups.
-#}

{% macro cricsheet_info_type() -%}
'{
  "balls_per_over": "INTEGER",
  "city": "VARCHAR",
  "dates": ["DATE"],
  "event": {"name": "VARCHAR", "match_number": "VARCHAR", "stage": "VARCHAR", "group": "VARCHAR"},
  "gender": "VARCHAR",
  "match_type": "VARCHAR",
  "match_type_number": "INTEGER",
  "outcome": {
    "winner": "VARCHAR", "by": {"runs": "INTEGER", "wickets": "INTEGER", "innings": "INTEGER"},
    "result": "VARCHAR", "method": "VARCHAR", "eliminator": "VARCHAR", "bowl_out": "VARCHAR"
  },
  "overs": "INTEGER",
  "player_of_match": ["VARCHAR"],
  "season": "VARCHAR",
  "team_type": "VARCHAR",
  "teams": ["VARCHAR"],
  "toss": {"decision": "VARCHAR", "winner": "VARCHAR", "uncontested": "BOOLEAN"},
  "venue": "VARCHAR",
  "missing": "JSON",
  "supersubs": "JSON"
}'
{%- endmacro %}

{#- Innings header only (no deliveries): cheap. -#}
{% macro cricsheet_innings_header_type() -%}
'[{
  "team": "VARCHAR",
  "super_over": "BOOLEAN",
  "declared": "BOOLEAN",
  "forfeited": "BOOLEAN",
  "target": {"runs": "INTEGER", "overs": "DOUBLE"},
  "absent_hurt": ["VARCHAR"],
  "penalty_runs": {"pre": "INTEGER", "post": "INTEGER"},
  "miscounted_overs": "JSON",
  "powerplays": [{"from": "DOUBLE", "to": "DOUBLE", "type": "VARCHAR"}],
  "overs": [{"over": "INTEGER"}]
}]'
{%- endmacro %}

{#- One over, ball by ball. Parsed per over (not per match): a 2,048-row chunk of whole Test
    matches is millions of deliveries and runs out of memory; of overs, ~12k. -#}
{% macro cricsheet_over_type() -%}
'{
    "over": "INTEGER",
    "deliveries": [{
      "batter": "VARCHAR",
      "bowler": "VARCHAR",
      "non_striker": "VARCHAR",
      "runs": {"batter": "INTEGER", "extras": "INTEGER", "total": "INTEGER", "non_boundary": "BOOLEAN"},
      "extras": {"wides": "INTEGER", "noballs": "INTEGER", "byes": "INTEGER", "legbyes": "INTEGER", "penalty": "INTEGER"},
      "wickets": [{
        "player_out": "VARCHAR",
        "kind": "VARCHAR",
        "fielders": [{"name": "VARCHAR", "substitute": "BOOLEAN"}]
      }],
      "replacements": {
        "match": [{"in": "VARCHAR", "out": "VARCHAR", "team": "VARCHAR", "reason": "VARCHAR"}],
        "role":  [{"in": "VARCHAR", "out": "VARCHAR", "role": "VARCHAR", "reason": "VARCHAR"}]
      },
      "review": {"by": "VARCHAR", "umpire": "VARCHAR", "batter": "VARCHAR", "decision": "VARCHAR", "type": "VARCHAR", "umpires_call": "BOOLEAN"}
    }]
}'
{%- endmacro %}

{#- ('a', 'b') from a list var -#}
{% macro sql_in_list(values) -%}
({% for v in values %}'{{ v }}'{% if not loop.last %}, {% endif %}{% endfor %})
{%- endmacro %}

{#- Deterministic surrogate key: md5 over the parts, NULL-safe. -#}
{% macro skey(parts) -%}
md5(concat_ws('||', {% for p in parts %}coalesce(cast({{ p }} as varchar), '~null~'){% if not loop.last %}, {% endif %}{% endfor %}))
{%- endmacro %}

{#- Team identity is (gender, team name): 'Australia' men and women are different teams. -#}
{% macro team_key(team_name, gender) -%}
case when {{ team_name }} is null then null else {{ skey([gender, team_name]) }} end
{%- endmacro %}

{#- Cricket over notation from legal balls: 23 balls, 6 per over -> 3.5 -#}
{% macro overs_notation(legal_balls, balls_per_over) -%}
(({{ legal_balls }}) // ({{ balls_per_over }}))::varchar || '.' || (({{ legal_balls }}) % ({{ balls_per_over }}))::varchar
{%- endmacro %}

{#- Safe ratio: NULL instead of division-by-zero. -#}
{% macro safe_div(num, den, scale=1) -%}
case when ({{ den }}) = 0 or ({{ den }}) is null then null else cast({{ num }} as double) * ({{ scale }}) / ({{ den }}) end
{%- endmacro %}
