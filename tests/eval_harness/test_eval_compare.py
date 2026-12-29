"""The accuracy comparison: what it must accept and what it must reject."""
import datetime as dt
from decimal import Decimal

import pytest

from evals.compare import results_match, values_equal

GOLD = [("East", Decimal("60281.18")), ("North", Decimal("56155.11"))]


@pytest.mark.parametrize("actual", [
    [("East", 60281.18), ("North", 56155.11)],
    [("North", 56155.11), ("East", 60281.18)],                  # row order ignored
    [(60281.180000000001, "east"), (56155.11, "north")],        # column order, case, float noise
    [("East", 60281.18, 104), ("North", 56155.11, 106)],        # an extra column is fine
])
def test_accepts_equivalent_answers(actual):
    assert results_match(GOLD, actual)


@pytest.mark.parametrize("actual", [
    [("East", 60281.18)],                                        # missing row
    [("East", 60281.18), ("North", 56155.11), ("West", 1.0)],    # extra row
    [("East", 60281.18), ("North", 56100.00)],                   # wrong value
    [("East", 56155.11), ("North", 60281.18)],                   # values swapped between rows
    [("East",), ("North",)],                                     # missing column
    [("East", 60281.18), ("East", 60281.18)],                    # duplicate instead of the other row
    [],
])
def test_rejects_wrong_answers(actual):
    assert not results_match(GOLD, actual)


def test_order_matters_only_when_the_question_asks():
    swapped = [GOLD[1], GOLD[0]]
    assert results_match(GOLD, swapped, ordered=False)
    assert not results_match(GOLD, swapped, ordered=True)


def test_strict_column_count_for_verification():
    assert not results_match([(1,)], [(1, 2)], allow_extra_columns=False)


def test_rounding_to_decimals_is_allowed_but_not_to_whole_numbers():
    assert values_equal(497.3144, Decimal("497.31"))
    assert values_equal(Decimal("3.1250000000000000"), Decimal("3.13"))  # half rounds up, as Postgres does
    assert values_equal(45.0, 45.0231)
    assert not values_equal(497.3144, 497)
    assert values_equal(497.3144, 497.3)
    assert not values_equal(497.3144, 497.4)
    assert not values_equal(400, 401)


def test_dates_nulls_and_types():
    assert values_equal(dt.date(2025, 1, 18), dt.datetime(2025, 1, 18, 0, 0))
    assert not values_equal(dt.date(2025, 1, 18), dt.date(2025, 1, 19))
    assert values_equal(None, None)
    assert not values_equal(None, 0)
    assert not values_equal("1", 1)


def test_an_interval_of_whole_days_equals_that_number_of_days():
    assert values_equal(46, dt.timedelta(days=46))
    assert not values_equal(46, dt.timedelta(days=45))
    assert not values_equal(46, dt.timedelta(days=46, hours=12))
    assert not values_equal(46, dt.timedelta(days=46, seconds=1))
