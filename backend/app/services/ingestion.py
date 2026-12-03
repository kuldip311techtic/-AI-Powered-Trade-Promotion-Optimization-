"""M1 ingestion service: store the files, suggest/apply the column mapping, run the pure engine rules,
persist rows, issues and row accounting. Nothing is computed here; analysis only starts at POST /runs on a
validated dataset."""

from __future__ import annotations

import copy
import os
import uuid
from collections import Counter

import pandas as pd
from sqlalchemy.orm import Session

from app.config import load_config, settings
from app.db import tenant as T
from app.db.models import AnalysisRun, ColumnMapping, Dataset, Product, PromoEvent, SalesWeek, ValidationIssue
from app.engine import client_import as client
from app.engine import ingest as eng
from app.engine import plan_import as plan
from app.storage import Storage, get_storage

IngestError = eng.IngestError


def saved_mapping(session: Session, tid: str) -> dict:
    return {m.kind: m.mapping for m in T.fetch_all(session, ColumnMapping, tid)}


def _save_mapping(session: Session, tid: str, info: dict) -> None:
    for kind, v in info.items():
        T.scoped_delete(session, ColumnMapping, tid, ColumnMapping.kind == kind)
        session.add(
            T.new_row(
                ColumnMapping,
                tid,
                kind=kind,
                mapping={e["canonical"]: e["source_column"] for e in v["entries"] if e["source_column"]},
            )
        )


def _nn(v):
    """A DB-safe optional number: NaN / None -> None."""
    return None if v is None or v != v else float(v)


def _populate(session: Session, ds: Dataset, tables: dict, info: dict, cfg: dict) -> Dataset:
    ds.mapping = {
        k: {"entries": v["entries"], "unmapped": v["unmapped"], "complete": v["complete"]}
        for k, v in info.items()
    }
    if not all(v["complete"] for v in info.values()):
        ds.status, ds.row_accounting = "uploaded", {}
        ds.summary = {
            "n_skus": 0,
            "n_retailers": 0,
            "n_events": 0,
            "n_weeks": 0,
            "issue_counts": {},
            "needs_mapping": True,
        }
        session.commit()
        return ds
    return _persist(session, ds, eng.validate_and_normalize(tables, cfg), info, cfg)


def _persist(
    session: Session, ds: Dataset, result, info: dict, cfg: dict, extra: dict | None = None
) -> Dataset:
    """Write validated products / sales / promotions / issues. `extra` goes into the dataset summary
    (input_format, week_ending_day, ...)."""
    tid = ds.tenant_id
    codes = Counter(i["code"] for i in result.issues)
    sales = result.sales
    ds.row_accounting = result.accounting
    ds.summary = {
        "n_skus": int(result.products["sku"].nunique()),
        "n_retailers": int(sales["retailer"].nunique()) if len(sales) else 0,
        "n_events": int(len(result.promotions)),
        "week_min": sales["we"].min().isoformat() if len(sales) else None,
        "week_max": sales["we"].max().isoformat() if len(sales) else None,
        "n_weeks": int(sales["we"].nunique()) if len(sales) else 0,
        "issue_counts": dict(sorted(codes.items(), key=lambda kv: (kv[0][0], int(kv[0][1:])))),
        "needs_mapping": False,
        **(extra or {}),
    }
    ds.status = "validated" if len(sales) and len(result.promotions) and len(result.products) else "rejected"
    has = lambda df, c: c in df.columns  # noqa: E731
    session.add_all(
        [
            T.new_row(
                Product,
                tid,
                dataset_id=ds.id,
                sku=r.sku,
                product_name=r.product_name,
                subcategory=r.subcategory,
                pack_size=r.pack_size,
                list_price=_nn(r.list_price),
                unit_cogs=_nn(r.unit_cogs),
                unit_margin=_nn(r.unit_margin),
                flags=r.flags,
            )
            for r in result.products.itertuples()
        ]
    )
    session.add_all(
        [
            T.new_row(
                SalesWeek,
                tid,
                dataset_id=ds.id,
                sku=r.sku,
                retailer=r.retailer,
                week_ending=r.we,
                units=float(r.units),
                avg_price=_nn(r.avg_price),
                acv=_nn(r.acv),
                stores=_nn(r.stores) if has(sales, "stores") else None,
                benchmark_baseline=_nn(r.benchmark_baseline) if has(sales, "benchmark_baseline") else None,
                flags=r.flags,
                source_row=int(r.source_row),
            )
            for r in sales.itertuples()
        ]
    )
    promos = result.promotions
    session.add_all(
        [
            T.new_row(
                PromoEvent,
                tid,
                dataset_id=ds.id,
                event_code=r.event_code,
                sku=r.sku,
                retailer=r.retailer,
                tactic_raw=getattr(r, "tactic_raw", r.tactic),
                tactic=r.tactic,
                start_date=r.start,
                end_date=r.end,
                discount_per_unit=0.0
                if r.discount_per_unit != r.discount_per_unit
                else float(r.discount_per_unit),
                fixed_fee=float(r.fixed_fee),
                depth=_nn(r.depth) if has(promos, "depth") else None,
                trade_spend=_nn(r.trade_spend) if has(promos, "trade_spend") else None,
                flags=r.flags,
                source_row=int(r.source_row),
            )
            for r in promos.itertuples()
        ]
    )
    session.add_all(
        [
            T.new_row(
                ValidationIssue,
                tid,
                dataset_id=ds.id,
                code=i["code"],
                severity=i["severity"],
                fix=i["fix"],
                file=i["file"],
                locator=i["locator"],
                message=i["message"],
                handling=i["handling"],
                rows_affected=i["rows_affected"],
            )
            for i in result.issues
        ]
    )
    if ds.status == "validated" and not extra:
        _save_mapping(session, tid, info)
    session.commit()
    return ds


