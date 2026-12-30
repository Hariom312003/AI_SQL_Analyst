"""The check on written answers: rounding and dates pass, invented figures do not."""
import pytest

from backend.saas import analysis

ROWS = [{"region": "East", "revenue": 46010.52}, {"region": "North", "revenue": 42319.14},
        {"region": "South", "revenue": 101899.95}, {"region": "West", "revenue": 497.31}]


def unsupported(text):
    columns = ["region", "revenue"]
    return analysis.ungrounded_numbers(text, "Revenue by region?", columns, ROWS,
                                       analysis.analyze("Revenue by region?", columns, ROWS))


@pytest.mark.parametrize("text", [
    "East made $46,010.52.",
    "East made $46,010, then North at $42,319.",   # decimals cut off
    "East reached roughly $46.0k.",
    "North is at 42.3k.",
    "South generated over $100,000 in revenue.",
    "West averages nearly $500.",
    "Orders from December 1 through December 31.",
    "The quarter ended on 30 September.",
])
def test_accepts_rounded_figures_and_dates(text):
    assert unsupported(text) == []


@pytest.mark.parametrize("text", [
    "East made $47,000.",
    "East made roughly $52,000.",          # too far off to be rounding
    "South generated over $102,000.",      # the real figure is below this
    "East made $46,000.",                  # rounded, but presented as exact
    "East reached 52.0k.",
    "West sold 31 units.",
    "In December, 31 orders were placed.",
])
def test_still_rejects_invented_figures(text):
    assert unsupported(text)
