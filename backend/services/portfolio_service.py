"""
Portfolio CRUD Service with automatic post-write AnalyticsEngine triggers.

Every data insertion, modification, or deletion commits to the NoSQL DocumentStore
and immediately dispatches `analytics.recompute(...)`.
"""

from __future__ import annotations

import re
import unicodedata
from datetime import datetime, timezone
from typing import Any

from fastapi import HTTPException

from backend.db.base import DocumentStore
from backend.models import (
    AccountCreate,
    AccountUpdate,
    MonthlySnapshotUpsert,
    SingleBalancePatch,
    YearlyRecordUpsert,
)
from backend.services.analytics_engine import (
    AnalyticsEngine,
    COL_ACCOUNTS,
    COL_ANALYTICS,
    COL_SNAPSHOTS,
    COL_YEARLY,
)


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def slugify_account_id(institution: str, account_type: str = "") -> str:
    raw = f"{institution}__{account_type}" if account_type else institution
    normalized = unicodedata.normalize("NFKD", raw).encode("ascii", "ignore").decode("ascii")
    slug = re.sub(r"[^a-z0-9]+", "_", normalized.lower()).strip("_")
    return slug or "conta"


def build_account_label(institution: str, account_type: str = "") -> str:
    inst = institution.strip()
    atype = account_type.strip()
    return f"{inst} — {atype}" if atype else inst


MAX_ACCOUNTS_PER_WORKSPACE = 300
MAX_SNAPSHOTS_PER_WORKSPACE = 600
MAX_YEARLY_RECORDS_PER_WORKSPACE = 150


