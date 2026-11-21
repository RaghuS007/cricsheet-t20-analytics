"""Review queue: approve or reject uncertain player <-> Wikidata matches.

Writes go to the SQLite review store (never to DuckDB), so several reviewers can work while the
pipeline runs. Decisions take effect on the next `cricket enrich` + `cricket transform` + `cricket publish`.
"""

from __future__ import annotations

import json
import os

import streamlit as st
from lib import ui

from cricket.config import get_settings
from cricket.enrich.review_queue import ReviewQueue

st.title("Review queue")
s = get_settings()
queue = ReviewQueue(s.path(s.enrich.review_db))

st.session_state.setdefault("rv_name", os.environ.get("USERNAME", ""))
reviewer = st.text_input("Your name (recorded with each decision)", key="rv_name")
counts = queue.counts()
ui.kpi_row([("Pending", ui.fmt(counts.get("pending", 0)), None),
            ("Approved", ui.fmt(counts.get("approved", 0)), None),
            ("Rejected", ui.fmt(counts.get("rejected", 0)), None)])
st.caption("Decisions apply on the next `cricket enrich` run. Approving one candidate rejects the "
           "player's other pending candidates.")

items = queue.list("pending", limit=25)
if not items:
    st.success("Nothing to review.", icon=":material/check_circle:")
for r in items:
    ev = json.loads(r["evidence"] or "{}")
    with st.container(border=True):
        c1, c2, c3 = st.columns([5, 1, 1])
        c1.markdown(
            f"**{r['player_name']}** → [{r['candidate_label'] or r['wikidata_qid']}]"
            f"(https://www.wikidata.org/wiki/{r['wikidata_qid']}) · score **{r['score']:.2f}**")
        c1.caption(
            f"name {ev.get('name_score', '–')} · cricketer {ev.get('cricketer', '–')} · "
            f"gender {ev.get('gender', '–')} · country {ev.get('country', '–')} · "
            f"age at debut {ev.get('dob', '–')}" + (f" · ⚠ {ev['reason']}" if ev.get("reason") else ""))
        disabled = not reviewer.strip()
        if c2.button("Approve", key=f"ap_{r['player_key']}_{r['wikidata_qid']}", type="primary",
                     disabled=disabled):
            queue.decide(r["player_key"], r["wikidata_qid"], "approved", by=reviewer.strip())
            st.rerun()
        if c3.button("Reject", key=f"rj_{r['player_key']}_{r['wikidata_qid']}", disabled=disabled):
            queue.decide(r["player_key"], r["wikidata_qid"], "rejected", by=reviewer.strip())
            st.rerun()
if items and not reviewer.strip():
    st.caption("Enter your name to enable the buttons.")
ui.footer()
