"""The whole user journey, from registration to a downloaded report."""
import io

from openpyxl import load_workbook


def test_register_upload_ask_and_download(make_org):
    shop = make_org()
    uploaded = shop.upload()
    assert uploaded.status_code == 202, uploaded.text
    dataset = uploaded.json()
    assert (dataset["status"], dataset["row_count"]) == ("ready", 6), dataset

    detail = shop.get(f"/datasets/{dataset['id']}").json()
    assert {c["name"]: c["type"] for c in detail["columns"]} == {
        "order_date": "date", "product": "text", "category": "text", "quantity": "bigint", "total_price": "bigint"}

    events = shop.ask("total total_price by category", dataset["id"])
    steps = [d["step"] for name, d in events if name == "step"]
    assert steps == ["understanding", "sql_generation", "validation", "execution", "analysis_step",
                     "response", "visualization"]
    name, answer = events[-1]
    assert name == "result" and answer["status"] == "ok", answer
    assert {r["category"]: r["total_price"] for r in answer["rows"]} == {"Electronics": 45000, "Home": 10500}
    assert answer["chart"]["type"] == "bar" and answer["grounded"]

    csv = shop.get(f"/reports/{answer['run_id']}.csv")
    assert "Electronics,45000" in csv.content.decode("utf-8-sig")
    pdf = shop.get(f"/reports/{answer['run_id']}.pdf")
    assert pdf.content.startswith(b"%PDF")
    xlsx = load_workbook(io.BytesIO(shop.get(f"/reports/{answer['run_id']}.xlsx").content))
    assert xlsx["Data"].max_row == 3

    history = shop.get(f"/conversations/{answer['conversation_id']}").json()
    assert history["messages"][0]["sql"] == answer["sql"]
    board = shop.get("/dashboard").json()
    assert board["records"] == 6 and board["revenue"][0]["total"] == 55500
    charts = shop.get(f"/analytics/{dataset['id']}").json()["charts"]
    assert charts[0]["data"] == [{"label": "2026-10", "value": 3300}, {"label": "2026-11", "value": 18600},
                                 {"label": "2026-12", "value": 33600}]

    again = shop.ask("total total_price by category", dataset["id"])
    assert again[-1][1]["cached"] is True


def test_replacing_keeps_the_name_and_uses_new_rows(make_org):
    shop = make_org()
    first = shop.upload().json()
    second = shop.upload("order_date,product,category,quantity,total_price\n2026-12-01,Pen,Office,1,10\n",
                         dataset_id=first["id"]).json()
    assert (second["id"], second["table_name"], second["current_version"], second["row_count"]) == (
        first["id"], first["table_name"], 2, 1)
    answer = shop.ask("total total_price", first["id"])[-1][1]
    assert list(answer["rows"][0].values()) == [10]


def test_a_failed_replacement_leaves_the_old_data(make_org):
    shop = make_org()
    first = shop.upload().json()
    after = shop.upload("a,b\n", dataset_id=first["id"]).json()
    assert after["status"] == "failed" and "no valid data rows" in after["error"]
    assert after["current_version"] == 1 and after["row_count"] == 6


def test_messy_file(make_org):
    shop = make_org()
    content = ("id;Order Date;Amount (₹);note\n1;13/01/2026;₹1,23,456.50;a\n2;14/01/2026;500;\n"
               "2;14/01/2026;500;\nbroken;row\n3;15/01/2026;NULL;=cmd()\n").encode("utf-8")
    dataset = shop.upload(content, "messy").json()
    detail = shop.get(f"/datasets/{dataset['id']}").json()
    assert dataset["row_count"] == 4
    assert [c["type"] for c in detail["columns"]] == ["bigint", "date", "numeric", "text"]
    summary = detail["summary"]
    assert (summary["delimiter"], summary["duplicate_rows"], summary["malformed_rows"]) == (";", 1, 1)
    preview = shop.get(f"/datasets/{dataset['id']}/preview", params={"size": 2}).json()
    assert preview["has_more"] and preview["rows"][0]["amount"] == 123456.5


def test_rejected_files(make_org):
    shop = make_org()
    assert shop.upload(b"\x00\x01\x02" * 100, "binary").json()["status"] == "failed"
    assert shop.upload(b"", "empty").status_code == 400
    assert shop.upload(b"a\n" + b"1\n" * 1_100_000, "huge").status_code == 413
    assert shop.post("/datasets", files={"file": ("x.exe", b"a\n1\n")}).status_code == 400