def _norm_name(v) -> str:
    return " ".join(str(v).strip().lower().split())


def _client_account(cfg: dict, tpm_raw: pd.DataFrame, cons_raw: pd.DataFrame) -> tuple[str, str]:
    """(TPM account, how it was found). One client only, so the account is worked out in this order:
    tenant config client.tpm.account, TPO_CLIENT_ACCOUNT (.env), the only account in the TPM sheet, the TPM
    account that matches the consumption file's single retailer (exactly, or the one account whose name
    contains it). Never stored in the repo."""
    names = client.tpm_accounts(tpm_raw, cfg)
    set_by = (
        cfg["client"]["tpm"].get("account")
        or settings.tpo_client_account
        or os.environ.get("TPO_CLIENT_ACCOUNT")
    )
    if set_by:
        return set_by, "setting"
    if len(names) == 1:
        return names[0], "the only account in the TPM sheet"
    got = client.map_columns(cons_raw, cfg["client"]["consumption"]["column_aliases"])
    retailers = {_norm_name(v) for v in got["retailer"].dropna()} if "retailer" in got else set()
    if len(retailers) == 1:
        (r,) = retailers
        exact = [n for n in names if _norm_name(n) == r]
        near = exact or [n for n in names if r and (r in _norm_name(n) or _norm_name(n) in r)]
        if len(near) == 1:
            return near[0], "matched to the consumption file's account"
    raise IngestError(
        f"the TPM sheet lists {len(names)} accounts and none matches the consumption file's account. "
        "Set TPO_CLIENT_ACCOUNT in .env to the account name to analyse."
    )


def _from_client_layout(session, ds, cons_raw, tpm_raw, margins, cfg) -> Dataset:
    account, how = _client_account(cfg, tpm_raw, cons_raw)
    data, ccfg = client.build_client_data(cons_raw, tpm_raw, cfg, account, margins)
    sales = data.sales.rename(columns={"week_ending": "we"}) if "we" not in data.sales else data.sales
    c = data.accounting["consumption"]
    acc = {
        "products": {
            "input": c["skus_loaded"] + c["skus_excluded"],
            "loaded": c["skus_loaded"],
            "excluded": c["skus_excluded"],
        },
        "sales": {"input": c["input"], "loaded": c["loaded"], "excluded": c["input"] - c["loaded"]},
        "promotions": {
            "input": len(data.promotions),
            "loaded": len(data.promotions),
            "excluded": 0,
        },
    }
    if how != "setting":  # say which account was used when nobody named it
        eng._issue(
            data.issues,
            "T7",
            "tpm",
            f"account={account}",
            f"TPM account chosen automatically ({how}): {account}. Set TPO_CLIENT_ACCOUNT to override.",
            "flag_only",
            rows=0,
        )
    result = eng.IngestResult(data.products, sales, data.promotions, _with_fix(data.issues), acc)
    extra = {
        "input_format": "client",
        "tpm_account_source": how,
        "week_ending_day": ccfg["ingestion"]["week_ending_day"],
        "client_accounting": data.accounting,
        "client_counts": data.counts,
    }
    info = {
        k: {"entries": [], "unmapped": [], "complete": True, "source": "client layout"}
        for k in ("sales", "promotions", "products")
    }
    ds.mapping = {k: {"entries": [], "unmapped": [], "complete": True} for k in info}
    return _persist(session, ds, result, info, cfg, extra)


