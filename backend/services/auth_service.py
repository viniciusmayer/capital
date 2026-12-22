"""
Google Account Authentication & Signed Session Service.

- Production: verifies Google Identity Services (GIS) ID tokens (RS256) against
  Google's official JWKS endpoint (https://www.googleapis.com/oauth2/v3/certs),
  validates `aud`, `iss`, `exp`, `email_verified`, and checks `ALLOWED_EMAILS`.
- Local Dev Mode: when `DEV_AUTH_BYPASS=true` (default only when GOOGLE_CLIENT_ID
  is unset), provides a local development sign-in restricted to `ALLOWED_EMAILS`.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import time
import urllib.request
from typing import Any

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from fastapi import HTTPException, Request, status

from backend.config import Settings, settings
from backend.logging_config import log_event
from backend.models import UserInfo


logger = logging.getLogger(__name__)


# Firebase Hosting only forwards cookies named `__session` to Cloud Run backends.
SESSION_COOKIE_NAME = "__session"
LEGACY_SESSION_COOKIE_NAME = "capital_session"
GOOGLE_JWKS_URL = "https://www.googleapis.com/oauth2/v3/certs"
GOOGLE_ISSUERS = {"accounts.google.com", "https://accounts.google.com"}


def _b64url_decode(data: str) -> bytes:
    rem = len(data) % 4
    if rem:
        data += "=" * (4 - rem)
    return base64.urlsafe_b64decode(data.encode("ascii"))


def _b64url_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _jwk_to_rsa_public_key(jwk: dict[str, Any]) -> rsa.RSAPublicKey:
    n = int.from_bytes(_b64url_decode(jwk["n"]), "big")
    e = int.from_bytes(_b64url_decode(jwk["e"]), "big")
    return rsa.RSAPublicNumbers(e, n).public_key()


def _dev_user_id(email: str) -> str:
    digest = hashlib.sha256(email.strip().lower().encode("utf-8")).hexdigest()[:16]
    return f"dev_{digest}"


class AuthService:
    """Handles Google ID token verification, access policy enforcement, and session cookies."""

    def __init__(self, cfg: Settings | None = None) -> None:
        self.cfg = cfg or settings
        self._jwks_cache: dict[str, Any] = {}
        self._jwks_fetched_at: float = 0.0

    def is_email_allowed(self, email: str) -> bool:
        normalized = email.strip().lower()
        if not normalized:
            return False
        if self.cfg.access_mode == "open":
            return True
        return normalized in self.cfg.allowed_emails

    def _fetch_google_jwks(self, force_refresh: bool = False) -> dict[str, dict[str, Any]]:
        now = time.time()
        if not force_refresh and self._jwks_cache and (now - self._jwks_fetched_at) < 3600:
            return self._jwks_cache
        req = urllib.request.Request(
            GOOGLE_JWKS_URL,
            headers={"User-Agent": "capital-app/1.0"},
        )
        with urllib.request.urlopen(req, timeout=8) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        keys = {k["kid"]: k for k in payload.get("keys", []) if "kid" in k}
        self._jwks_cache = keys
        self._jwks_fetched_at = now
        return keys

    def verify_google_id_token(self, id_token: str) -> UserInfo:
        """Cryptographically verify a Google ID Token (JWT RS256) and enforce allowlist."""
        if not self.cfg.google_client_id:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="GOOGLE_CLIENT_ID não configurado no servidor.",
            )

        parts = id_token.split(".")
        if len(parts) != 3:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Token Google inválido (formato JWT incorreto).",
            )

        try:
            header = json.loads(_b64url_decode(parts[0]).decode("utf-8"))
            claims = json.loads(_b64url_decode(parts[1]).decode("utf-8"))
            signature = _b64url_decode(parts[2])
        except Exception as exc:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Não foi possível decodificar o token Google.",
            ) from exc

        if header.get("alg") != "RS256":
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Algoritmo de assinatura Google não suportado.",
            )

        kid = header.get("kid")
        if not kid:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Token Google sem identificador de chave (kid).",
            )

        try:
            keys = self._fetch_google_jwks(force_refresh=False)
            if kid not in keys:
                keys = self._fetch_google_jwks(force_refresh=True)
            jwk = keys.get(kid)
            if not jwk:
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="Chave pública do Google não encontrada.",
                )
            pub_key = _jwk_to_rsa_public_key(jwk)
            signing_input = f"{parts[0]}.{parts[1]}".encode("ascii")
            pub_key.verify(signature, signing_input, padding.PKCS1v15(), hashes.SHA256())
        except HTTPException:
            raise
        except Exception as exc:
            log_event(
                logger,
                logging.WARNING,
                "auth.login_failed",
                "Google ID token cryptographic verification failed",
                reason="invalid_signature",
                error_type=type(exc).__name__,
            )
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Falha na verificação do token Google. Tente entrar novamente.",
            ) from exc

        now = time.time()
        if claims.get("iss") not in GOOGLE_ISSUERS:
            log_event(
                logger,
                logging.WARNING,
                "auth.login_failed",
                "Google ID token rejected due to invalid issuer",
                reason="invalid_issuer",
            )
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Emissor (iss) do token Google inválido.",
            )
        if claims.get("aud") != self.cfg.google_client_id:
            log_event(
                logger,
                logging.WARNING,
                "auth.login_failed",
                "Google ID token rejected due to audience mismatch",
                reason="invalid_audience",
            )
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Audiência (aud) do token Google não corresponde ao GOOGLE_CLIENT_ID.",
            )
        if float(claims.get("exp", 0)) < now - 30:
            log_event(
                logger,
                logging.WARNING,
                "auth.login_failed",
                "Google ID token expired",
                reason="token_expired",
            )
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Token Google expirado. Faça login novamente.",
            )
        if not claims.get("email_verified"):
            log_event(
                logger,
                logging.WARNING,
                "auth.login_failed",
                "Google account email not verified",
                reason="unverified_email",
            )
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="O e-mail da conta Google não está verificado.",
            )

        email = str(claims.get("email", "")).strip().lower()
        if not email or not self.is_email_allowed(email):
            log_event(
                logger,
                logging.WARNING,
                "auth.login_failed",
                "Google account denied by access allowlist",
                reason="not_allowed",
            )
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"A conta {email} não está autorizada a acessar esta aplicação.",
            )

        google_sub = str(claims.get("sub", "")).strip()
        user_id = f"google_{google_sub}" if google_sub else _dev_user_id(email)

        return UserInfo(
            id=user_id,
            email=email,
            name=str(claims.get("name") or email.split("@")[0]),
            picture=str(claims.get("picture") or ""),
            auth_provider="google",
        )

    def create_dev_user(self, email: str | None = None, name: str | None = None) -> UserInfo:
        if not self.cfg.dev_auth_bypass:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Modo de login local está desabilitado neste ambiente.",
            )
        fallback_email = (
            self.cfg.allowed_emails[0]
            if self.cfg.allowed_emails
            else (self.cfg.default_dev_email or "viniciusmayer@gmail.com")
        )
        chosen_email = (email or fallback_email).strip().lower()
        if not self.is_email_allowed(chosen_email):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"O e-mail {chosen_email} não está na lista de contas autorizadas (ALLOWED_EMAILS).",
            )
        default_name = chosen_email.split("@")[0].replace(".", " ").title()
        return UserInfo(
            id=_dev_user_id(chosen_email),
            email=chosen_email,
            name=(name or default_name).strip(),
            picture="",
            auth_provider="dev",
        )

    # ---- Signed Session Token (HMAC-SHA256) ----

    def create_session_token(self, user: UserInfo) -> str:
        now = int(time.time())
        exp = now + self.cfg.session_ttl_hours * 3600
        header = {"alg": "HS256", "typ": "JWT"}
        payload = {
            "uid": user.id or _dev_user_id(user.email),
            "sub": user.email,
            "wid": user.workspace_id,
            "sv": int(user.session_version),
            "name": user.name,
            "picture": user.picture,
            "provider": user.auth_provider,
            "iat": now,
            "exp": exp,
        }
        h_enc = _b64url_encode(json.dumps(header, separators=(",", ":")).encode("utf-8"))
        p_enc = _b64url_encode(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
        signing_input = f"{h_enc}.{p_enc}".encode("ascii")
        sig = hmac.new(
            self.cfg.session_secret.encode("utf-8"), signing_input, hashlib.sha256
        ).digest()
        return f"{h_enc}.{p_enc}.{_b64url_encode(sig)}"

    def verify_session_token(self, token: str) -> UserInfo | None:
        parts = token.split(".")
        if len(parts) != 3:
            return None
        try:
            header = json.loads(_b64url_decode(parts[0]).decode("utf-8"))
            if header.get("alg") != "HS256":
                return None
            signing_input = f"{parts[0]}.{parts[1]}".encode("ascii")
            expected_sig = hmac.new(
                self.cfg.session_secret.encode("utf-8"), signing_input, hashlib.sha256
            ).digest()
            actual_sig = _b64url_decode(parts[2])
            if not hmac.compare_digest(expected_sig, actual_sig):
                return None
            payload = json.loads(_b64url_decode(parts[1]).decode("utf-8"))
            now = time.time()
            if float(payload.get("exp", 0)) < now:
                return None
            if float(payload.get("iat", 0)) > now + 300:
                return None
            email = str(payload.get("sub", "")).strip().lower()
            if not email or not self.is_email_allowed(email):
                return None
            uid = str(payload.get("uid") or _dev_user_id(email))
            wid = str(payload.get("wid") or "")
            sv = int(payload.get("sv", 1))
            return UserInfo(
                id=uid,
                email=email,
                name=str(payload.get("name") or email),
                picture=str(payload.get("picture") or ""),
                auth_provider="google" if payload.get("provider") == "google" else "dev",
                workspace_id=wid,
                session_version=sv,
            )
        except Exception:
            return None

    def get_current_user(self, request: Request) -> UserInfo | None:
        token = (
            request.cookies.get(SESSION_COOKIE_NAME)
            or request.cookies.get(LEGACY_SESSION_COOKIE_NAME)
        )
        if not token:
            auth_hdr = request.headers.get("Authorization", "")
            if auth_hdr.startswith("Bearer "):
                token = auth_hdr[7:].strip()
        if not token:
            return None
        return self.verify_session_token(token)

    def require_user(self, request: Request) -> UserInfo:
        user = self.get_current_user(request)
        if not user:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Autenticação necessária. Entre com sua conta Google.",
            )
        return user
