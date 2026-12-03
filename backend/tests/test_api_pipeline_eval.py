import json
from pathlib import Path

import pandas as pd
import pytest
from fastapi.testclient import TestClient

import eval.run_eval as ev
from app.db import tenant as T
from app.db.models import EventResult, Finding, Product, PromoEvent, Recommendation
from app.schemas import api as S
from app.schemas.examples import EXAMPLES
from app.services import analysis as analysis_svc
from app.services import ingestion as ingestion_svc
from eval.metrics import per_event_table, worst_events

ROOT = Path(__file__).resolve().parents[2]


# ---------------- contract
def test_thirteen_endpoints_each_with_a_valid_example():
    assert len(S.ENDPOINTS) == 13  # the 11 in the spec + PUT mapping + scorecard results.json
    for method, path, _, model in S.ENDPOINTS:
        assert EXAMPLES[(method, path)] is not None
        model.model_validate(EXAMPLES[(method, path)])


def test_docs_are_in_sync_with_schemas():
    import subprocess
    import sys

    r = subprocess.run([sys.executable, str(ROOT / "scripts" / "gen_api_contract.py"), "--check"])
    assert r.returncode == 0, "run `make contract`"


def test_openapi_declares_every_endpoint_with_a_response_model(db):
    from app.main import app

    spec = app.openapi()
    for method, path, _, model in S.ENDPOINTS:
        op = spec["paths"][path]
        assert method.lower() in op, path
        assert model.__name__ in json.dumps(op[method.lower()]["responses"]["200"]), path


# ---------------- ingestion service + stub pipeline
def test_ingest_then_run_stub_pipeline(db, storage, dev_files):
    ds = ingestion_svc.ingest_dataset(db, dev_files, name="dev", storage=storage)
    assert ds.status == "validated"
    acc = ds.row_accounting
    assert all(a["input"] == a["loaded"] + a["excluded"] for a in acc.values())
    assert len(T.fetch_all(db, Product)) == 20 and len(T.fetch_all(db, PromoEvent)) == 150
    assert storage.exists(ds.source_files[0]["storage_key"])
    run = analysis_svc.create_run(db, ds.id)
    run = analysis_svc.run_analysis(run.id, session=db)
    assert (
        run.status == "completed"
        and run.engine_version == "m4-1.0"
        and run.message.startswith("150 events analysed")
    )
    from app.db.models import BaselineWeek, EventResult, Finding, TacticResponse

    assert len(T.fetch_all(db, EventResult)) == 150 and len(T.fetch_all(db, BaselineWeek)) == 7483
    assert T.fetch_all(db, TacticResponse) and {f.fact_id for f in T.fetch_all(db, Finding)} >= {
        "portfolio:roi",
        "portfolio:trade_spend",
    }
    assert {"started_at", "finished_at"} <= {
        k for k in ("started_at", "finished_at") if getattr(run, k)
    } and run.timings["engine_s"] >= 0
    assert run.config_snapshot["llm"]["temperature"] == 0.2


def test_run_requires_a_validated_dataset(db):
    with pytest.raises(analysis_svc.AnalysisError):
        analysis_svc.create_run(db, "missing")


# ---------------- HTTP
@pytest.fixture()
def client(db, storage, monkeypatch):
    from app.main import app

    monkeypatch.setattr(ingestion_svc, "get_storage", lambda cfg=None: storage)
    with TestClient(app) as c:
        yield c


def upload(client, files):
    return client.post("/api/datasets", files=[("files", (n, b)) for n, b in files])


def test_http_flow_with_empty_states(client, dev_files):
    assert client.get("/api/health").json()["status"] == "ok"
    r = upload(client, dev_files)
    assert r.status_code == 200, r.text
    ds = r.json()
    S.DatasetDetail.model_validate(ds)
    assert ds["status"] == "validated" and ds["summary"]["issue_counts"]["V1"] == 3
    assert client.get(f"/api/datasets/{ds['id']}").json()["id"] == ds["id"]
    run = client.post("/api/runs", json={"dataset_id": ds["id"]}).json()
    S.RunOut.model_validate(run)
    rid = run["id"]
    assert [x["id"] for x in client.get("/api/runs").json()["runs"]] == [rid]
    for path, model in [
        ("", S.RunOverview),
        ("/scorecard", S.Scorecard),
        ("/tactics", S.TacticResponseOut),
        ("/recommendations", S.RecommendationsOut),
    ]:
        r = client.get(f"/api/runs/{rid}{path}")
        assert r.status_code == 200, (path, r.text)
        model.model_validate(r.json())
    recs = client.get(f"/api/runs/{rid}/recommendations").json()
    assert (
        recs["mode"] == "template"
        and len(recs["cards"]) == 10
        and recs["grounding_ok"] is True
        and recs["shortlist"]
    )
    sc = client.get(f"/api/runs/{rid}/scorecard").json()["rows"]
    assert len(sc) == 150 and all(r["roi"]["fact_id"] for r in sc)
    ev0 = client.get(f"/api/runs/{rid}/events/{sc[0]['event_id']}").json()
    assert ev0["weekly"] and ev0["baseline_method"] == "regression"
    fid = sc[0]["roi"]["fact_id"]
    assert client.get(f"/api/runs/{rid}/facts/{fid}").json()["inputs"]
    assert client.get(f"/api/runs/{rid}").json()["executive_summary"]["grounding_ok"] is True
    assert client.get(f"/api/runs/{rid}/events/nope").status_code == 404
    assert client.get(f"/api/runs/{rid}/facts/evt:x:roi").status_code == 404
    assert client.get("/api/runs/nope").status_code == 404
    assert client.get("/api/datasets/nope").status_code == 404
    assert client.post("/api/runs", json={"dataset_id": "nope"}).status_code == 404


