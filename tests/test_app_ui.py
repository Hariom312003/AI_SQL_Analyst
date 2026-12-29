"""Runs the real Streamlit script with the backend's HTTP calls faked."""
from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import pytest
import requests
from streamlit.testing.v1 import AppTest

APP = str(Path(__file__).resolve().parents[1] / "app.py")
DATASET = {"id": "d1", "name": "orders_demo", "table_name": "ds_orders_demo_1",
           "row_count": 400, "original_filename": "orders_demo.csv"}


class Reply:
    def __init__(self, body, status_code: int = 200):
        self.body, self.status_code = body, status_code

    def json(self):
        return self.body

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(f"{self.status_code} error")


def _run(monkeypatch, routes: dict):
    """`routes` maps the end of a URL to a reply body, or to an exception to raise."""
    monkeypatch.setenv("API_BASE_URL", "http://backend.test/api/v1")  # not localhost: nothing is auto-started

    def get(url, **kwargs):
        for ending, body in routes.items():
            if url.endswith(ending):
                if isinstance(body, Exception):
                    raise body
                return Reply(body)
        raise AssertionError(f"unexpected GET {url}")

    with patch("requests.get", side_effect=get), patch("requests.post", return_value=Reply(DATASET)) as post:
        page = AppTest.from_file(APP, default_timeout=30).run()
    assert not page.exception
    return page, post


def test_a_busy_server_does_not_get_another_copy_of_the_sample(monkeypatch):
    _, post = _run(monkeypatch, {"/datasets": requests.ReadTimeout("busy")})

    post.assert_not_called()


def test_an_empty_database_still_gets_the_sample(monkeypatch):
    _, post = _run(monkeypatch, {"/datasets": []})

    assert [c.args[0].rsplit("/", 2)[-2:] for c in post.call_args_list] == [["datasets", "upload"]]


@pytest.mark.parametrize("profit, card", [(29838.861, {"Gross Profit": "$29,838.86"}), (None, {})])
def test_the_dashboard_shows_the_servers_full_table_figures(monkeypatch, profit, card):
    summary = {"revenue": 198925.74, "profit": profit, "customers": 25, "orders": 400, "aov": 497.31435}
    page, post = _run(monkeypatch, {
        "/datasets": [DATASET],
        "/dashboard": {"kpi_cards": [], "charts": [], "sales_summary": summary},
    })

    assert {m.label: m.value for m in page.metric} == {
        "Revenue (Est)": "$198,925.74", "Orders Invoiced": "400", "Unique Customers": "25",
        "AOV": "$497.31", **card,
    }
    post.assert_not_called()


@pytest.mark.parametrize("failure", [requests.ReadTimeout("busy"), requests.ConnectionError("starting")])
def test_a_dashboard_that_cannot_load_says_so_instead_of_guessing(monkeypatch, failure):
    page, _ = _run(monkeypatch, {"/datasets": [DATASET], "/dashboard": failure})

    assert [m.value for m in page.metric] == ["-"] * 4
    assert "Couldn't load" in page.warning[0].value


@pytest.mark.parametrize("status", [502, 504])
def test_a_model_failure_shows_the_servers_reason_in_chat(monkeypatch, status):
    page, post = _run(monkeypatch, {"/datasets": [DATASET], "/dashboard": {"sales_summary": {}, "charts": []}})
    post.return_value = Reply({"detail": "The AI model (x) is overloaded."}, status)

    with patch("requests.get", return_value=Reply([DATASET])), patch("requests.post", post):
        page.sidebar.radio[0].set_value("💬 AI Chat").run()
        page.chat_input[0].set_value("total revenue?").run()

    assert [e.value for e in page.error] == ["Error querying backend: The AI model (x) is overloaded."]
