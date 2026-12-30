import re
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import update


@pytest.fixture
def outbox(client, monkeypatch):
    from backend.saas import mail
    from backend.saas.config import get_settings

    sent: list[tuple[str, str]] = []
    monkeypatch.setattr(get_settings(), "smtp_host", "smtp.test")
    monkeypatch.setattr(get_settings(), "public_url", "https://analyst.test")
    monkeypatch.setattr(mail, "send", lambda to, subject, body: sent.append((to, body)))
    return sent


def forgot(client, email):
    return client.post("/api/v1/auth/password/forgot", json={"email": email})


def reset(client, token, password="a-brand-new-password"):
    return client.post("/api/v1/auth/password/reset", json={"token": token, "password": password})


def token_in(body):
    return re.search(r"https://analyst\.test/reset#(\S+)", body).group(1)


def test_reset_changes_the_password_once_and_ends_sessions(client, make_org, outbox):
    org = make_org()
    assert forgot(client, org.email).status_code == 202
    assert [to for to, _ in outbox] == [org.email]
    token = token_in(outbox[0][1])
    cookie = client.cookies.get("refresh_token")
    assert reset(client, token).status_code == 204
    client.cookies.set("refresh_token", cookie)
    assert client.post("/api/v1/auth/refresh").status_code == 401
    old = client.post("/api/v1/auth/login", json={"email": org.email, "password": org.password})
    new = client.post("/api/v1/auth/login", json={"email": org.email, "password": "a-brand-new-password"})
    assert (old.status_code, new.status_code) == (401, 200)
    assert reset(client, token, "yet-another-password").status_code == 400


def test_unknown_address_gets_the_same_reply_and_no_email(client, make_org, outbox):
    known = forgot(client, make_org().email)
    unknown = forgot(client, "nobody@example.com")
    assert (known.status_code, known.json()) == (unknown.status_code, unknown.json())
    assert len(outbox) == 1


def test_a_newer_link_or_an_expired_one_does_not_work(client, make_org, outbox):
    from backend.saas.db import PasswordReset, SessionLocal

    org = make_org()
    forgot(client, org.email)
    forgot(client, org.email)
    first, second = (token_in(body) for _, body in outbox)
    assert reset(client, first).status_code == 400
    with SessionLocal.begin() as db:
        db.execute(update(PasswordReset).values(expires_at=datetime.now(timezone.utc) - timedelta(seconds=1)))
    assert reset(client, second).status_code == 400


def test_nothing_is_sent_when_email_is_not_set_up(client, make_org):
    assert client.get("/api/v1/auth/options").json()["password_reset_email"] is False
    assert forgot(client, make_org().email).status_code == 202


def test_operator_can_print_a_link(client, make_org, monkeypatch, capsys):
    from backend.saas import admin

    org = make_org()
    monkeypatch.setattr("sys.argv", ["admin", "reset-link", org.email])
    admin.main()
    token = capsys.readouterr().out.split("/reset#")[1].split()[0]
    assert reset(client, token).status_code == 204
