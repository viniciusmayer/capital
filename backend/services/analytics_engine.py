"""
Event-driven Post-Write Analytics & Statistical Engine.

Monthly snapshots (`monthly_snapshots`) and Annual entries (`yearly_history`)
are treated as two distinct, independent concepts:
  - Monthly analytics compute from `monthly_snapshots` + `accounts`.
  - Annual analytics compute independently from `yearly_history`.
  - The Home overview surfaces highlights from BOTH concepts side by side.

Every mutation automatically triggers `AnalyticsEngine.recompute(...)`.
"""

from __future__ import annotations

import logging
import math
import statistics
import time
import uuid
from datetime import datetime, timezone
from typing import Any

from backend.config import settings
from backend.db.base import DocumentStore
from backend.logging_config import log_event


logger = logging.getLogger(__name__)


COL_ACCOUNTS = "accounts"
COL_SNAPSHOTS = "monthly_snapshots"
COL_YEARLY = "yearly_history"
COL_ANALYTICS = "analytics"


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _round2(value: float | None) -> float | None:
    if value is None or math.isnan(value) or math.isinf(value):
        return None
    return round(float(value), 2)


def _round4(value: float | None) -> float | None:
    if value is None or math.isnan(value) or math.isinf(value):
        return None
    return round(float(value), 4)


def _safe_pct(new_val: float, old_val: float) -> float | None:
    if abs(old_val) < 1e-9:
        return None
    return (new_val - old_val) / abs(old_val)


def _month_index(ym: str) -> int:
    year, month = ym.split("-")
    return int(year) * 12 + int(month)


def _linear_regression(xs: list[float], ys: list[float]) -> tuple[float, float]:
    n = len(xs)
    if n < 2:
        return (0.0, ys[-1] if ys else 0.0)
    mean_x = sum(xs) / n
    mean_y = sum(ys) / n
    denom = sum((x - mean_x) ** 2 for x in xs)
    if abs(denom) < 1e-12:
        return (0.0, mean_y)
    slope = sum((x - mean_x) * (y - mean_y) for x, y in zip(xs, ys)) / denom
    intercept = mean_y - slope * mean_x
    return (slope, intercept)


