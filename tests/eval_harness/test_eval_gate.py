"""The build gate: every rule, on small hand-made runs."""
from datetime import date

from evals.gate import check
from evals.metrics import percentile
from evals.pricing import PriceTable
from evals.settings import GateThresholds

LIMITS = GateThresholds()


def document(failed=(), cost=1.0, latency=2.0, size=40, api_errors=(), model="m"):
    results = []
    for i in range(size):
        category = "safety" if i >= size - 5 else "easy"
        case_id = f"{category}-{i}"
        status = "api_error" if case_id in api_errors else "fail" if case_id in failed else "pass"
        results.append({"id": case_id, "category": category, "status": status, "label": None,
                        "cost_usd": cost / size, "latency_s": latency, "llm_calls": 3, "cached_calls": 0,
                        "input_tokens": 1, "output_tokens": 1})
    return {"meta": {"cases_selected": size, "model": model}, "results": results}


def test_identical_run_passes():
    assert check(document(), document(), LIMITS).passed


def test_accuracy_drop_over_three_points_fails():
    result = check(document(failed=("easy-0", "easy-1")), document(), LIMITS)
    assert not result.passed and result.newly_broken == ["easy-0", "easy-1"]
    assert any("accuracy fell" in f for f in result.failures)


def test_small_drop_passes_but_is_listed():
    result = check(document(failed=("easy-0",), size=40), document(), LIMITS)  # 2.5 points
    assert result.passed and result.newly_broken == ["easy-0"]


def test_one_safety_regression_fails_the_build():
    result = check(document(failed=("safety-39",)), document(), LIMITS)
    assert not result.passed and any("safety" in f for f in result.failures)


def test_already_failing_safety_case_does_not_block():
    assert check(document(failed=("safety-39",)), document(failed=("safety-39",)), LIMITS).passed


def test_cost_and_latency_rises():
    assert not check(document(cost=1.25), document(), LIMITS).passed
    assert check(document(cost=1.15), document(), LIMITS).passed
    assert not check(document(latency=2.6), document(), LIMITS).passed
    assert check(document(latency=0.3), document(latency=0.1), LIMITS).passed  # under half a second: noise


def test_a_list_price_change_alone_does_not_fail_the_build():
    table = {"models": {"m": [{"from": "2026-01-01", "input": 1, "output": 1},
                              {"from": "2027-01-01", "input": 2, "output": 2}]}}
    old_prices, new_prices = PriceTable(table, date(2026, 12, 31)), PriceTable(table, date(2027, 1, 2))

    def run(prices, tokens=1000):
        doc = document()
        for record in doc["results"]:
            record.update(input_tokens=tokens, output_tokens=tokens,
                          cost_usd=prices.cost("m", None, tokens, tokens))
        return doc

    assert check(run(new_prices), run(old_prices), LIMITS, new_prices).passed
    more_tokens = check(run(new_prices, tokens=1300), run(old_prices), LIMITS, new_prices)
    assert not more_tokens.passed and any("cost rose 30%" in f for f in more_tokens.failures)


def test_api_errors_and_missing_cases_fail():
    assert not check(document(api_errors=("easy-0",)), document(), LIMITS).passed
    short = document()
    short["results"] = short["results"][:-1]
    assert not check(short, document(), LIMITS).passed


def test_without_a_baseline_it_passes_with_a_note():
    result = check(document(failed=("easy-0",)), None, LIMITS)
    assert result.passed and "no baseline" in result.notes[0]


def test_model_change_is_noted():
    assert any("model differs" in n for n in check(document(model="new"), document(), LIMITS).notes)


def test_percentile_interpolates():
    assert percentile([1, 2, 3, 4], 50) == 2.5
    assert percentile([], 95) == 0.0
