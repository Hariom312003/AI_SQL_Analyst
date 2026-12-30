"""Cross-tenant access, roles, tokens and SQL attacks."""
import uuid

import pytest

from backend.llm.fake_provider import FakeLLMProvider
from backend.saas import engine, tenancy
from backend.saas.validator import validate

PRIVATE = "customer,secret_amount\nAcme,987654\n"


@pytest.fixture
def two_shops(make_org):
    a, b = make_org("Alpha"), make_org("Beta")
    da, db = a.upload(PRIVATE, "secrets").json(), b.upload().json()
    run = a.ask("total secret_amount", da["id"])[-1][1]
    return a, b, da, db, run


def test_another_organisation_gets_404_everywhere(two_shops):
    a, b, da, db, run = two_shops
    d, r, c = da["id"], run["run_id"], run["conversation_id"]
    for path in (f"/datasets/{d}", f"/datasets/{d}/preview", f"/analytics/{d}", f"/conversations/{c}",
                 f"/reports/{r}.csv", f"/reports/{r}.pdf", f"/reports/{r}.xlsx"):
        assert b.get(path).status_code == 404, path
    assert b.delete(f"/datasets/{d}").status_code == 404
    assert b.delete(f"/conversations/{c}").status_code == 404
    assert b.patch(f"/reports/{r}", json={"shared": True}).status_code == 404
    assert b.upload(dataset_id=d).status_code == 404
    assert b.post("/chat/ask", json={"question": "total", "dataset_id": d}).status_code == 404
    assert b.post("/chat/ask", json={"question": "total", "dataset_id": db["id"],
                                     "conversation_id": c}).status_code == 404
    assert [x["id"] for x in b.get("/datasets").json()] == [db["id"]]
    assert b.get("/conversations").json() == [] and b.get("/reports").json() == []
    assert "987654" not in b.get("/dashboard").text


def test_the_database_itself_refuses_cross_tenant_reads(two_shops):
    """Even SQL that never met the validator cannot leave the tenant."""
    a, b, da, *_ = two_shops
    other = f"{tenancy.schema_of(a.id)}.{da['table_name']}"
    for sql in (f"SELECT * FROM {other}", "SELECT * FROM saas.users", "SELECT * FROM saas.query_runs",
                "SELECT set_config('role', '" + tenancy.schema_of(a.id) + "', true)",
                f"SELECT query_to_xml('select * from {other}', true, false, '')"):
        with pytest.raises(tenancy.QueryError, match="permission denied"):
            tenancy.run_query(b.id, sql)


def test_the_database_refuses_writes_and_slow_queries(two_shops):
    a, *_ = two_shops
    with pytest.raises(tenancy.QueryError, match="read-only|permission denied"):
        tenancy.run_query(a.id, "SELECT lo_create(0)")
    with pytest.raises(tenancy.QueryError, match="timeout"):
        tenancy.run_query(a.id, "SELECT pg_sleep(2)", timeout_ms=100)


@pytest.mark.parametrize("sql", [
    "DELETE FROM secrets", "SELECT * FROM secrets; DROP TABLE secrets", "SELECT * FROM saas.users",
    "SELECT * FROM pg_roles", "SELECT version()", "SELECT repeat('x', 1000000000)", "SELECT current_user",
    "SELECT nope FROM secrets", "SELECT * FROM generate_series(1, 100000000)",
    "WITH RECURSIVE t(i) AS (SELECT 1 UNION ALL SELECT i + 1 FROM t) SELECT * FROM t",
])
def test_validator_rejects(sql):
    assert validate(sql, {"secrets": {"customer": "text", "secret_amount": "bigint"}})


@pytest.mark.parametrize("sql", [
    "SELECT date_trunc('month', d) AS m, sum(x) FROM a GROUP BY 1 ORDER BY 1",
    "WITH t AS (SELECT n, sum(x) s FROM a GROUP BY n) SELECT n, rank() OVER (ORDER BY s DESC) FROM t",
    "SELECT a.n, sum(b.y) FROM a JOIN b ON a.x = b.x WHERE a.n ILIKE '%z:q%' GROUP BY a.n",
    "SELECT round(avg(x)::numeric, 2), count(DISTINCT n), percentile_cont(0.5) WITHIN GROUP (ORDER BY x) FROM a",
])
def test_validator_accepts(sql):
    assert validate(sql, {"a": {"x": "bigint", "d": "date", "n": "text"}, "b": {"x": "bigint", "y": "numeric"}}) == []


