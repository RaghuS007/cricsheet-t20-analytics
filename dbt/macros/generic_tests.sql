{#- Small generic tests so the project needs no external packages (works offline and in CI). -#}

{% test unique_combination(model, combination) %}
select {{ combination | join(', ') }}, count(*) as n
from {{ model }}
group by all
having count(*) > 1
{% endtest %}

{% test expression_is_true(model, expression) %}
select *
from {{ model }}
where not ({{ expression }})
{% endtest %}

{% test row_count_between(model, min_rows, max_rows=none) %}
select n
from (select count(*) as n from {{ model }})
where n < {{ min_rows }} {% if max_rows is not none %} or n > {{ max_rows }} {% endif %}
{% endtest %}
