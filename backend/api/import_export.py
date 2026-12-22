"""Import (.xlsx spreadsheet) and export (JSON / CSV) endpoints."""

from __future__ import annotations

import csv
import io
import json
import logging

from fastapi import APIRouter, Depends, File, HTTPException, Query, Request, UploadFile
from fastapi.responses import Response

from backend.api.deps import get_analytics, get_portfolio, get_store, require_auth
from backend.db.base import DocumentStore
from backend.logging_config import log_event
from backend.models import UserInfo
from backend.services.analytics_engine import (
    AnalyticsEngine,
    COL_ACCOUNTS,
    COL_SNAPSHOTS,
    COL_YEARLY,
)
from backend.services.portfolio_service import PortfolioService
from backend.services.spreadsheet_importer import import_xlsx_bytes


router = APIRouter(prefix="/api/data", tags=["import-export"])
logger = logging.getLogger(__name__)

_CSV_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def _csv_safe(value: object) -> str:
    """Neutralize spreadsheet formula injection (CWE-1236) on CSV text fields."""
    text = str(value if value is not None else "")
    if text and text[0] in _CSV_FORMULA_PREFIXES:
        return "'" + text
    return text


@router.post("/import/xlsx")
async def upload_and_import_xlsx(
    request: Request,
    file: UploadFile = File(...),
    replace_existing: bool = Query(False),
    user: UserInfo = Depends(require_auth),
    store: DocumentStore = Depends(get_store),
    analytics: AnalyticsEngine = Depends(get_analytics),
):
    if not file.filename or not file.filename.lower().endswith(".xlsx"):
        raise HTTPException(status_code=400, detail="Envie um arquivo .xlsx válido.")
    max_mb = int(getattr(request.app.state.settings, "max_upload_mb", 5))
    max_bytes = max_mb * 1024 * 1024
    raw = await file.read(max_bytes + 1)
    if len(raw) > max_bytes:
        raise HTTPException(
            status_code=413,
            detail=f"Arquivo excede o limite máximo de {max_mb} MB.",
        )
    if len(raw) < 100:
        raise HTTPException(status_code=400, detail="Arquivo .xlsx vazio ou corrompido.")
    try:
        summary = import_xlsx_bytes(
            file_bytes=raw,
            store=store,
            analytics=analytics,
            actor=user.email,
            replace_existing=replace_existing,
        )
    except ValueError as exc:
        log_event(
            logger,
            logging.WARNING,
            "data.import_xlsx_failed",
            "XLSX validation rejected",
            user_id=user.id,
            error_type="ValueError",
            file_size_bytes=len(raw),
        )
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        log_event(
            logger,
            logging.WARNING,
            "data.import_xlsx_failed",
            "XLSX import failed",
            user_id=user.id,
            error_type=type(exc).__name__,
            file_size_bytes=len(raw),
        )
        raise HTTPException(
            status_code=422,
            detail="Não foi possível processar a planilha .xlsx. Verifique se o arquivo é válido.",
        ) from exc
    log_event(
        logger,
        logging.INFO,
        "data.import_xlsx_success",
        "XLSX spreadsheet imported",
        user_id=user.id,
        replace_existing=replace_existing,
        file_size_bytes=len(raw),
        accounts_imported=summary.get("accounts_imported"),
        months_imported=summary.get("months_imported"),
        yearly_imported=summary.get("yearly_imported"),
    )
    return {"ok": True, "summary": summary}


@router.get("/export/json")
def export_full_json(
    user: UserInfo = Depends(require_auth),
    store: DocumentStore = Depends(get_store),
):
    payload = {
        "accounts": store.list_docs(COL_ACCOUNTS),
        "monthly_snapshots": sorted(
            store.list_docs(COL_SNAPSHOTS), key=lambda x: x.get("month", "")
        ),
        "yearly_history": sorted(
            store.list_docs(COL_YEARLY), key=lambda x: int(x.get("year", 0))
        ),
    }
    log_event(
        logger,
        logging.INFO,
        "data.export",
        "Portfolio exported as JSON",
        format="json",
        user_id=user.id,
        accounts_count=len(payload["accounts"]),
        months_count=len(payload["monthly_snapshots"]),
        yearly_count=len(payload["yearly_history"]),
    )
    return Response(
        content=json.dumps(payload, ensure_ascii=False, indent=2),
        media_type="application/json",
        headers={"Content-Disposition": 'attachment; filename="capital-backup.json"'},
    )


@router.get("/export/csv")
def export_monthly_matrix_csv(
    user: UserInfo = Depends(require_auth),
    portfolio: PortfolioService = Depends(get_portfolio),
):
    accounts = portfolio.list_accounts(include_inactive=True)
    snapshots = sorted(portfolio.list_snapshots(), key=lambda x: x["month"])
    buf = io.StringIO()
    writer = csv.writer(buf)
    header = ["Instituição", "Tipo", "Categoria"] + [s["month"] for s in snapshots]
    writer.writerow(header)

    # Total row
    writer.writerow(
        ["TOTAL", "", "Patrimônio Líquido"] + [f"{s.get('total', 0):.2f}" for s in snapshots]
    )
    for acct in accounts:
        row = [
            _csv_safe(acct["institution"]),
            _csv_safe(acct.get("account_type", "")),
            _csv_safe(acct.get("category", "")),
        ]
        for s in snapshots:
            val = (s.get("entries") or {}).get(acct["id"])
            row.append("" if val is None else f"{val:.2f}")
        writer.writerow(row)

    log_event(
        logger,
        logging.INFO,
        "data.export",
        "Portfolio exported as CSV",
        format="csv",
        user_id=user.id,
        accounts_count=len(accounts),
        months_count=len(snapshots),
    )
    return Response(
        content=buf.getvalue().encode("utf-8-sig"),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="capital-mensal.csv"'},
    )