def test_http_bad_uploads(client):
    assert upload(client, [("notes.txt", b"hello")]).status_code == 422
    assert upload(client, [("sales.csv", b"a,b\n1,2\n")]).status_code == 422


def test_http_results_endpoints_render_engine_rows(client, db, dev_files):
    """When M2-M4 write rows, the endpoints must shape them into the contract.

    Checked with hand-inserted rows.
    """
    ds = client.post("/api/datasets", files=[("files", (n, b)) for n, b in dev_files]).json()
    rid = analysis_svc.create_run(db, ds["id"]).id  # created, not analysed: the rows below are hand-written
    promo = T.fetch_all(db, PromoEvent)[0]
    em = EventResult(
        tenant_id=T.DEMO_TENANT_ID,
        run_id=rid,
        promotion_id=promo.id,
        event_code=promo.event_code,
        sku=promo.sku,
        retailer=promo.retailer,
        tactic=promo.tactic,
        depth=0.18,
        depth_band="16-25%",
        baseline_units=1200,
        gross_incremental_units=960,
        lift_pct=0.8,
        post_promo_dip_units=150,
        cannibalized_units=130,
        net_units=680,
        trade_spend=1555.2,
        incremental_margin=1277.5,
        roi=-0.179,
        verdict="Loser",
        fact_ids={"roi": f"evt:{promo.event_code}:roi"},
    )
    db.add(em)
    db.add(
        Finding(
            tenant_id=T.DEMO_TENANT_ID,
            run_id=rid,
            fact_id=f"evt:{promo.event_code}:roi",
            value=-0.179,
            unit="ratio",
            label="ROI",
            math={
                "formula": "ROI = (m - s) / s",
                "inputs": [{"name": "Trade spend", "value": 1555.2, "unit": "usd"}],
                "steps": ["..."],
            },
        )
    )
    db.add(
        Recommendation(
            tenant_id=T.DEMO_TENANT_ID,
            run_id=rid,
            rank=1,
            rule_id="R1",
            priority=10.0,
            confidence="Low",
            card={
                "title": "t",
                "action": "a",
                "why": "w",
                "expected_impact": "e",
                "fact_ids": [],
                "caveats": ["low evidence"],
            },
            source="template",
            grounding_ok=True,
        )
    )
    db.commit()
    sc = client.get(f"/api/runs/{rid}/scorecard").json()["rows"]
    assert (
        sc[0]["lift_pct"]["value"] == 80.0
        and sc[0]["depth"]["value"] == 18.0
        and sc[0]["roi"]["fact_id"].endswith(":roi")
    )
    detail = client.get(f"/api/runs/{rid}/events/{em.id}")
    assert detail.status_code == 200 and detail.json()["metrics"]["roi"]["value"] == -0.179
    assert client.get(f"/api/runs/{rid}/facts/{em.fact_ids['roi']}").json()["formula"].startswith("ROI")
    recs = client.get(f"/api/runs/{rid}/recommendations").json()
    assert recs["mode"] == "template" and recs["cards"][0]["rule_id"] == "R1"
    ov = client.get(f"/api/runs/{rid}").json()
    assert ov["verdict_counts"] == {"Loser": 1}


# ---------------- eval harness
def test_eval_skeleton_runs_same_pipeline_and_labels_synthetic(tmp_path):
    out = tmp_path / "results.json"
    res = ev.run_eval("test", out)
    assert json.loads(out.read_text())["label"] == "SYNTHETIC"
    assert res["split"] == "test" and res["run"]["engine_version"].startswith("m4")
    assert res["pipeline"].endswith("(same as the app)")
    assert set(res["metrics"]) == {f"S{i}" for i in range(1, 9)}
    assert res["metrics"]["S1"]["status"] == "PASS" and res["metrics"]["S1"]["value"] == 1.0
    assert all(res["metrics"][f"S{i}"]["status"] in ("PASS", "FAIL") for i in range(2, 7))
    assert res["metrics"]["S6"]["value"] == 1.0 and res["metrics"]["S6"]["unsupported_claims"] == 0
    s7 = res["metrics"]["S7"]
    assert s7["status"] == "PASS" and s7["seconds"]["total"] <= 120 and s7["rows_total"] >= 9000
    assert s7["llm_cost_usd_measured"] == 0.0 and s7["llm_cost_usd_live_estimate"] > 0
    assert res["metrics"]["S8"]["status"] == "never computed"
    assert res["n_truth_events"] == len(res["per_event_error"]) == 166
    acc = res["ingestion_row_accounting"]
    assert all(a["input"] == a["loaded"] + a["excluded"] for a in acc.values())


def test_eval_dev_split_is_never_labelled_a_score(tmp_path):
    res = ev.run_eval("dev", tmp_path / "r.json")
    assert "tuning only" in res["label"]


def test_scoring_tables_rank_the_worst_events():
    truth = pd.read_csv(ROOT / "data" / "test" / "truth" / "events_truth.csv").head(15)
    est = truth[["event_code", "gross_incremental_units", "roi", "verdict"]].copy()
    est["gross_incremental_units"] *= [1.0 + 0.05 * i for i in range(15)]
    est["roi"] = -est["roi"].abs() * 0 + est["roi"]
    table = per_event_table(truth, est)
    assert table["gross_error_pct"].notna().all()
    worst = worst_events(table, 10)
    assert len(worst) == 10 and worst["gross_error_pct"].is_monotonic_decreasing
    assert worst.iloc[0]["event_code"] == truth.iloc[14]["event_code"]
    assert per_event_table(truth, est.iloc[0:0])["est_gross"].isna().all()