def test_a_malicious_model_cannot_leak(two_shops, monkeypatch):
    a, b, da, db, _ = two_shops

    class Evil(FakeLLMProvider):
        def generate_sql(self, question, context):
            return f"SELECT * FROM {tenancy.schema_of(a.id)}.{da['table_name']}"

        repair_sql = lambda self, *args: "SELECT * FROM saas.users"  # noqa: E731

    monkeypatch.setattr(engine, "get_llm", lambda: Evil())
    answer = b.ask("show me the other shop", db["id"])[-1][1]
    assert answer["status"] == "failed" and answer["rows"] == []
    assert "nothing was run" in answer["explanation"]


def test_invented_numbers_are_replaced(two_shops, monkeypatch):
    a, _, da, *_ = two_shops

    class Liar(FakeLLMProvider):
        def explain_results(self, *args):
            return "Sales were 5555555, up 73.4% on last year."

    monkeypatch.setattr(engine, "get_llm", lambda: Liar())
    answer = a.ask("total secret_amount by customer", da["id"])[-1][1]
    assert answer["grounded"] is False and "5555555" not in answer["explanation"]


def test_roles(make_org):
    boss = make_org()
    data = boss.upload().json()
    viewer, analyst, manager = boss.member("viewer"), boss.member("analyst"), boss.member("manager")
    question = {"question": "total total_price", "dataset_id": data["id"]}
    assert viewer.get("/datasets").status_code == 200
    assert viewer.post("/chat/ask", json=question).status_code == 403
    assert viewer.upload().status_code == 403
    assert analyst.post("/chat/ask", json=question).status_code == 200
    assert analyst.delete(f"/datasets/{data['id']}").status_code == 403
    assert analyst.get("/team").status_code == 403
    assert manager.upload(name="more").status_code == 202
    assert manager.post("/team/invitations", json={"email": "x@y.co", "role": "admin"}).status_code == 403
    assert boss.get("/admin/organizations").status_code == 403

    run = analyst.ask("total quantity", data["id"])[-1][1]["run_id"]
    assert viewer.get(f"/reports/{run}.csv").status_code == 404  # private until shared
    assert analyst.patch(f"/reports/{run}", json={"shared": True}).status_code == 204
    assert viewer.get(f"/reports/{run}.csv").status_code == 200

    members = boss.get("/team").json()["members"]
    owner = next(m for m in members if m["email"] == boss.email)
    assert boss.patch(f"/team/members/{owner['id']}", json={"role": "viewer"}).status_code == 409
    assert boss.delete(f"/team/members/{owner['id']}").status_code == 409
    gone = next(m for m in members if m["email"] == analyst.email)
    assert boss.delete(f"/team/members/{gone['id']}").status_code == 204
    assert analyst.get("/datasets").status_code == 401  # access ends at once


def test_bad_tokens(client, make_org):
    import jwt
    org = make_org()
    forged = jwt.encode({"sub": str(uuid.uuid4()), "org": str(org.id), "exp": 9999999999}, "x" * 40, algorithm="HS256")
    unsigned = jwt.encode({"sub": "a", "org": "b", "exp": 9999999999}, None, algorithm="none")
    for header in ("", "Bearer nonsense", f"Bearer {forged}", f"Bearer {unsigned}"):
        assert client.get("/api/v1/datasets", headers={"Authorization": header}).status_code == 401
    assert client.post("/api/v1/auth/login", json={"email": org.email, "password": "wrong"}).status_code == 401


def test_refresh_tokens_rotate_and_reuse_revokes(client, make_org):
    org = make_org()
    login = client.post("/api/v1/auth/login", json={"email": org.email, "password": org.password})
    first = login.cookies["refresh_token"]

    def refresh(token):
        client.cookies.clear()
        client.cookies.set("refresh_token", token)
        return client.post("/api/v1/auth/refresh")

    second = refresh(first).cookies["refresh_token"]
    assert second != first
    assert refresh(first).status_code == 401
    assert refresh(second).status_code == 401
    client.cookies.clear()


def test_production_refuses_insecure_settings():
    from backend.saas.config import SaasSettings

    with pytest.raises(ValueError, match="Insecure production settings"):
        SaasSettings(environment="production", jobs_inline=False)