def _with_fix(issues: list[dict]) -> list[dict]:
    """ValidationIssue rows need severity and fix text; the client importers set them on the issue already,
    this fills any that are missing from the shared tables."""
    out = []
    for i in issues:
        i = dict(i)
        i.setdefault("severity", eng.SEVERITY_BY_HANDLING.get(i["handling"], "warning"))
        i.setdefault("fix", eng.FIX_TEXT.get(i["handling"], ""))
        i.setdefault("rows_affected", 1)
        out.append(i)
    return out


def _detect(named_files, cfg):
    """('client', consumption_df, tpm_df) | ('plan', PlanInput) | None. Scorecard mode only."""
    if cfg.get("mode") != "scorecard":
        return None
    cands = eng._read_candidates(named_files, cfg)
    pair = client.find_client_tables(cands, cfg)
    if pair is not None:
        return ("client", *pair)
    if plan.find_plan_table(cands, cfg) is not None:
        return ("plan", plan.read_plan(cands, cfg))
    return None


def ingest_dataset(
    session: Session,
    named_files: list[tuple[str, bytes]],
    name: str | None = None,
    tenant_id: str | None = None,
    storage: Storage | None = None,
) -> Dataset:
    tid = tenant_id or T.current_tenant_id()
    cfg = load_config(session, tid)
    storage = storage or get_storage(cfg)
    detected = _detect(named_files, cfg)  # IngestError on a plan file with a missing column / bad dates
    if detected is None:
        tables, info = eng.read_tables_with_mapping(
            named_files, cfg, saved_mapping(session, tid)
        )  # IngestError on unreadable/missing
    ds_id = str(uuid.uuid4())
    stored = []
    for fname, data in named_files:
        key = f"{tid}/{ds_id}/{fname}"
        storage.save(key, data)
        stored.append({"name": fname, "storage_key": key, "bytes": len(data)})
    ds = T.new_row(
        Dataset,
        tid,
        id=ds_id,
        name=name or (named_files[0][0] if len(named_files) == 1 else "upload"),
        status="uploaded",
        source_files=stored,
        row_accounting={},
        summary={},
        mapping={},
    )
    session.add(ds)
    session.flush()
    if detected is None:
        return _populate(session, ds, tables, info, cfg)
    if detected[0] == "client":
        try:
            return _from_client_layout(session, ds, detected[1], detected[2], detected[3], cfg)
        except IngestError:
            session.rollback()
            raise
    p = detected[1]
    pcfg = copy.deepcopy(cfg)
    pcfg["ingestion"]["week_ending_day"] = p.week_ending_day
    ds.mapping = {
        k: {"entries": v["entries"], "unmapped": v["unmapped"], "complete": v["complete"]}
        for k, v in p.info.items()
    }
    result = eng.validate_and_normalize(p.tables, pcfg)
    for w in p.warnings:
        eng._issue(result.issues, w["code"], "plan", "file", w["message"], "flag_only", rows=0)
    extra = {"input_format": "plan", "week_ending_day": p.week_ending_day, "notes": p.notes}
    return _persist(session, ds, result, p.info, pcfg, extra)


def remap_dataset(
    session: Session,
    dataset_id: str,
    overrides: dict,
    tenant_id: str | None = None,
    storage: Storage | None = None,
) -> Dataset:
    """Re-validate a dataset from its stored files with a manual column mapping.

    The mapping is canonical -> source column.
    """
    tid = tenant_id or T.current_tenant_id()
    cfg = load_config(session, tid)
    storage = storage or get_storage(cfg)
    ds = T.get_by_id(session, Dataset, dataset_id, tid)
    if ds is None:
        raise LookupError("dataset not found")
    if (ds.summary or {}).get("input_format"):
        raise IngestError("the columns of this layout are fixed; fix the file and upload it again")
    if T.fetch_all(session, AnalysisRun, tid, AnalysisRun.dataset_id == dataset_id):
        raise IngestError("dataset has already been analysed; upload it again to change the mapping")
    named = [(f["name"], storage.read(f["storage_key"])) for f in ds.source_files]
    tables, info = eng.read_tables_with_mapping(named, cfg, None, overrides)
    for model in (Product, SalesWeek, PromoEvent, ValidationIssue):
        T.scoped_delete(session, model, tid, model.dataset_id == dataset_id)
    return _populate(session, ds, tables, info, cfg)
