"""Write poc/promo_template.xlsx: the input template in the client's own column layout.

Sheets: Instructions, Consumption (weekly sales, one row per SKU per week), Allowances (the trade-promotion
export, one row per promotion), Margins (optional, one unit margin per SKU). The headers come from the
`client:` block of config/default.yaml, so the template always matches what the importer reads. The example
rows are FICTIONAL (a made-up retailer and snacks) so the template also works as a sample: upload it as is.

    python scripts/make_template.py
"""

# ruff: noqa: E501  (instruction text and the sample table are data, kept on single lines)
from __future__ import annotations

import sys
from datetime import date, timedelta
from pathlib import Path

import pandas as pd
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "scripts"))

from make_plan_sample import RETAILER, SKUS, make_plan_sample  # noqa: E402

from app.config import default_config  # noqa: E402

PERFORMANCE_TYPE = {"TPR": "TPR", "BOGO": "TPR", "Display": "Display", "Feature": "Feature & Display",
                    "Feature+Display": "Feature & Display"}  # fmt: skip
HEAD = PatternFill("solid", fgColor="1F3A5F")
REQ = PatternFill("solid", fgColor="2E7D32")
WHITE = Font(bold=True, color="FFFFFF")

INSTRUCTIONS = [
    ("Promotion scorecard: input template", True),
    ("Fill the Consumption and Allowances sheets (and, if you have it, the Margins sheet), then upload this one file.", False),
    ("", False),
    ("Consumption (one row per SKU per week)", True),
    ("Green headers are required. Weeks end on the date in 'Date' (all rows of a SKU use the same weekday, no gaps).", False),
    ("Promo_1 = 1 on a promotion week, 0 otherwise. Units must not be negative. Average price is the price paid per unit.", False),
    ("'Ofarm BPT' is the product family; it must match the 'Product Name' of the promotion on the Allowances sheet.", False),
    ("Ofarm_Baselines is optional: the source's own baseline. It is only used to compare against our baseline, never as an input.", False),
    ("", False),
    ("Allowances (one row per promotion allowance)", True),
    ("Account columns pick the retailer account; Performance Type is TPR, Display or Feature & Display; cancelled rows are ignored.", False),
    ("Spend: Actual if present, else LE (latest estimate), else Forecast. Retail Event dates are the promotion window.", False),
    ("The promoted price below the everyday price gives the discount depth. A promotion with no spend shows 'needs spend data'.", False),
    ("If the file lists several accounts, set TPO_CLIENT_ACCOUNT on the server to the one to analyse.", False),
    ("", False),
    ("Margins (optional)", True),
    ("One unit margin (profit per unit, in dollars) per SKU. Without it every ROI reads 'needs margin data' and the", False),
    ("scorecard ranks events by extra units and lift instead.", False),
    ("", False),
    ("The example rows are fictional. Replace them with your data and keep the headers.", False),
]


def consumption_and_allowances(cfg: dict):
    C, T = cfg["client"]["consumption"]["column_aliases"], cfg["client"]["tpm"]
    first = {k: v[0] for k, v in C.items()}
    df, truth = make_plan_sample(skus=SKUS[:2], noise=0.03)
    cons = pd.DataFrame(
        {
            first["retailer"]: RETAILER,
            first["sku"]: df["sku_id"],
            first["week_ending"]: [(date.fromisoformat(w) + timedelta(days=6)) for w in df["week_start"]],
            first["units"]: df["units"],
            first["avg_price"]: df["avg_price_usd"],
            first["dollars"]: df["revenue_usd"],
            first["subcategory"]: "Snacks",
            first["product_family"]: df["sku_name"],
            first["stores"]: 120,
            first["promo_flag"]: df["promo_flag"],
            first["benchmark_baseline"]: None,
        }
    )
    cols = T["columns"]
    rows = []
    for n, t in enumerate(truth, start=1):
        g = df[df["promo_id"] == t["promo_id"]]
        sku = g.iloc[0]
        start = date.fromisoformat(g["week_start"].min())
        end = date.fromisoformat(g["week_start"].max()) + timedelta(days=6)
        rows.append(
            {
                T["account_columns"][0]: RETAILER,
                T["account_columns"][1]: RETAILER,
                T["account_columns"][2]: RETAILER,
                cols["promotion_code"]: f"PRM-{n:03d}",
                cols["allowance_code"]: f"ALW-{n:03d}",
                cols["product_family"]: sku["sku_name"],
                cols["rate_type"]: "Lump Sum",
                cols["retail_start"]: start,
                cols["retail_end"]: end,
                cols["allowance_start"]: start,
                cols["allowance_end"]: end,
                cols["everyday_price"]: sku["base_price_usd"],
                cols["promoted_price"]: round(sku["base_price_usd"] * (1 - sku["discount_pct"] / 100), 2),
                cols["spend_actual"]: g["trade_spend_usd"].dropna().sum(),
                cols["spend_le"]: None,
                cols["spend_forecast"]: None,
                T["status_column"]: "Approved",
                T["performance_type_column"]: PERFORMANCE_TYPE[sku["promo_type"]],
            }
        )
    margins = pd.DataFrame({"SKU": [s[0] for s in SKUS[:2]], "Unit Margin": [s[3] for s in SKUS[:2]]})
    return cons, pd.DataFrame(rows), margins