class AnalyticsEngine:
    """Materializes analytical and statistical views into NoSQL after every write."""

    def __init__(self, store: DocumentStore, birth_year: int | None = None) -> None:
        self.store = store
        self.birth_year = birth_year

    def ensure_materialized(self) -> None:
        doc = self.store.get_doc(COL_ANALYTICS, "overview")
        if doc is None or "yearly_summary" not in doc:
            self.recompute(
                trigger_event="startup_bootstrap",
                triggered_by="system",
                target_ref="all",
            )

    def recompute(
        self,
        trigger_event: str,
        triggered_by: str = "system",
        target_ref: str = "",
    ) -> dict[str, Any]:
        t0 = time.perf_counter()
        executed_at = _utc_now_iso()
        run_id = uuid.uuid4().hex[:12]

        accounts_list = self.store.list_docs(COL_ACCOUNTS)
        snapshots_list = self.store.list_docs(COL_SNAPSHOTS)
        yearly_list = self.store.list_docs(COL_YEARLY)

        accounts_by_id: dict[str, dict[str, Any]] = {
            a["id"]: a for a in accounts_list if "id" in a
        }
        snapshots = sorted(
            [s for s in snapshots_list if "month" in s],
            key=lambda s: s["month"],
        )

        # 1. Monthly domain analytics
        monthly_series = self._compute_monthly_series(snapshots, accounts_by_id)
        allocation = self._compute_allocation(snapshots, accounts_by_id)
        account_stats = self._compute_account_stats(snapshots, accounts_by_id)

        # 2. Annual domain analytics (strictly from yearly_history!)
        yearly_series, yearly_summary = self._compute_yearly_analytics(yearly_list)

        # 3. Unified overview combining Monthly + Annual summaries for Home & Monthly Analytic
        overview = self._compute_overview(
            monthly_series=monthly_series,
            yearly_series=yearly_series,
            yearly_summary=yearly_summary,
            allocation=allocation,
            accounts_by_id=accounts_by_id,
            executed_at=executed_at,
            run_id=run_id,
            trigger_event=trigger_event,
        )

        duration_ms = round((time.perf_counter() - t0) * 1000.0, 2)

        run_record = {
            "run_id": run_id,
            "trigger_event": trigger_event,
            "triggered_by": triggered_by,
            "target_ref": target_ref,
            "executed_at": executed_at,
            "duration_ms": duration_ms,
            "months_processed": len(monthly_series),
            "accounts_processed": len(accounts_by_id),
            "yearly_records_processed": len([y for y in yearly_series if not y.get("is_projection")]),
            "status": "success",
        }
        overview["last_analytics_run"] = run_record

        prev_meta = self.store.get_doc(COL_ANALYTICS, "pipeline_meta") or {}
        recent_runs: list[dict[str, Any]] = list(prev_meta.get("recent_runs", []))
        recent_runs.insert(0, run_record)
        recent_runs = recent_runs[:50]

        pipeline_meta = {
            "id": "pipeline_meta",
            "last_run": run_record,
            "total_runs": int(prev_meta.get("total_runs", 0)) + 1,
            "recent_runs": recent_runs,
            "materialized_docs": [
                "overview",
                "monthly_series",
                "yearly_series",
                "allocation",
                "account_stats",
                "pipeline_meta",
            ],
        }

        self.store.batch_set(
            COL_ANALYTICS,
            {
                "overview": {"id": "overview", **overview},
                "monthly_series": {
                    "id": "monthly_series",
                    "updated_at": executed_at,
                    "count": len(monthly_series),
                    "items": monthly_series,
                },
                "yearly_series": {
                    "id": "yearly_series",
                    "updated_at": executed_at,
                    "count": len(yearly_series),
                    "summary": yearly_summary,
                    "items": yearly_series,
                },
                "allocation": {
                    "id": "allocation",
                    "updated_at": executed_at,
                    **allocation,
                },
                "account_stats": {
                    "id": "account_stats",
                    "updated_at": executed_at,
                    "count": len(account_stats),
                    "items": account_stats,
                },
                "pipeline_meta": pipeline_meta,
            },
        )
        total_duration_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        log_event(
            logger,
            logging.INFO,
            "analytics.recomputed",
            f"Analytics recomputed ({trigger_event}) in {total_duration_ms}ms",
            run_id=run_id,
            trigger_event=trigger_event,
            compute_ms=duration_ms,
            duration_ms=total_duration_ms,
            months_processed=len(monthly_series),
            accounts_processed=len(accounts_by_id),
            yearly_records_processed=run_record["yearly_records_processed"],
        )
        return run_record

    def _compute_monthly_series(
        self,
        snapshots: list[dict[str, Any]],
        accounts_by_id: dict[str, dict[str, Any]],
    ) -> list[dict[str, Any]]:
        series: list[dict[str, Any]] = []
        first_total: float | None = None
        year_end_totals: dict[int, float] = {}
        year_first_totals: dict[int, float] = {}

        for idx, snap in enumerate(snapshots):
            month = snap["month"]
            year = int(month[:4])
            entries: dict[str, float] = snap.get("entries") or {}

            total = 0.0
            assets = 0.0
            liabilities = 0.0
            real_estate = 0.0
            cash_liquidity = 0.0
            category_totals: dict[str, float] = {}
            institution_totals: dict[str, float] = {}
            non_zero_count = 0

            for acct_id, raw_val in entries.items():
                if raw_val is None:
                    continue
                val = float(raw_val)
                total += val
                if abs(val) > 1e-6:
                    non_zero_count += 1
                if val >= 0:
                    assets += val
                else:
                    liabilities += val

                acct = accounts_by_id.get(acct_id, {})
                cat = acct.get("category", "Outros")
                inst = acct.get("institution", acct_id)
                category_totals[cat] = category_totals.get(cat, 0.0) + val
                institution_totals[inst] = institution_totals.get(inst, 0.0) + val

                if acct.get("is_real_estate"):
                    real_estate += val
                if acct.get("is_liquid") and val > 0:
                    cash_liquidity += val

            financial_net_worth = total - real_estate
            if first_total is None:
                first_total = total
            if year not in year_first_totals:
                year_first_totals[year] = total

            mom_diff = None
            mom_pct = None
            if idx > 0:
                prev_total = series[idx - 1]["total"]
                mom_diff = total - prev_total
                mom_pct = _safe_pct(total, prev_total)

            ytd_base = year_end_totals.get(year - 1, year_first_totals[year])
            ytd_diff = total - ytd_base
            ytd_pct = _safe_pct(total, ytd_base)

            cum_diff = total - first_total
            cum_pct = _safe_pct(total, first_total)

            recent_totals = [item["total"] for item in series] + [total]
            rolling_3m = sum(recent_totals[-3:]) / min(len(recent_totals), 3)
            rolling_6m = sum(recent_totals[-6:]) / min(len(recent_totals), 6)
            rolling_12m = sum(recent_totals[-12:]) / min(len(recent_totals), 12)

            point = {
                "month": month,
                "reference_date": snap.get("reference_date") or f"{month}-01",
                "total": _round2(total),
                "assets": _round2(assets),
                "liabilities": _round2(liabilities),
                "real_estate": _round2(real_estate),
                "financial_net_worth": _round2(financial_net_worth),
                "cash_liquidity": _round2(cash_liquidity),
                "mom_diff": _round2(mom_diff),
                "mom_pct": _round4(mom_pct),
                "ytd_diff": _round2(ytd_diff),
                "ytd_pct": _round4(ytd_pct),
                "cumulative_diff": _round2(cum_diff),
                "cumulative_pct": _round4(cum_pct),
                "rolling_3m_avg": _round2(rolling_3m),
                "rolling_6m_avg": _round2(rolling_6m),
                "rolling_12m_avg": _round2(rolling_12m),
                "account_count": non_zero_count,
                "notes": snap.get("notes", ""),
                "source": snap.get("source", "manual"),
                "category_totals": {
                    k: _round2(v) for k, v in sorted(category_totals.items())
                },
                "institution_totals": {
                    k: _round2(v) for k, v in sorted(institution_totals.items())
                },
            }
            series.append(point)
            year_end_totals[year] = total

        return series

    def _compute_yearly_analytics(
        self,
        yearly_list: list[dict[str, Any]],
    ) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        """
        Compute annual analytics strictly from `yearly_history` documents
        (independent of monthly snapshots).
        """
        ordered = sorted(
            [r for r in yearly_list if "year" in r and r.get("capital") is not None],
            key=lambda r: int(r["year"]),
        )
        rows: list[dict[str, Any]] = []
        diffs_so_far: list[float] = []
        pcts_so_far: list[float] = []

        for idx, rec in enumerate(ordered):
            yr = int(rec["year"])
            cap = float(rec["capital"])
            adj = float(rec.get("adjustment", 0.0) or 0.0)
            age = (yr - self.birth_year) if self.birth_year is not None else None

            diff = None
            pct = None
            avg_acc = None
            pct_acc = None
            forecast = None
            pct_forecast = None

            if idx > 0:
                prev_row = rows[idx - 1]
                prev_cap = float(prev_row["capital"])
                diff = cap - prev_cap - adj
                pct = _safe_pct(prev_cap + diff, prev_cap)

                diffs_so_far.append(diff)
                if pct is not None:
                    pcts_so_far.append(pct)

                avg_acc = sum(diffs_so_far) / len(diffs_so_far)
                if pcts_so_far:
                    pct_acc = sum(pcts_so_far) / len(pcts_so_far)

                if prev_row.get("pct_acc") is not None:
                    forecast = prev_cap * (1.0 + prev_row["pct_acc"])
                    if abs(forecast) > 1e-6:
                        pct_forecast = cap / forecast

            rows.append(
                {
                    "year": yr,
                    "age": age,
                    "capital": _round2(cap),
                    "assets": _round2(rec.get("assets")),
                    "liabilities": _round2(rec.get("liabilities")),
                    "adjustment": _round2(adj),
                    "diff": _round2(diff),
                    "avg_acc": _round2(avg_acc),
                    "pct": _round4(pct),
                    "pct_acc": _round4(pct_acc),
                    "forecast": _round2(forecast),
                    "pct_forecast": _round4(pct_forecast),
                    "source": rec.get("source", "manual"),
                    "notes": rec.get("notes", ""),
                    "updated_at": rec.get("updated_at"),
                    "is_projection": False,
                }
            )

        next_proj_row = None
        if rows:
            last = rows[-1]
            next_year = last["year"] + 1
            growth_rate = last.get("pct_acc") if last.get("pct_acc") is not None else 0.12
            proj_cap = float(last["capital"]) * (1.0 + growth_rate)
            next_proj_row = {
                "year": next_year,
                "age": (next_year - self.birth_year) if self.birth_year is not None else None,
                "capital": None,
                "assets": None,
                "liabilities": None,
                "adjustment": 0.0,
                "diff": None,
                "avg_acc": last.get("avg_acc"),
                "pct": None,
                "pct_acc": last.get("pct_acc"),
                "forecast": _round2(proj_cap),
                "pct_forecast": None,
                "source": "projection",
                "notes": "Projeção baseada na taxa média anual acumulada",
                "updated_at": None,
                "is_projection": True,
            }
            rows.append(next_proj_row)

        real_rows = [r for r in rows if not r["is_projection"]]
        if not real_rows:
            return rows, {
                "total_years": 0,
                "first_year": None,
                "latest_year": None,
                "latest_capital": 0.0,
                "recent_years": [],
            }

        first_r = real_rows[0]
        latest_r = real_rows[-1]
        prev_r = real_rows[-2] if len(real_rows) >= 2 else None
        span_years = max(1, latest_r["year"] - first_r["year"])

        cagr = None
        multiplier = None
        if first_r["capital"] and first_r["capital"] > 0 and latest_r["capital"] > 0:
            multiplier = latest_r["capital"] / first_r["capital"]
            if len(real_rows) >= 2:
                cagr = (latest_r["capital"] / first_r["capital"]) ** (1.0 / span_years) - 1.0

        rows_with_diff = [r for r in real_rows if r["diff"] is not None]
        best_year = max(rows_with_diff, key=lambda r: r["diff"], default=None)
        worst_year = min(rows_with_diff, key=lambda r: r["diff"], default=None)
        pos_years = sum(1 for r in rows_with_diff if r["diff"] > 0)
        neg_years = sum(1 for r in rows_with_diff if r["diff"] < 0)
        avg_annual_diff = statistics.mean([r["diff"] for r in rows_with_diff]) if rows_with_diff else 0.0
        avg_annual_pct = statistics.mean([r["pct"] for r in rows_with_diff if r["pct"] is not None]) if rows_with_diff else 0.0
        annual_volatility = (
            statistics.stdev([r["pct"] for r in rows_with_diff if r["pct"] is not None])
            if len([r for r in rows_with_diff if r["pct"] is not None]) >= 2
            else 0.0
        )

        peak_yr = max(real_rows, key=lambda r: r["capital"])

        summary = {
            "total_years": len(real_rows),
            "first_year": first_r["year"],
            "first_age": first_r["age"],
            "first_capital": first_r["capital"],
            "latest_year": latest_r["year"],
            "latest_age": latest_r["age"],
            "latest_capital": latest_r["capital"],
            "previous_year": prev_r["year"] if prev_r else None,
            "previous_capital": prev_r["capital"] if prev_r else None,
            "yoy_diff": latest_r["diff"],
            "yoy_pct": latest_r["pct"],
            "total_growth_abs": _round2(latest_r["capital"] - first_r["capital"]),
            "total_growth_pct": _round4(_safe_pct(latest_r["capital"], first_r["capital"])),
            "multiplier": _round2(multiplier),
            "cagr_pct": _round4(cagr),
            "avg_annual_diff": _round2(avg_annual_diff),
            "avg_annual_pct": _round4(avg_annual_pct),
            "annual_volatility_pct": _round4(annual_volatility),
            "positive_years": pos_years,
            "negative_years": neg_years,
            "positive_ratio_pct": _round4(pos_years / len(rows_with_diff)) if rows_with_diff else 0.0,
            "peak_year": peak_yr["year"],
            "peak_capital": peak_yr["capital"],
            "best_year": {
                "year": best_year["year"],
                "diff": best_year["diff"],
                "pct": best_year["pct"],
            }
            if best_year
            else None,
            "worst_year": {
                "year": worst_year["year"],
                "diff": worst_year["diff"],
                "pct": worst_year["pct"],
            }
            if worst_year
            else None,
            "next_forecast_year": next_proj_row["year"] if next_proj_row else None,
            "next_forecast_capital": next_proj_row["forecast"] if next_proj_row else None,
            "next_forecast_rate_pct": next_proj_row["pct_acc"] if next_proj_row else None,
            "latest_pct_forecast": latest_r.get("pct_forecast"),
            "recent_years": list(reversed(real_rows[-5:])),
        }
        return rows, summary

    def _compute_allocation(
        self,
        snapshots: list[dict[str, Any]],
        accounts_by_id: dict[str, dict[str, Any]],
    ) -> dict[str, Any]:
        if not snapshots:
            return {
                "month": None,
                "total_net": 0.0,
                "total_assets": 0.0,
                "total_liabilities": 0.0,
                "by_category": [],
                "by_institution": [],
            }

        latest = snapshots[-1]
        prev = snapshots[-2] if len(snapshots) >= 2 else None
        latest_entries: dict[str, float] = latest.get("entries") or {}
        prev_entries: dict[str, float] = (prev.get("entries") or {}) if prev else {}

        cat_cur: dict[str, float] = {}
        cat_prev: dict[str, float] = {}
        cat_counts: dict[str, int] = {}

        inst_cur: dict[str, float] = {}
        inst_prev: dict[str, float] = {}
        inst_counts: dict[str, int] = {}

        total_assets = 0.0
        total_liabilities = 0.0

        for acct_id, raw_val in latest_entries.items():
            if raw_val is None:
                continue
            val = float(raw_val)
            acct = accounts_by_id.get(acct_id, {})
            cat = acct.get("category", "Outros")
            inst = acct.get("institution", acct_id)

            cat_cur[cat] = cat_cur.get(cat, 0.0) + val
            inst_cur[inst] = inst_cur.get(inst, 0.0) + val

            if abs(val) > 1e-6:
                cat_counts[cat] = cat_counts.get(cat, 0) + 1
                inst_counts[inst] = inst_counts.get(inst, 0) + 1

            if val >= 0:
                total_assets += val
            else:
                total_liabilities += val

        for acct_id, raw_val in prev_entries.items():
            if raw_val is None:
                continue
            val = float(raw_val)
            acct = accounts_by_id.get(acct_id, {})
            cat = acct.get("category", "Outros")
            inst = acct.get("institution", acct_id)
            cat_prev[cat] = cat_prev.get(cat, 0.0) + val
            inst_prev[inst] = inst_prev.get(inst, 0.0) + val

        def _format_groups(
            cur_map: dict[str, float],
            prev_map: dict[str, float],
            counts_map: dict[str, int],
        ) -> list[dict[str, Any]]:
            items = []
            for k in set(cur_map.keys()):
                v = cur_map.get(k, 0.0)
                if abs(v) < 1e-6:
                    continue
                pv = prev_map.get(k, 0.0)
                diff = v - pv
                share_of_assets = (v / total_assets) if (v > 0 and total_assets > 0) else 0.0
                items.append(
                    {
                        "name": k,
                        "value": _round2(v),
                        "previous_value": _round2(pv),
                        "mom_diff": _round2(diff),
                        "mom_pct": _round4(_safe_pct(v, pv)),
                        "share_pct": _round4(share_of_assets),
                        "is_liability": v < 0,
                        "account_count": counts_map.get(k, 0),
                    }
                )
            positives = sorted(
                [i for i in items if not i["is_liability"]],
                key=lambda x: x["value"],
                reverse=True,
            )
            negatives = sorted(
                [i for i in items if i["is_liability"]],
                key=lambda x: x["value"],
            )
            return positives + negatives

        return {
            "month": latest["month"],
            "previous_month": prev["month"] if prev else None,
            "total_net": _round2(total_assets + total_liabilities),
            "total_assets": _round2(total_assets),
            "total_liabilities": _round2(total_liabilities),
            "by_category": _format_groups(cat_cur, cat_prev, cat_counts),
            "by_institution": _format_groups(inst_cur, inst_prev, inst_counts),
        }

    def _compute_account_stats(
        self,
        snapshots: list[dict[str, Any]],
        accounts_by_id: dict[str, dict[str, Any]],
    ) -> list[dict[str, Any]]:
        latest = snapshots[-1] if snapshots else None
        prev = snapshots[-2] if len(snapshots) >= 2 else None
        snap_12m = None
        if latest:
            target_idx = _month_index(latest["month"]) - 12
            best_dist = 999
            for s in snapshots[:-1]:
                dist = abs(_month_index(s["month"]) - target_idx)
                if dist <= 2 and dist < best_dist:
                    best_dist = dist
                    snap_12m = s

        stats_list: list[dict[str, Any]] = []
        recent_snaps = snapshots[-18:]

        for acct_id, acct in sorted(
            accounts_by_id.items(),
            key=lambda kv: (kv[1].get("display_order", 100), kv[1].get("label", "")),
        ):
            cur_val = float((latest.get("entries") or {}).get(acct_id, 0.0)) if latest else 0.0
            prev_val = float((prev.get("entries") or {}).get(acct_id, 0.0)) if prev else 0.0
            val_12m = (
                float((snap_12m.get("entries") or {}).get(acct_id, 0.0))
                if snap_12m
                else None
            )

            peak_val = None
            peak_month = None
            first_seen = None
            last_seen = None
            for s in snapshots:
                entries = s.get("entries") or {}
                if acct_id in entries and entries[acct_id] is not None:
                    v = float(entries[acct_id])
                    if abs(v) > 1e-6:
                        if first_seen is None:
                            first_seen = s["month"]
                        last_seen = s["month"]
                    if peak_val is None or abs(v) > abs(peak_val):
                        peak_val = v
                        peak_month = s["month"]

            sparkline = [
                {
                    "month": s["month"],
                    "value": _round2(float((s.get("entries") or {}).get(acct_id, 0.0))),
                }
                for s in recent_snaps
            ]

            mom_diff = cur_val - prev_val if prev else None
            mom_pct = _safe_pct(cur_val, prev_val) if prev else None
            diff_12m = (cur_val - val_12m) if val_12m is not None else None

            stats_list.append(
                {
                    "id": acct_id,
                    "institution": acct.get("institution", ""),
                    "account_type": acct.get("account_type", ""),
                    "label": acct.get("label", acct_id),
                    "category": acct.get("category", "Outros"),
                    "is_active": bool(acct.get("is_active", True)),
                    "is_liability": bool(acct.get("is_liability", False)),
                    "is_real_estate": bool(acct.get("is_real_estate", False)),
                    "is_liquid": bool(acct.get("is_liquid", False)),
                    "current_balance": _round2(cur_val),
                    "previous_balance": _round2(prev_val),
                    "mom_diff": _round2(mom_diff),
                    "mom_pct": _round4(mom_pct),
                    "diff_12m": _round2(diff_12m),
                    "peak_balance": _round2(peak_val),
                    "peak_month": peak_month,
                    "first_seen_month": first_seen,
                    "last_seen_month": last_seen,
                    "sparkline": sparkline,
                }
            )

        return stats_list

    def _compute_overview(
        self,
        monthly_series: list[dict[str, Any]],
        yearly_series: list[dict[str, Any]],
        yearly_summary: dict[str, Any],
        allocation: dict[str, Any],
        accounts_by_id: dict[str, dict[str, Any]],
        executed_at: str,
        run_id: str,
        trigger_event: str,
    ) -> dict[str, Any]:
        if not monthly_series:
            return {
                "updated_at": executed_at,
                "latest_month": None,
                "current_net_worth": 0.0,
                "total_assets": 0.0,
                "total_liabilities": 0.0,
                "real_estate_total": 0.0,
                "financial_net_worth": 0.0,
                "cash_liquidity": 0.0,
                "total_months": 0,
                "active_accounts": sum(1 for a in accounts_by_id.values() if a.get("is_active")),
                "total_accounts": len(accounts_by_id),
                "recent_months": [],
                "yearly_summary": yearly_summary,
                "stats": {},
                "milestones": [],
            }

        latest = monthly_series[-1]
        first = monthly_series[0]
        prev = monthly_series[-2] if len(monthly_series) >= 2 else None
        cur_total = float(latest["total"])

        target_12m_idx = _month_index(latest["month"]) - 12
        base_12m = None
        best_dist = 999
        for pt in monthly_series[:-1]:
            dist = abs(_month_index(pt["month"]) - target_12m_idx)
            if dist <= 2 and dist < best_dist:
                best_dist = dist
                base_12m = pt
        change_12m_diff = (cur_total - base_12m["total"]) if base_12m else None
        change_12m_pct = _safe_pct(cur_total, base_12m["total"]) if base_12m else None

        peak_pt = max(monthly_series, key=lambda x: x["total"])
        drawdown_abs = cur_total - peak_pt["total"]
        drawdown_pct = _safe_pct(cur_total, peak_pt["total"])

        mom_diffs = [pt["mom_diff"] for pt in monthly_series if pt["mom_diff"] is not None]
        mom_pcts = [pt["mom_pct"] for pt in monthly_series if pt["mom_pct"] is not None]

        avg_mom_diff = statistics.mean(mom_diffs) if mom_diffs else 0.0
        median_mom_diff = statistics.median(mom_diffs) if mom_diffs else 0.0
        avg_mom_pct = statistics.mean(mom_pcts) if mom_pcts else 0.0
        median_mom_pct = statistics.median(mom_pcts) if mom_pcts else 0.0
        volatility_pct = statistics.stdev(mom_pcts) if len(mom_pcts) >= 2 else 0.0

        best_month_pt = max(
            [pt for pt in monthly_series if pt["mom_diff"] is not None],
            key=lambda x: x["mom_diff"],
            default=None,
        )
        worst_month_pt = min(
            [pt for pt in monthly_series if pt["mom_diff"] is not None],
            key=lambda x: x["mom_diff"],
            default=None,
        )

        pos_months = sum(1 for d in mom_diffs if d > 0)
        neg_months = sum(1 for d in mom_diffs if d < 0)
        pos_ratio = (pos_months / len(mom_diffs)) if mom_diffs else 0.0

        span_months = max(1, _month_index(latest["month"]) - _month_index(first["month"]))
        cagr_monthly = None
        if first["total"] > 0 and cur_total > 0 and span_months >= 6:
            cagr_monthly = (cur_total / first["total"]) ** (12.0 / span_months) - 1.0

        reg_window = monthly_series[-24:]
        xs = [float(_month_index(pt["month"])) for pt in reg_window]
        ys = [float(pt["total"]) for pt in reg_window]
        slope, intercept = _linear_regression(xs, ys)
        last_x = xs[-1]
        forecast_6m = slope * (last_x + 6) + intercept
        forecast_12m = slope * (last_x + 12) + intercept

        targets = [
            10_000,
            25_000,
            50_000,
            100_000,
            250_000,
            500_000,
            750_000,
            1_000_000,
            1_250_000,
            1_500_000,
            2_000_000,
            3_000_000,
            5_000_000,
            10_000_000,
        ]
        milestones = []
        for t in targets:
            if t < cur_total * 0.85 and not (cur_total >= 500_000 and t == 1_000_000):
                continue
            progress = min(1.0, max(0.0, cur_total / t))
            est_months = None
            if cur_total < t and slope > 100:
                est_months = int(math.ceil((t - cur_total) / slope))
            milestones.append(
                {
                    "target": t,
                    "reached": cur_total >= t or peak_pt["total"] >= t,
                    "currently_above": cur_total >= t,
                    "progress_pct": _round4(progress),
                    "remaining": _round2(max(0.0, t - cur_total)),
                    "est_months": est_months,
                }
            )
            if len(milestones) >= 4:
                break

        recent_months = [
            {
                "month": pt["month"],
                "total": pt["total"],
                "financial_net_worth": pt["financial_net_worth"],
                "mom_diff": pt["mom_diff"],
                "mom_pct": pt["mom_pct"],
                "account_count": pt["account_count"],
            }
            for pt in reversed(monthly_series[-6:])
        ]

        return {
            "updated_at": executed_at,
            "run_id": run_id,
            "trigger_event": trigger_event,
            "latest_month": latest["month"],
            "previous_month": prev["month"] if prev else None,
            "first_month": first["month"],
            "total_months": len(monthly_series),
            "active_accounts": sum(1 for a in accounts_by_id.values() if a.get("is_active")),
            "total_accounts": len(accounts_by_id),
            "current_net_worth": latest["total"],
            "total_assets": latest["assets"],
            "total_liabilities": latest["liabilities"],
            "real_estate_total": latest["real_estate"],
            "financial_net_worth": latest["financial_net_worth"],
            "cash_liquidity": latest["cash_liquidity"],
            "mom_diff": latest["mom_diff"],
            "mom_pct": latest["mom_pct"],
            "ytd_diff": latest["ytd_diff"],
            "ytd_pct": latest["ytd_pct"],
            "change_12m_diff": _round2(change_12m_diff),
            "change_12m_pct": _round4(change_12m_pct),
            "base_12m_month": base_12m["month"] if base_12m else None,
            "all_time_monthly_diff": latest["cumulative_diff"],
            "all_time_monthly_pct": latest["cumulative_pct"],
            "peak_value": peak_pt["total"],
            "peak_month": peak_pt["month"],
            "drawdown_abs": _round2(drawdown_abs),
            "drawdown_pct": _round4(drawdown_pct),
            "top_category": allocation["by_category"][0] if allocation.get("by_category") else None,
            "recent_months": recent_months,
            "yearly_summary": yearly_summary,
            "stats": {
                "avg_monthly_diff": _round2(avg_mom_diff),
                "median_monthly_diff": _round2(median_mom_diff),
                "avg_monthly_pct": _round4(avg_mom_pct),
                "median_monthly_pct": _round4(median_mom_pct),
                "monthly_volatility_pct": _round4(volatility_pct),
                "cagr_monthly_pct": _round4(cagr_monthly),
                "cagr_all_time_pct": yearly_summary.get("cagr_pct"),
                "first_yearly_year": yearly_summary.get("first_year"),
                "first_yearly_capital": yearly_summary.get("first_capital"),
                "positive_months": pos_months,
                "negative_months": neg_months,
                "positive_ratio_pct": _round4(pos_ratio),
                "best_month": {
                    "month": best_month_pt["month"],
                    "diff": best_month_pt["mom_diff"],
                    "pct": best_month_pt["mom_pct"],
                }
                if best_month_pt
                else None,
                "worst_month": {
                    "month": worst_month_pt["month"],
                    "diff": worst_month_pt["mom_diff"],
                    "pct": worst_month_pt["mom_pct"],
                }
                if worst_month_pt
                else None,
                "trend_monthly_slope_24m": _round2(slope),
                "forecast_6m": _round2(forecast_6m),
                "forecast_12m": _round2(forecast_12m),
            },
            "milestones": milestones,
        }
