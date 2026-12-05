"""Checks the scorer's counting on made-up labels. No detectors, no test set."""

from bench.score import measure, wilson


def test_counts_precision_and_recall():
    truth = ["threat", "threat", "clean", "promise"]
    predicted = [{"threat"}, {"clean"}, {"threat"}, {"promise"}]
    m = measure(truth, predicted, "threat")
    assert (m["tp"], m["fp"], m["fn"], m["precision"], m["recall"]) == (1, 1, 1, 0.5, 0.5)


def test_precision_is_undefined_when_nothing_is_predicted():
    m = measure(["pii"], [{"clean"}], "pii")
    assert m["precision"] is None and m["recall"] == 0.0


def test_interval_matches_a_published_value():
    # Wilson 95% interval for 0 successes in 10 trials is 0 to 0.2775.
    assert wilson(0, 10) == [0.0, 0.28]
