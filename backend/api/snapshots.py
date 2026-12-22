"""Monthly balance snapshot endpoints (spreadsheet replacement workflow)."""

from __future__ import annotations

import re

from fastapi import APIRouter, Depends, HTTPException, Path

from backend.api.deps import get_portfolio, require_auth
from backend.models import MonthlySnapshotUpsert, SingleBalancePatch, UserInfo, YearlyRecordUpsert
from backend.services.portfolio_service import PortfolioService


router = APIRouter(prefix="/api/snapshots", tags=["snapshots"])


def _validate_month_param(month: str) -> str:
    if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", month):
        raise HTTPException(status_code=400, detail="Mês inválido. Use o formato YYYY-MM.")
    return month


@router.get("")
def list_snapshots(
    _user: UserInfo = Depends(require_auth),
    portfolio: PortfolioService = Depends(get_portfolio),
):
    items = portfolio.list_snapshots()
    return {
        "count": len(items),
        "months": [s["month"] for s in items],
        "items": items,
    }


@router.get("/{month}")
def get_snapshot_with_context(
    month: str,
    _user: UserInfo = Depends(require_auth),
    portfolio: PortfolioService = Depends(get_portfolio),
):
    _validate_month_param(month)
    snap = portfolio.get_snapshot(month)
    prev = portfolio.get_previous_snapshot(month)
    return {
        "month": month,
        "exists": snap is not None,
        "snapshot": snap,
        "previous_snapshot": prev,
    }


@router.put("/{month}")
def upsert_snapshot(
    month: str,
    payload: MonthlySnapshotUpsert,
    user: UserInfo = Depends(require_auth),
    portfolio: PortfolioService = Depends(get_portfolio),
):
    _validate_month_param(month)
    if payload.month != month:
        payload = payload.model_copy(update={"month": month})
    doc, run = portfolio.upsert_snapshot(payload, actor=user.email)
    return {"snapshot": doc, "analytics_run": run}


@router.patch("/{month}/entry")
def patch_single_balance(
    month: str,
    payload: SingleBalancePatch,
    user: UserInfo = Depends(require_auth),
    portfolio: PortfolioService = Depends(get_portfolio),
):
    _validate_month_param(month)
    doc, run = portfolio.patch_single_balance(month, payload, actor=user.email)
    return {"snapshot": doc, "analytics_run": run}


@router.delete("/{month}")
def delete_snapshot(
    month: str,
    user: UserInfo = Depends(require_auth),
    portfolio: PortfolioService = Depends(get_portfolio),
):
    _validate_month_param(month)
    existed, run = portfolio.delete_snapshot(month, actor=user.email)
    if not existed:
        raise HTTPException(status_code=404, detail="Mês não encontrado.")
    return {"ok": True, "analytics_run": run}


@router.put("/yearly/{year}")
def upsert_yearly_record(
    payload: YearlyRecordUpsert,
    year: int = Path(..., ge=1990, le=2100),
    user: UserInfo = Depends(require_auth),
    portfolio: PortfolioService = Depends(get_portfolio),
):
    if payload.year != year:
        payload = payload.model_copy(update={"year": year})
    doc, run = portfolio.upsert_yearly_record(payload, actor=user.email)
    return {"record": doc, "analytics_run": run}
