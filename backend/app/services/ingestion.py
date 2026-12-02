"""M1 ingestion service: store the files, suggest/apply the column mapping, run the pure engine rules,
persist rows, issues and row accounting. Nothing is computed here; analysis only starts at POST /runs on a
validated dataset."""

from __future__ import annotations

import uuid
from collections import Counter

from sqlalchemy.orm import Session

from app.config import load_config
from app.db import tenant as T
from app.db.models import AnalysisRun, ColumnMapping, Dataset, Product, PromoEvent, SalesWeek, ValidationIssue
from app.engine import ingest as eng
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


def _populate(session: Session, ds: Dataset, tables: dict, info: dict, cfg: dict) -> Dataset:
    tid = ds.tenant_id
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
    result = eng.validate_and_normalize(tables, cfg)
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
        "issue_counts": dict(sorted(codes.items(), key=lambda kv: int(kv[0][1:]))),
        "needs_mapping": False,
    }
    ds.status = "validated" if len(sales) and len(result.promotions) and len(result.products) else "rejected"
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
                list_price=float(r.list_price),
                unit_cogs=float(r.unit_cogs),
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
                avg_price=None if r.avg_price != r.avg_price else float(r.avg_price),
                acv=None if r.acv != r.acv else float(r.acv),
                flags=r.flags,
                source_row=int(r.source_row),
            )
            for r in sales.itertuples()
        ]
    )
    session.add_all(
        [
            T.new_row(
                PromoEvent,
                tid,
                dataset_id=ds.id,
                event_code=r.event_code,
                sku=r.sku,
                retailer=r.retailer,
                tactic_raw=r.tactic_raw,
                tactic=r.tactic,
                start_date=r.start,
                end_date=r.end,
                discount_per_unit=float(r.discount_per_unit),
                fixed_fee=float(r.fixed_fee),
                flags=r.flags,
                source_row=int(r.source_row),
            )
            for r in result.promotions.itertuples()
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
    if ds.status == "validated":
        _save_mapping(session, tid, info)
    session.commit()
    return ds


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
    return _populate(session, ds, tables, info, cfg)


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
    if T.fetch_all(session, AnalysisRun, tid, AnalysisRun.dataset_id == dataset_id):
        raise IngestError("dataset has already been analysed; upload it again to change the mapping")
    named = [(f["name"], storage.read(f["storage_key"])) for f in ds.source_files]
    tables, info = eng.read_tables_with_mapping(named, cfg, None, overrides)
    for model in (Product, SalesWeek, PromoEvent, ValidationIssue):
        T.scoped_delete(session, model, tid, model.dataset_id == dataset_id)
    return _populate(session, ds, tables, info, cfg)
