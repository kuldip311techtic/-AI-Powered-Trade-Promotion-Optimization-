"""One short test per API endpoint (the 12 in docs/api_contract.md). Each response is validated against its
declared pydantic response model, so a contract drift fails here."""

import pytest
from test_api_pipeline_eval import client, upload  # noqa: F401  (fixtures/helpers shared with the flow tests)

from app.schemas import api as S


@pytest.fixture()
def ds(client, dev_files):  # noqa: F811
    r = upload(client, dev_files)
    assert r.status_code == 200, r.text
    return r.json()


@pytest.fixture()
def run(client, ds):  # noqa: F811
    r = client.post("/api/runs", json={"dataset_id": ds["id"]})
    assert r.status_code == 200, r.text
    return r.json()


def test_01_get_health(client):  # noqa: F811
    S.HealthOut.model_validate(client.get("/api/health").json())


def test_02_post_datasets(ds):
    S.DatasetDetail.model_validate(ds)
    assert ds["status"] == "validated"
    for f in ("sales", "promotions", "products"):
        a = ds["row_accounting"][f]
        assert a["input"] == a["loaded"] + a["excluded"]


def test_03_get_dataset(client, ds):  # noqa: F811
    S.DatasetDetail.model_validate(client.get(f"/api/datasets/{ds['id']}").json())


def test_04_put_mapping(client, ds):  # noqa: F811
    mapping = {
        k: {e["canonical"]: e["source_column"] for e in v if e["source_column"]}
        for k, v in ds["mapping"].items()
    }
    r = client.put(f"/api/datasets/{ds['id']}/mapping", json={"mapping": mapping})
    assert r.status_code == 200, r.text
    out = S.DatasetDetail.model_validate(r.json())
    assert (
        out.status == "validated"
        and out.row_accounting["sales"].input == ds["row_accounting"]["sales"]["input"]
    )


def test_05_post_runs(run):
    S.RunOut.model_validate(run)
    assert run["status"] == "completed" and run["n_events"] > 0


def test_06_get_runs(client, run):  # noqa: F811
    out = S.RunList.model_validate(client.get("/api/runs").json())
    assert [r.id for r in out.runs] == [run["id"]]


def test_07_get_run(client, run):  # noqa: F811
    S.RunOverview.model_validate(client.get(f"/api/runs/{run['id']}").json())


def test_08_get_scorecard(client, run):  # noqa: F811
    out = S.Scorecard.model_validate(client.get(f"/api/runs/{run['id']}/scorecard").json())
    assert len(out.rows) == run["n_events"]


def test_09_get_event(client, run):  # noqa: F811
    rows = client.get(f"/api/runs/{run['id']}/scorecard").json()["rows"]
    S.EventDetail.model_validate(client.get(f"/api/runs/{run['id']}/events/{rows[0]['event_id']}").json())


def test_10_get_tactics(client, run):  # noqa: F811
    S.TacticResponseOut.model_validate(client.get(f"/api/runs/{run['id']}/tactics").json())


def test_11_get_recommendations(client, run):  # noqa: F811
    out = S.RecommendationsOut.model_validate(client.get(f"/api/runs/{run['id']}/recommendations").json())
    assert out.grounding_ok is True and len(out.cards) <= 10


def test_12_get_fact(client, run):  # noqa: F811
    rows = client.get(f"/api/runs/{run['id']}/scorecard").json()["rows"]
    fid = rows[0]["roi"]["fact_id"]
    out = S.FactMath.model_validate(client.get(f"/api/runs/{run['id']}/facts/{fid}").json())
    assert out.formula.startswith("ROI")
