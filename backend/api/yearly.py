"""Dedicated REST API routes for Annual Entries (`yearly_history`)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Path, Query

from backend.api.deps import get_portfolio, require_auth
from backend.models import UserInfo, YearlyRecordUpsert
from backend.services.portfolio_service import PortfolioService


router = APIRouter(prefix="/api/yearly", tags=["yearly"])


@router.get("")
def list_yearly_records(
    search: str | None = Query(None),
    year_from: int | None = Query(None),
    year_to: int | None = Query(None),
    _user: UserInfo = Depends(require_auth),
    portfolio: PortfolioService = Depends(get_portfolio),
):
    items = portfolio.list_yearly_records()
    if year_from is not None:
        items = [r for r in items if int(r["year"]) >= year_from]
    if year_to is not None:
        items = [r for r in items if int(r["year"]) <= year_to]
    if search:
        q = search.strip().lower()
        items = [
            r
            for r in items
            if q in str(r.get("year", ""))
            or q in str(r.get("notes", "")).lower()
            or q in str(r.get("source", "")).lower()
        ]
    return {"count": len(items), "items": items}


@router.get("/{year}")
def get_yearly_record(
    year: int = Path(..., ge=1990, le=2100),
    _user: UserInfo = Depends(require_auth),
    portfolio: PortfolioService = Depends(get_portfolio),
):
    rec = portfolio.get_yearly_record(year)
    if not rec:
        raise HTTPException(status_code=404, detail=f"Lançamento anual de {year} não encontrado.")
    return {"record": rec}


@router.put("/{year}")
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


@router.delete("/{year}")
def delete_yearly_record(
    year: int = Path(..., ge=1990, le=2100),
    user: UserInfo = Depends(require_auth),
    portfolio: PortfolioService = Depends(get_portfolio),
):
    existed, run = portfolio.delete_yearly_record(year, actor=user.email)
    if not existed:
        raise HTTPException(status_code=404, detail=f"Lançamento anual de {year} não encontrado.")
    return {"ok": True, "analytics_run": run}
