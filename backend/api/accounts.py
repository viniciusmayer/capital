"""Account management API endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Path, Query, status

from backend.api.deps import get_portfolio, require_auth
from backend.models import ACCOUNT_CATEGORIES, ACCOUNT_ID_PATTERN, AccountCreate, AccountUpdate, UserInfo
from backend.services.portfolio_service import PortfolioService


router = APIRouter(prefix="/api/accounts", tags=["accounts"])


@router.get("")
def list_accounts(
    include_inactive: bool = Query(True),
    _user: UserInfo = Depends(require_auth),
    portfolio: PortfolioService = Depends(get_portfolio),
):
    return {
        "categories": list(ACCOUNT_CATEGORIES),
        "items": portfolio.list_accounts(include_inactive=include_inactive),
    }


@router.post("", status_code=status.HTTP_201_CREATED)
def create_account(
    payload: AccountCreate,
    user: UserInfo = Depends(require_auth),
    portfolio: PortfolioService = Depends(get_portfolio),
):
    doc, run = portfolio.create_account(payload, actor=user.email)
    return {"account": doc, "analytics_run": run}


@router.patch("/{account_id}")
def update_account(
    payload: AccountUpdate,
    account_id: str = Path(..., pattern=ACCOUNT_ID_PATTERN),
    user: UserInfo = Depends(require_auth),
    portfolio: PortfolioService = Depends(get_portfolio),
):
    doc, run = portfolio.update_account(account_id, payload, actor=user.email)
    if not doc:
        raise HTTPException(status_code=404, detail="Conta não encontrada.")
    return {"account": doc, "analytics_run": run}


@router.delete("/{account_id}")
def delete_account(
    account_id: str = Path(..., pattern=ACCOUNT_ID_PATTERN),
    user: UserInfo = Depends(require_auth),
    portfolio: PortfolioService = Depends(get_portfolio),
):
    existed, run = portfolio.delete_account(account_id, actor=user.email)
    if not existed:
        raise HTTPException(status_code=404, detail="Conta não encontrada.")
    return {"ok": True, "analytics_run": run}
