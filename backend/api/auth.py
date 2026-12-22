"""Google Authentication and session management endpoints."""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, Request, Response

from backend.api.deps import (
    get_auth,
    get_root_store,
    get_workspace_service,
    require_auth,
    resolve_valid_user,
)
from backend.db.base import DocumentStore
from backend.logging_config import log_event
from backend.models import DevLoginRequest, GoogleAuthRequest
from backend.services.auth_service import (
    AuthService,
    LEGACY_SESSION_COOKIE_NAME,
    SESSION_COOKIE_NAME,
)
from backend.services.workspace_service import WorkspaceService


router = APIRouter(prefix="/api/auth", tags=["auth"])
logger = logging.getLogger(__name__)


def _set_session_cookie(response: Response, token: str, auth: AuthService) -> None:
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=token,
        httponly=True,
        samesite="lax",
        secure=auth.cfg.cookie_secure,
        max_age=auth.cfg.session_ttl_hours * 3600,
        path="/",
    )


@router.get("/config")
def auth_config(
    request: Request,
    auth: AuthService = Depends(get_auth),
    store: DocumentStore = Depends(get_root_store),
    ws_service: WorkspaceService = Depends(get_workspace_service),
):
    user = resolve_valid_user(request, auth, ws_service)
    workspace = ws_service.get_active_workspace(user) if user else None
    dev_email = ""
    if auth.cfg.dev_auth_bypass:
        dev_email = (
            auth.cfg.allowed_emails[0]
            if auth.cfg.allowed_emails
            else auth.cfg.default_dev_email
        )
    expose_infra = (user is not None) or (not auth.cfg.is_cloud_run)
    return {
        "app_name": auth.cfg.app_name,
        "google_client_id": auth.cfg.google_client_id,
        "google_enabled": bool(auth.cfg.google_client_id),
        "dev_auth_bypass": auth.cfg.dev_auth_bypass,
        "access_mode": auth.cfg.access_mode,
        "default_dev_email": dev_email,
        "authenticated": user is not None,
        "user": user.model_dump() if user else None,
        "workspace": workspace,
        "database": store.info() if expose_infra else None,
        "gcp_project": auth.cfg.gcp_project if expose_infra else None,
    }


@router.get("/me")
def me(
    user: UserInfo = Depends(require_auth),
    ws_service: WorkspaceService = Depends(get_workspace_service),
):
    workspace = ws_service.get_active_workspace(user)
    return {"user": user.model_dump(), "workspace": workspace}


@router.post("/google")
def login_with_google(
    payload: GoogleAuthRequest,
    response: Response,
    auth: AuthService = Depends(get_auth),
    ws_service: WorkspaceService = Depends(get_workspace_service),
):
    user = auth.verify_google_id_token(payload.credential)
    user_doc, workspace = ws_service.ensure_user_and_workspace(user)
    user = user.model_copy(
        update={
            "workspace_id": workspace["id"],
            "session_version": int(user_doc.get("session_version", 1)),
        }
    )
    token = auth.create_session_token(user)
    _set_session_cookie(response, token, auth)
    log_event(
        logger,
        logging.INFO,
        "auth.login_success",
        "User authenticated with Google",
        provider="google",
        user_id=user.id,
        workspace_id=workspace["id"],
    )
    return {"ok": True, "user": user.model_dump(), "workspace": workspace}


@router.post("/dev-login")
def dev_login(
    payload: DevLoginRequest,
    response: Response,
    auth: AuthService = Depends(get_auth),
    ws_service: WorkspaceService = Depends(get_workspace_service),
):
    user = auth.create_dev_user(email=payload.email, name=payload.name)
    user_doc, workspace = ws_service.ensure_user_and_workspace(user)
    user = user.model_copy(
        update={
            "workspace_id": workspace["id"],
            "session_version": int(user_doc.get("session_version", 1)),
        }
    )
    token = auth.create_session_token(user)
    _set_session_cookie(response, token, auth)
    log_event(
        logger,
        logging.INFO,
        "auth.login_success",
        "User authenticated with dev bypass",
        provider="dev",
        user_id=user.id,
        workspace_id=workspace["id"],
    )
    return {"ok": True, "user": user.model_dump(), "workspace": workspace}


@router.post("/logout")
def logout(
    request: Request,
    response: Response,
    auth: AuthService = Depends(get_auth),
    ws_service: WorkspaceService = Depends(get_workspace_service),
):
    user = resolve_valid_user(request, auth, ws_service)
    new_sv: int | None = None
    if user is not None:
        new_sv = ws_service.revoke_user_sessions(user)
    response.delete_cookie(key=SESSION_COOKIE_NAME, path="/")
    response.delete_cookie(key=LEGACY_SESSION_COOKIE_NAME, path="/")
    log_event(
        logger,
        logging.INFO,
        "auth.logout",
        "User session revoked and cleared",
        user_id=user.id if user else None,
        session_version=new_sv,
    )
    return {"ok": True}