class PortfolioService:
    """Manages accounts, monthly balance snapshots, and yearly history."""

    def __init__(self, store: DocumentStore, analytics: AnalyticsEngine) -> None:
        self.store = store
        self.analytics = analytics

    # ---- Accounts ----

    def list_accounts(self, include_inactive: bool = True) -> list[dict[str, Any]]:
        docs = self.store.list_docs(COL_ACCOUNTS)
        if not include_inactive:
            docs = [d for d in docs if d.get("is_active", True)]
        docs.sort(key=lambda d: (d.get("display_order", 100), d.get("label", "").lower()))
        return docs

    def get_account(self, account_id: str) -> dict[str, Any] | None:
        return self.store.get_doc(COL_ACCOUNTS, account_id)

    def create_account(
        self, payload: AccountCreate, actor: str = "user"
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        if len(self.store.list_docs(COL_ACCOUNTS)) >= MAX_ACCOUNTS_PER_WORKSPACE:
            raise HTTPException(
                status_code=400,
                detail=f"Limite máximo de {MAX_ACCOUNTS_PER_WORKSPACE} contas por portfólio atingido.",
            )
        base_id = slugify_account_id(payload.institution, payload.account_type)
        account_id = base_id
        suffix = 2
        while self.store.get_doc(COL_ACCOUNTS, account_id) is not None:
            account_id = f"{base_id}_{suffix}"
            suffix += 1

        now = _utc_now_iso()
        doc = {
            "id": account_id,
            "institution": payload.institution.strip(),
            "account_type": payload.account_type.strip(),
            "label": build_account_label(payload.institution, payload.account_type),
            "category": payload.category,
            "is_active": payload.is_active,
            "is_liability": payload.is_liability or payload.category == "Passivos & Dívidas",
            "is_real_estate": payload.is_real_estate or payload.category == "Imóveis",
            "is_liquid": payload.is_liquid or payload.category in ("Caixa & Liquidez", "Benefícios"),
            "currency": payload.currency,
            "notes": payload.notes,
            "display_order": payload.display_order,
            "created_at": now,
            "updated_at": now,
        }
        self.store.set_doc(COL_ACCOUNTS, account_id, doc)
        run = self.analytics.recompute(
            trigger_event="account_created",
            triggered_by=actor,
            target_ref=account_id,
        )
        return doc, run

    def update_account(
        self, account_id: str, payload: AccountUpdate, actor: str = "user"
    ) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
        existing = self.store.get_doc(COL_ACCOUNTS, account_id)
        if not existing:
            return None, None

        updates = payload.model_dump(exclude_none=True)
        existing.update(updates)
        existing["label"] = build_account_label(
            existing["institution"], existing.get("account_type", "")
        )
        if "category" in updates:
            if "is_real_estate" not in updates:
                existing["is_real_estate"] = existing["category"] == "Imóveis"
            if "is_liability" not in updates:
                existing["is_liability"] = existing["category"] == "Passivos & Dívidas"
            if "is_liquid" not in updates:
                existing["is_liquid"] = existing["category"] in ("Caixa & Liquidez", "Benefícios")
        existing["updated_at"] = _utc_now_iso()

        self.store.set_doc(COL_ACCOUNTS, account_id, existing)
        run = self.analytics.recompute(
            trigger_event="account_updated",
            triggered_by=actor,
            target_ref=account_id,
        )
        return existing, run

    def delete_account(
        self, account_id: str, actor: str = "user"
    ) -> tuple[bool, dict[str, Any] | None]:
        existed = self.store.delete_doc(COL_ACCOUNTS, account_id)
        if not existed:
            return False, None
        run = self.analytics.recompute(
            trigger_event="account_deleted",
            triggered_by=actor,
            target_ref=account_id,
        )
        return True, run

    # ---- Monthly Snapshots ----

    def list_snapshots(self) -> list[dict[str, Any]]:
        docs = self.store.list_docs(COL_SNAPSHOTS)
        docs.sort(key=lambda d: d.get("month", ""), reverse=True)
        return docs

    def get_snapshot(self, month: str) -> dict[str, Any] | None:
        return self.store.get_doc(COL_SNAPSHOTS, month)

    def get_previous_snapshot(self, month: str) -> dict[str, Any] | None:
        docs = sorted(
            [d for d in self.store.list_docs(COL_SNAPSHOTS) if d.get("month", "") < month],
            key=lambda d: d["month"],
        )
        return docs[-1] if docs else None

    def upsert_snapshot(
        self, payload: MonthlySnapshotUpsert, actor: str = "user"
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        existing = self.store.get_doc(COL_SNAPSHOTS, payload.month)
        if existing is None and len(self.store.list_docs(COL_SNAPSHOTS)) >= MAX_SNAPSHOTS_PER_WORKSPACE:
            raise HTTPException(
                status_code=400,
                detail=f"Limite máximo de {MAX_SNAPSHOTS_PER_WORKSPACE} meses por portfólio atingido.",
            )
        now = _utc_now_iso()
        clean_entries = {
            k: round(float(v), 2)
            for k, v in payload.entries.items()
            if v is not None
        }
        doc = {
            "id": payload.month,
            "month": payload.month,
            "reference_date": payload.reference_date or f"{payload.month}-01",
            "entries": clean_entries,
            "total": round(sum(clean_entries.values()), 2),
            "notes": payload.notes,
            "source": payload.source,
            "created_at": existing["created_at"] if existing else now,
            "updated_at": now,
            "updated_by": actor,
        }
        self.store.set_doc(COL_SNAPSHOTS, payload.month, doc)
        event = "snapshot_updated" if existing else "snapshot_created"
        run = self.analytics.recompute(
            trigger_event=event,
            triggered_by=actor,
            target_ref=payload.month,
        )
        return doc, run

    def patch_single_balance(
        self, month: str, payload: SingleBalancePatch, actor: str = "user"
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        existing = self.store.get_doc(COL_SNAPSHOTS, month)
        if existing is None and len(self.store.list_docs(COL_SNAPSHOTS)) >= MAX_SNAPSHOTS_PER_WORKSPACE:
            raise HTTPException(
                status_code=400,
                detail=f"Limite máximo de {MAX_SNAPSHOTS_PER_WORKSPACE} meses por portfólio atingido.",
            )
        now = _utc_now_iso()
        entries = dict(existing.get("entries", {})) if existing else {}
        if payload.value is None:
            entries.pop(payload.account_id, None)
        else:
            entries[payload.account_id] = round(float(payload.value), 2)

        doc = {
            "id": month,
            "month": month,
            "reference_date": (existing or {}).get("reference_date") or f"{month}-01",
            "entries": entries,
            "total": round(sum(entries.values()), 2),
            "notes": (existing or {}).get("notes", ""),
            "source": (existing or {}).get("source", "manual"),
            "created_at": (existing or {}).get("created_at", now),
            "updated_at": now,
            "updated_by": actor,
        }
        self.store.set_doc(COL_SNAPSHOTS, month, doc)
        run = self.analytics.recompute(
            trigger_event="balance_patched",
            triggered_by=actor,
            target_ref=f"{month}:{payload.account_id}",
        )
        return doc, run

    def delete_snapshot(
        self, month: str, actor: str = "user"
    ) -> tuple[bool, dict[str, Any] | None]:
        existed = self.store.delete_doc(COL_SNAPSHOTS, month)
        if not existed:
            return False, None
        run = self.analytics.recompute(
            trigger_event="snapshot_deleted",
            triggered_by=actor,
            target_ref=month,
        )
        return True, run

    # ---- Yearly History (independent Annual Entries) ----

    def list_yearly_records(self) -> list[dict[str, Any]]:
        docs = self.store.list_docs(COL_YEARLY)
        docs.sort(key=lambda d: int(d.get("year", 0)), reverse=True)
        return docs

    def get_yearly_record(self, year: int) -> dict[str, Any] | None:
        return self.store.get_doc(COL_YEARLY, str(year))

    def upsert_yearly_record(
        self, payload: YearlyRecordUpsert, actor: str = "user"
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        doc_id = str(payload.year)
        existing = self.store.get_doc(COL_YEARLY, doc_id)
        if (
            existing is None
            and len(self.store.list_docs(COL_YEARLY)) >= MAX_YEARLY_RECORDS_PER_WORKSPACE
        ):
            raise HTTPException(
                status_code=400,
                detail=f"Limite máximo de {MAX_YEARLY_RECORDS_PER_WORKSPACE} registros anuais por portfólio atingido.",
            )
        now = _utc_now_iso()
        doc = {
            "id": doc_id,
            "year": payload.year,
            "capital": round(float(payload.capital), 2),
            "assets": round(float(payload.assets), 2) if payload.assets is not None else None,
            "liabilities": round(float(payload.liabilities), 2)
            if payload.liabilities is not None
            else None,
            "adjustment": round(float(payload.adjustment), 2),
            "notes": payload.notes,
            "source": "manual",
            "created_at": existing.get("created_at", now) if existing else now,
            "updated_at": now,
            "updated_by": actor,
        }
        self.store.set_doc(COL_YEARLY, doc_id, doc)
        event = "yearly_record_updated" if existing else "yearly_record_created"
        run = self.analytics.recompute(
            trigger_event=event,
            triggered_by=actor,
            target_ref=doc_id,
        )
        return doc, run

    def delete_yearly_record(
        self, year: int, actor: str = "user"
    ) -> tuple[bool, dict[str, Any] | None]:
        doc_id = str(year)
        existed = self.store.delete_doc(COL_YEARLY, doc_id)
        if not existed:
            return False, None
        run = self.analytics.recompute(
            trigger_event="yearly_record_deleted",
            triggered_by=actor,
            target_ref=doc_id,
        )
        return True, run

    # ---- Analytics Read Helpers (Reads only materialized NoSQL docs!) ----

    def get_materialized(self, doc_id: str) -> dict[str, Any]:
        doc = self.store.get_doc(COL_ANALYTICS, doc_id)
        if doc is None:
            self.analytics.recompute(
                trigger_event="cache_miss_recompute",
                triggered_by="system",
                target_ref=doc_id,
            )
            doc = self.store.get_doc(COL_ANALYTICS, doc_id) or {}
        return doc
