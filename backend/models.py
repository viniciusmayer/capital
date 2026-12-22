"""Pydantic schemas for Capital portfolio API and NoSQL documents."""

from __future__ import annotations

import math
import re
from typing import Any, Literal
from pydantic import BaseModel, Field, field_validator


MAX_SNAPSHOT_ENTRIES = 300
ACCOUNT_ID_PATTERN = r"^[a-zA-Z0-9_-]{1,120}$"
_ACCOUNT_ID_RE = re.compile(ACCOUNT_ID_PATTERN)


def _ensure_finite(v: float | None) -> float | None:
    if v is not None and not math.isfinite(v):
        raise ValueError("Valor numérico inválido (NaN ou infinito não é permitido).")
    return v


ACCOUNT_CATEGORIES = (
    "Imóveis",
    "Previdência",
    "Renda Variável",
    "Renda Fixa & Tesouro",
    "Caixa & Liquidez",
    "Benefícios",
    "Cripto & Moedas",
    "Passivos & Dívidas",
    "Outros",
)


class AccountCreate(BaseModel):
    institution: str = Field(..., min_length=1, max_length=100)
    account_type: str = Field("", max_length=100)
    category: str = Field("Outros", max_length=60)
    is_active: bool = True
    is_liability: bool = False
    is_real_estate: bool = False
    is_liquid: bool = False
    currency: str = Field("BRL", max_length=6)
    notes: str = Field("", max_length=1000)
    display_order: int = Field(100, ge=0, le=10000)


class AccountUpdate(BaseModel):
    institution: str | None = Field(None, min_length=1, max_length=100)
    account_type: str | None = Field(None, max_length=100)
    category: str | None = Field(None, max_length=60)
    is_active: bool | None = None
    is_liability: bool | None = None
    is_real_estate: bool | None = None
    is_liquid: bool | None = None
    notes: str | None = Field(None, max_length=1000)
    display_order: int | None = Field(None, ge=0, le=10000)


class AccountDoc(BaseModel):
    id: str
    institution: str
    account_type: str = ""
    label: str
    category: str = "Outros"
    is_active: bool = True
    is_liability: bool = False
    is_real_estate: bool = False
    is_liquid: bool = False
    currency: str = "BRL"
    notes: str = ""
    display_order: int = 100
    created_at: str
    updated_at: str


class BalanceEntry(BaseModel):
    account_id: str = Field(..., min_length=1, max_length=120)
    value: float
    note: str = Field("", max_length=500)

    @field_validator("value")
    @classmethod
    def validate_value(cls, v: float) -> float:
        _ensure_finite(v)
        return v


class MonthlySnapshotUpsert(BaseModel):
    month: str = Field(..., description="YYYY-MM format")
    reference_date: str | None = Field(None, max_length=20)
    entries: dict[str, float] = Field(
        default_factory=dict,
        description="Map of account_id -> balance value in BRL",
    )
    notes: str = Field("", max_length=1000)
    source: str = Field("manual", max_length=60)

    @field_validator("month")
    @classmethod
    def validate_month(cls, v: str) -> str:
        if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", v):
            raise ValueError("Mês deve estar no formato YYYY-MM (ex: 2026-12)")
        return v

    @field_validator("entries")
    @classmethod
    def validate_entries(cls, v: dict[str, float]) -> dict[str, float]:
        if len(v) > MAX_SNAPSHOT_ENTRIES:
            raise ValueError(f"Um mês pode conter no máximo {MAX_SNAPSHOT_ENTRIES} contas.")
        for k, val in v.items():
            if not k or not _ACCOUNT_ID_RE.fullmatch(k):
                raise ValueError("Identificador de conta inválido em entries.")
            _ensure_finite(val)
        return v


class SingleBalancePatch(BaseModel):
    account_id: str = Field(..., min_length=1, max_length=120, pattern=ACCOUNT_ID_PATTERN)
    value: float | None = Field(
        None, description="New balance value; pass null to remove entry from this month"
    )

    @field_validator("value")
    @classmethod
    def validate_value(cls, v: float | None) -> float | None:
        return _ensure_finite(v)


class YearlyRecordUpsert(BaseModel):
    year: int = Field(..., ge=1990, le=2100)
    capital: float
    assets: float | None = None
    liabilities: float | None = None
    adjustment: float = 0.0
    notes: str = Field("", max_length=1000)

    @field_validator("capital", "assets", "liabilities", "adjustment")
    @classmethod
    def validate_numbers(cls, v: float | None) -> float | None:
        return _ensure_finite(v)


class GoogleAuthRequest(BaseModel):
    credential: str = Field(..., min_length=10)


class DevLoginRequest(BaseModel):
    email: str | None = None
    name: str | None = None


class UserInfo(BaseModel):
    id: str = ""
    email: str
    name: str
    picture: str = ""
    auth_provider: Literal["google", "dev"] = "google"
    workspace_id: str = ""
    session_version: int = 1


class WorkspaceUpdate(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=100)
    birth_year: int | None = Field(None, ge=1900, le=2025)
    clear_birth_year: bool = False
    currency: str | None = Field(None, min_length=3, max_length=6)
    hide_monetary_values: bool | None = None


class AnalyticsRunRecord(BaseModel):
    run_id: str
    trigger_event: str
    triggered_by: str
    target_ref: str = ""
    executed_at: str
    duration_ms: float
    months_processed: int
    accounts_processed: int
    yearly_records_processed: int
    status: str = "success"


class ApiStatusResponse(BaseModel):
    ok: bool = True
    message: str = ""
    analytics_run: dict[str, Any] | None = None
