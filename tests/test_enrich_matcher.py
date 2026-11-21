from datetime import date

from cricket.enrich.matcher import PlayerRecord, decide, name_similarity, score_candidate
from cricket.enrich.review_queue import ReviewQueue
from cricket.enrich.wikidata import WikidataPerson


def player(**kw) -> PlayerRecord:
    base = dict(player_key="p1", player_name="JJ Bumrah", unique_name="JJ Bumrah", alt_names=(),
                gender="male", cricinfo_ids=(), cricketarchive_ids=(),
                first_match_date=date(2013, 4, 4), n_matches=200, international_teams=("India",))
    base.update(kw)
    return PlayerRecord(**base)


def person(**kw) -> WikidataPerson:
    base = dict(qid="Q1", label="Jasprit Bumrah", gender="male", is_cricketer=True,
                sport_countries={"India"}, dob=date(1993, 12, 6))
    base.update(kw)
    return WikidataPerson(**base)


def test_initials_vs_full_name():
    assert name_similarity(["JJ Bumrah"], ["Jasprit Jasbirsingh Bumrah"]) > 0.95
    assert name_similarity(["V Kohli"], ["Virat Kohli"]) > 0.95
    assert name_similarity(["V Kohli"], ["Anil Kohli"]) < 0.5
    assert name_similarity(["AB de Villiers"], ["Abraham Benjamin de Villiers"]) > 0.95


def test_strong_candidate_auto_accepts():
    s = score_candidate(player(), person())
    assert s.score >= 0.9
    assert decide([s], auto=0.9, review=0.6, margin=0.1)[0] == "auto"


def test_different_cricinfo_id_is_hard_reject():
    s = score_candidate(player(cricinfo_ids=("625383",)), person(cricinfo_ids={"999"}))
    assert s.score == 0 and s.reason == "different Cricinfo ID"


def test_gender_and_age_evidence_lower_the_score():
    good = score_candidate(player(), person()).score
    wrong_gender = score_candidate(player(), person(gender="female")).score
    too_young = score_candidate(player(), person(dob=date(2010, 1, 1))).score
    assert wrong_gender < good and too_young < good - 0.4


def test_close_runner_up_goes_to_review_not_auto():
    a = score_candidate(player(), person(qid="Q1"))
    b = score_candidate(player(), person(qid="Q2"))
    decision, _ = decide([a, b], auto=0.9, review=0.6, margin=0.1)
    assert decision == "review"  # two equally plausible people: a human decides


def test_review_queue_never_overwrites_decisions(tmp_path):
    q = ReviewQueue(tmp_path / "r.sqlite")
    q.add_pending("p1", "Q1", player_name="X", label="X One", score=0.7, evidence={})
    q.add_pending("p1", "Q2", player_name="X", label="X Two", score=0.65, evidence={})
    q.decide("p1", "Q1", "approved", by="tester")
    # approving one closes the other candidate for the same player
    assert q.decisions() == {("p1", "Q1"): "approved", ("p1", "Q2"): "rejected"}
    # a later pipeline run re-adding the candidate must not reopen it
    q.add_pending("p1", "Q1", player_name="X", label="X One", score=0.99, evidence={})
    assert q.decisions()[("p1", "Q1")] == "approved"


def test_review_csv_roundtrip(tmp_path):
    q = ReviewQueue(tmp_path / "r.sqlite")
    q.add_pending("p9", "Q9", player_name="Y", label="Y", score=0.7, evidence={})
    csv_path = tmp_path / "queue.csv"
    assert q.export_csv(csv_path) == 1
    csv_path.write_text(csv_path.read_text().replace(",pending,", ",rejected,"))
    assert q.import_csv(csv_path, by="intern") == 1
    assert q.decisions() == {("p9", "Q9"): "rejected"}
