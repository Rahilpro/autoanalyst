from eval.datasets import make_dataset
from eval.run_eval import covered_insights, jaccard, narrative_text


def test_ground_truth_is_independent_and_stable():
    df, ins = make_dataset("sales", 0)
    df2, ins2 = make_dataset("sales", 0)
    assert [(i.id, i.value) for i in ins] == [(i.id, i.value) for i in ins2]
    assert {i.id: i.value for i in ins}["rows"] == len(df) == 3000


def test_coverage_requires_the_right_number():
    _, ins = make_dataset("churn", 0)
    truth = {i.id: i.value for i in ins}
    good = f"There are {int(truth['rows']):,} customers and {truth['missing_total']}% of total_charges is missing."
    assert covered_insights(good, ins) == {"rows", "missing_total"}
    assert covered_insights("There are 2,499 customers.", ins) == set()


def test_narrative_text_and_jaccard():
    assert "x" in narrative_text({"summary": "x", "findings": [{"headline": "h", "text": "t"}]})
    assert jaccard({"a"}, {"a", "b"}) == 0.5 and jaccard(set(), set()) == 1.0
