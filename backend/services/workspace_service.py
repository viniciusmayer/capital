"""User & Personal Workspace provisioning and settings service (Multi-Tenant)."""

from __future__ import annotations

import hashlib
import threading
import time
import uuid
from datetime import datetime, timezone
from typing import Any

from backend.config import Settings, settings
from backend.db.base import DocumentStore
from backend.models import UserInfo, WorkspaceUpdate
from backend.services.analytics_engine import AnalyticsEngine


COL_USERS = "users"
COL_WORKSPACES = "workspaces"
COL_WORKSPACE_OWNERS = "workspace_owners"


def _email_index_id(email: str) -> str:
    return hashlib.sha256(email.strip().lower().encode("utf-8")).hexdigest()[:24]


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _default_workspace_name(user: UserInfo) -> str:
    clean_name = (user.name or "").strip()
    if clean_name:
        first = clean_name.split()[0]
        return f"Portfólio de {first}"
    return "Meu Patrimônio"


class WorkspaceService:
    """Manages per-user personal workspaces on top of root DocumentStore."""

    def __init__(
        self,
        root_store: DocumentStore,
        cfg: Settings | None = None,
        session_version_cache_ttl: float = 15.0,
    ) -> None:
        self.root_store = root_store
        self.cfg = cfg or settings
        self._sv_lock = threading.Lock()
        self._sv_cache: dict[str, tuple[int, float]] = {}
        self._sv_cache_ttl = float(session_version_cache_ttl)

    def get_session_version(self, user_id: str) -> int:
        if not user_id:
            return 1
        now = time.monotonic()
        with self._sv_lock:
            cached = self._sv_cache.get(user_id)
            if cached is not None and (now - cached[1]) < self._sv_cache_ttl:
                return cached[0]
        user_doc = self.root_store.get_doc(COL_USERS, user_id)
        version = int(user_doc.get("session_version", 1)) if user_doc else 1
        with self._sv_lock:
            self._sv_cache[user_id] = (version, time.monotonic())
        return version

    def revoke_user_sessions(self, user: UserInfo) -> int:
        """Increment user's server-side session_version, invalidating all prior session tokens."""
        now_iso = _utc_now_iso()
        user_doc = self.root_store.get_doc(COL_USERS, user.id) or {
            "id": user.id,
            "email": user.email.strip().lower(),
            "name": user.name,
            "picture": user.picture,
            "auth_provider": user.auth_provider,
            "created_at": now_iso,
        }
        current_version = int(user_doc.get("session_version", 1))
        new_version = max(current_version, int(user.session_version)) + 1
        user_doc["session_version"] = new_version
        user_doc["last_logout_at"] = now_iso
        self.root_store.set_doc(COL_USERS, user.id, user_doc)
        with self._sv_lock:
            self._sv_cache[user.id] = (new_version, time.monotonic())
        return new_version

    def _is_demo_email(self, email: str) -> bool:
        normalized = email.strip().lower()
        return bool(normalized) and normalized in self.cfg.demo_emails

    def _normalize_workspace(self, ws: dict[str, Any], email: str = "") -> dict[str, Any]:
        owner_email = str(ws.get("owner_email") or email or "").strip().lower()
        ws["hide_monetary_values"] = bool(ws.get("hide_monetary_values", False))
        ws["is_demo"] = bool(ws.get("is_demo", False) or self._is_demo_email(owner_email))
        return ws

    def _set_owner_index(self, email: str, workspace_id: str) -> None:
        normalized = email.strip().lower()
        if not normalized or not workspace_id:
            return
        self.root_store.set_doc(
            COL_WORKSPACE_OWNERS,
            _email_index_id(normalized),
            {
                "email": normalized,
                "workspace_id": workspace_id,
                "updated_at": _utc_now_iso(),
            },
        )

    def _find_workspace_by_owner_email(self, email: str) -> dict[str, Any] | None:
        normalized = email.strip().lower()
        idx_doc = self.root_store.get_doc(COL_WORKSPACE_OWNERS, _email_index_id(normalized))
        if idx_doc and idx_doc.get("workspace_id"):
            ws = self.root_store.get_doc(COL_WORKSPACES, str(idx_doc["workspace_id"]))
            if ws and str(ws.get("owner_email", "")).strip().lower() == normalized:
                return ws

        # One-time legacy fallback (backfills O(1) index when found)
        for ws in self.root_store.list_docs(COL_WORKSPACES):
            if str(ws.get("owner_email", "")).strip().lower() == normalized:
                self._set_owner_index(normalized, ws["id"])
                return ws
        return None

    def _user_owns_workspace(self, user: UserInfo, ws: dict[str, Any]) -> bool:
        if ws.get("owner_user_id") and ws.get("owner_user_id") == user.id:
            return True
        if str(ws.get("owner_email", "")).strip().lower() == user.email.strip().lower():
            return True
        return False

    def ensure_user_and_workspace(self, user: UserInfo) -> tuple[dict[str, Any], dict[str, Any]]:
        """Ensure user record and personal workspace exist; adopt migrated workspace by email if present."""
        now = _utc_now_iso()
        email = user.email.strip().lower()
        user_doc = self.root_store.get_doc(COL_USERS, user.id)

        ws_doc: dict[str, Any] | None = None
        if user_doc and user_doc.get("default_workspace_id"):
            candidate = self.root_store.get_doc(COL_WORKSPACES, user_doc["default_workspace_id"])
            if candidate and self._user_owns_workspace(user, candidate):
                ws_doc = candidate

        if ws_doc is None:
            # Adopt pre-existing/migrated workspace owned by this email (e.g. legacy migration)
            migrated = self._find_workspace_by_owner_email(email)
            if migrated is not None:
                migrated["owner_user_id"] = user.id
                migrated["owner_email"] = email
                migrated["updated_at"] = now
                self._normalize_workspace(migrated, email)
                self.root_store.set_doc(COL_WORKSPACES, migrated["id"], migrated)
                ws_doc = migrated

        if ws_doc is None:
            ws_id = f"ws_{uuid.uuid4().hex[:12]}"
            is_demo = self._is_demo_email(email)
            ws_doc = {
                "id": ws_id,
                "name": "Portfólio Demo" if is_demo else _default_workspace_name(user),
                "owner_user_id": user.id,
                "owner_email": email,
                "birth_year": None,
                "currency": "BRL",
                "hide_monetary_values": False,
                "is_demo": is_demo,
                "members": {
                    email: {
                        "role": "owner",
                        "added_at": now,
                    }
                },
                "created_at": now,
                "updated_at": now,
            }
            self.root_store.set_doc(COL_WORKSPACES, ws_id, ws_doc)
            self._set_owner_index(email, ws_id)
            # Bootstrap empty materialized analytics for instant first load
            scoped = self.root_store.for_workspace(ws_id)
            AnalyticsEngine(scoped, birth_year=None).ensure_materialized()
        else:
            self._normalize_workspace(ws_doc, email)
            self._set_owner_index(email, ws_doc["id"])

        session_version = int(user_doc.get("session_version", 1)) if user_doc else 1
        new_user_doc = {
            "id": user.id,
            "email": email,
            "name": user.name,
            "picture": user.picture,
            "auth_provider": user.auth_provider,
            "default_workspace_id": ws_doc["id"],
            "workspace_ids": [ws_doc["id"]],
            "session_version": session_version,
            "created_at": user_doc.get("created_at", now) if user_doc else now,
            "last_login_at": now,
        }
        self.root_store.set_doc(COL_USERS, user.id, new_user_doc)
        with self._sv_lock:
            self._sv_cache[user.id] = (session_version, time.monotonic())
        return new_user_doc, ws_doc

    def get_active_workspace(self, user: UserInfo) -> dict[str, Any]:
        """Resolve and validate the authenticated user's personal workspace."""
        if user.workspace_id:
            ws = self.root_store.get_doc(COL_WORKSPACES, user.workspace_id)
            if ws and self._user_owns_workspace(user, ws):
                return self._normalize_workspace(ws, user.email)
        _, ws = self.ensure_user_and_workspace(user)
        return self._normalize_workspace(ws, user.email)

    def update_workspace(
        self, user: UserInfo, payload: WorkspaceUpdate
    ) -> tuple[dict[str, Any], dict[str, Any] | None]:
        ws = self.get_active_workspace(user)
        prev_birth_year = ws.get("birth_year")

        if payload.name is not None:
            ws["name"] = payload.name.strip()
        if payload.clear_birth_year:
            ws["birth_year"] = None
        elif payload.birth_year is not None:
            ws["birth_year"] = int(payload.birth_year)
        if payload.currency is not None:
            ws["currency"] = payload.currency.strip().upper() or "BRL"
        if payload.hide_monetary_values is not None:
            ws["hide_monetary_values"] = bool(payload.hide_monetary_values)

        self._normalize_workspace(ws, user.email)
        ws["updated_at"] = _utc_now_iso()
        self.root_store.set_doc(COL_WORKSPACES, ws["id"], ws)

        analytics_run: dict[str, Any] | None = None
        if ws.get("birth_year") != prev_birth_year:
            scoped = self.root_store.for_workspace(ws["id"])
            analytics_run = AnalyticsEngine(
                scoped, birth_year=ws.get("birth_year")
            ).recompute(
                trigger_event="workspace_updated",
                triggered_by=user.email,
                target_ref=ws["id"],
            )

        return ws, analytics_run