def style(ws, df: pd.DataFrame, required: set[str]):
    for j, c in enumerate(df.columns, start=1):
        cell = ws.cell(row=1, column=j, value=c)
        cell.font, cell.fill = WHITE, (REQ if c in required else HEAD)
        cell.alignment = Alignment(wrap_text=True, vertical="center")
        ws.column_dimensions[get_column_letter(j)].width = max(14, min(32, len(str(c)) + 4))
    for i, row in enumerate(df.itertuples(index=False), start=2):
        for j, v in enumerate(row, start=1):
            if v is not None and v == v:
                ws.cell(row=i, column=j, value=v.to_pydatetime().date() if hasattr(v, "to_pydatetime") else v)
    ws.freeze_panes = "A2"
    ws.row_dimensions[1].height = 32


PLAN_INSTRUCTIONS = [
    ("Promotion scorecard: input template in the Developer Plan layout (one file)", True),
    ("One row per SKU per week on the Weekly sheet. Green headers are required; the example rows are fictional.", False),
    ("week_start: the Monday of the week (YYYY-MM-DD), no gaps. retailer: one value. sku_id: 3-5 SKUs.", False),
    ("units, revenue_usd: that week's sales. avg_price_usd is optional (revenue / units when blank). base_price_usd: shelf price.", False),
    ("promo_flag: 1 on a promotion week, otherwise 0. On promo weeks also fill promo_id (groups the weeks of one event),", False),
    ("promo_type (TPR, Feature, Display, BOGO, Feature+Display), discount_pct (20 means 20% off) and put the event's total", False),
    ("trade_spend_usd on the event's first week. unit_margin_usd: profit per unit at base price, or give one per SKU on the", False),
    ("optional Margins sheet (sku_id, unit_margin_usd). With no margin, ROI reads 'needs margin data'.", False),
]


def plan_layout_template(out: Path):
    """The same input in the plan's one-file layout (the fictional sample rows)."""
    df, _ = make_plan_sample()
    wb = Workbook()
    ws = wb.active
    ws.title = "Instructions"
    ws.column_dimensions["A"].width = 120
    for i, (text, bold) in enumerate(PLAN_INSTRUCTIONS, start=1):
        ws.cell(row=i, column=1, value=text).font = Font(bold=bold, size=13 if i == 1 else 11)
    req = {"week_start", "retailer", "sku_id", "units", "revenue_usd", "base_price_usd", "promo_flag"}
    style(wb.create_sheet("Weekly"), df.drop(columns="unit_margin_usd").assign(unit_margin_usd=df["unit_margin_usd"]), req | {"unit_margin_usd"})
    margins = pd.DataFrame({"sku_id": [s[0] for s in SKUS], "unit_margin_usd": [s[3] for s in SKUS]})
    style(wb.create_sheet("Margins"), margins, {"sku_id", "unit_margin_usd"})
    wb.save(out)
    print(f"wrote {out}: {len(df)} rows")


def main() -> int:
    plan_layout_template(ROOT / "poc" / "promo_template_plan_layout.xlsx")
    cfg = default_config()
    cons, allow, margins = consumption_and_allowances(cfg)
    C = cfg["client"]["consumption"]["column_aliases"]
    T = cfg["client"]["tpm"]
    wb = Workbook()
    ws = wb.active
    ws.title = "Instructions"
    ws.column_dimensions["A"].width = 120
    for i, (text, bold) in enumerate(INSTRUCTIONS, start=1):
        ws.cell(row=i, column=1, value=text).font = Font(bold=bold, size=13 if i == 1 else 11)
    style(wb.create_sheet("Consumption"), cons, {C[k][0] for k in ("retailer", "sku", "week_ending", "units", "avg_price")})
    style(wb.create_sheet(T["sheet"]), allow, {T["columns"][k] for k in ("product_family", "everyday_price", "promoted_price", "retail_start", "retail_end")} | {T["performance_type_column"], *T["account_columns"][:1]})  # fmt: skip
    style(wb.create_sheet("Margins"), margins, {"SKU", "Unit Margin"})
    out = ROOT / "poc" / "promo_template.xlsx"
    wb.save(out)
    print(f"wrote {out}: {len(cons)} consumption rows, {len(allow)} promotions, {len(margins)} margins")
    return 0


if __name__ == "__main__":
    sys.exit(main())
