"""Seed a realistic, fictional demonstration user workspace for Capital.

Creates/updates the demo workspace owned by ``eleonorvinicius@gmail.com``
(marked with ``is_demo=True``) containing:
  - 10 accounts (7 active + 3 inactive with real historical balances)
  - 24 monthly balance snapshots (2025-01 through 2026-12)
  - 12 annual history records (2015 through 2026)
  - Full post-write AnalyticsEngine materialization

Usage:
    python scripts/seed_demo_user.py --backend firestore --project annular-haven-371112
    python scripts/seed_demo_user.py --backend local
"""

from __future__ import annotations

import argparse
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from backend.config import Settings
from backend.db import create_document_store
from backend.db.base import DocumentStore
from backend.services.analytics_engine import (
    AnalyticsEngine,
    COL_ACCOUNTS,
    COL_ANALYTICS,
    COL_SNAPSHOTS,
    COL_YEARLY,
)
from backend.services.portfolio_service import build_account_label, slugify_account_id
from backend.services.workspace_service import (
    COL_WORKSPACES,
    WorkspaceService,
)


DEFAULT_DEMO_EMAIL = "eleonorvinicius@gmail.com"
DEFAULT_DEMO_WORKSPACE_ID = "ws_demo_capital"
DEFAULT_DEMO_BIRTH_YEAR = 1989


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _build_demo_accounts(now: str) -> list[dict[str, Any]]:
    """Return 10 demo accounts: 7 active and 3 inactive."""
    specs = [
        # 7 Active accounts
        {
            "institution": "Nubank",
            "account_type": "Conta & Caixinhas",
            "category": "Caixa & Liquidez",
            "is_active": True,
            "is_liquid": True,
            "is_real_estate": False,
            "is_liability": False,
            "display_order": 10,
            "notes": "Reserva de emergência e liquidez diária (dados fictícios).",
        },
        {
            "institution": "Tesouro Direto",
            "account_type": "IPCA+ & Selic",
            "category": "Renda Fixa & Tesouro",
            "is_active": True,
            "is_liquid": False,
            "is_real_estate": False,
            "is_liability": False,
            "display_order": 20,
            "notes": "Títulos públicos de médio e longo prazo.",
        },
        {
            "institution": "BTG Pactual",
            "account_type": "CDB & LCI",
            "category": "Renda Fixa & Tesouro",
            "is_active": True,
            "is_liquid": False,
            "is_real_estate": False,
            "is_liability": False,
            "display_order": 30,
            "notes": "Renda fixa bancária pós e prefixada.",
        },
        {
            "institution": "XP Investimentos",
            "account_type": "Ações & FIIs",
            "category": "Renda Variável",
            "is_active": True,
            "is_liquid": False,
            "is_real_estate": False,
            "is_liability": False,
            "display_order": 40,
            "notes": "Carteira diversificada de ações e fundos imobiliários.",
        },
        {
            "institution": "Avenue",
            "account_type": "ETFs Internacionais",
            "category": "Renda Variável",
            "is_active": True,
            "is_liquid": False,
            "is_real_estate": False,
            "is_liability": False,
            "display_order": 50,
            "notes": "Exposição global em dólar (convertido em BRL).",
        },
        {
            "institution": "Icatu",
            "account_type": "Previdência Privada",
            "category": "Previdência",
            "is_active": True,
            "is_liquid": False,
            "is_real_estate": False,
            "is_liability": False,
            "display_order": 60,
            "notes": "Plano PGBL de longo prazo.",
        },
        {
            "institution": "Imóvel",
            "account_type": "Apartamento Residencial",
            "category": "Imóveis",
            "is_active": True,
            "is_liquid": False,
            "is_real_estate": True,
            "is_liability": False,
            "display_order": 70,
            "notes": "Estimativa patrimonial conservadora (imóvel fictício).",
        },
        # 3 Inactive accounts (used earlier in the 24-month history, then closed/paid off)
        {
            "institution": "Itaú",
            "account_type": "Poupança Antiga",
            "category": "Caixa & Liquidez",
            "is_active": False,
            "is_liquid": True,
            "is_real_estate": False,
            "is_liability": False,
            "display_order": 80,
            "notes": "Conta encerrada após migração para Tesouro e CDB.",
        },
        {
            "institution": "Mercado Bitcoin",
            "account_type": "Cripto",
            "category": "Cripto & Moedas",
            "is_active": False,
            "is_liquid": False,
            "is_real_estate": False,
            "is_liability": False,
            "display_order": 90,
            "notes": "Posição encerrada e realocada em ETFs.",
        },
        {
            "institution": "Financiamento",
            "account_type": "Parcelas Veículo",
            "category": "Passivos & Dívidas",
            "is_active": False,
            "is_liquid": False,
            "is_real_estate": False,
            "is_liability": True,
            "display_order": 100,
            "notes": "Financiamento quitado em maio/2026.",
        },
    ]

    docs: list[dict[str, Any]] = []
    for spec in specs:
        acct_id = slugify_account_id(spec["institution"], spec["account_type"])
        docs.append(
            {
                "id": acct_id,
                "institution": spec["institution"],
                "account_type": spec["account_type"],
                "label": build_account_label(spec["institution"], spec["account_type"]),
                "category": spec["category"],
                "is_active": spec["is_active"],
                "is_liability": spec["is_liability"],
                "is_real_estate": spec["is_real_estate"],
                "is_liquid": spec["is_liquid"],
                "currency": "BRL",
                "notes": spec["notes"],
                "display_order": spec["display_order"],
                "created_at": now,
                "updated_at": now,
            }
        )
    return docs


def _last_24_months(end_year: int = 2026, end_month: int = 12) -> list[str]:
    total_end = end_year * 12 + (end_month - 1)
    months: list[str] = []
    for idx in range(total_end - 23, total_end + 1):
        y, m0 = divmod(idx, 12)
        months.append(f"{y:04d}-{m0 + 1:02d}")
    return months


def _build_demo_monthly_snapshots(
    accounts: list[dict[str, Any]],
    now: str,
    end_year: int = 2026,
    end_month: int = 12,
) -> list[dict[str, Any]]:
    """Build 24 realistic monthly snapshots with organic gains, pullbacks & account lifecycles."""
    id_by_inst = {a["institution"]: a["id"] for a in accounts}
    months = _last_24_months(end_year=end_year, end_month=end_month)

    # Monthly market return factors for variable-income assets (includes realistic pullbacks)
    rv_factors = [
        1.018, 0.986, 1.024, 1.012, 0.915, 1.036,
        1.015, 0.992, 1.021, 0.905, 1.038, 1.019,
        1.014, 1.022, 0.968, 1.027, 1.019, 1.011,
        0.922, 1.032, 1.016, 1.021, 0.994, 1.024,
    ]
    intl_factors = [
        1.015, 1.008, 0.991, 1.022, 0.945, 1.024,
        1.025, 0.988, 1.014, 0.940, 1.031, 1.017,
        1.021, 1.011, 0.978, 1.024, 1.016, 1.013,
        0.950, 1.026, 1.018, 1.015, 1.007, 1.020,
    ]
    # Occasional realistic cash outflows (travel, taxes, home maintenance) on pullback months
    extra_cash_outflow = {
        4: 6800.0,   # viagem / despesas sazonais
        9: 7500.0,   # manutenção e ajuste de mercado
        18: 8200.0,  # viagem e despesas extraordinárias
    }
    crypto_factors = [
        1.06, 0.92, 1.08, 1.04, 0.89, 1.09,
        1.03, 0.95, 1.07, 0.91, 1.11, 1.04,
        1.05, 1.03,
    ]

    month_notes = {
        0: "Início da série demonstrativa (dados fictícios).",
        4: "Correção pontual em renda variável no mês.",
        8: "Encerramento da poupança antiga e realocação em Tesouro/CDB.",
        9: "Volatilidade em ações e rebalanceamento da carteira.",
        11: "Aporte extra de 13º salário e fechamento do ano.",
        14: "Resgate total de cripto com realocação em ETFs internacionais.",
        16: "Quitação final do financiamento do veículo.",
        18: "Ajuste moderado de mercado na renda variável.",
        23: "Fechamento anual com aporte de fim de ano.",
    }

    # Initial balances at month 0 (2025-01)
    nubank = 32400.0
    tesouro = 112000.0
    btg = 68500.0
    xp = 89000.0
    avenue = 44500.0
    icatu = 56200.0
    imovel = 315000.0
    itau_poup = 18600.0
    crypto = 11800.0
    debt = -36000.0

    snapshots: list[dict[str, Any]] = []

    for i, ym in enumerate(months):
        if i > 0:
            # Steady monthly yields & realistic contributions
            bonus = 4500.0 if ym.endswith("-12") else 0.0
            outflow = extra_cash_outflow.get(i, 0.0)
            nubank = max(5000.0, nubank * 1.0085 + 900.0 + (bonus * 0.25) - outflow)
            tesouro = tesouro * 1.0095 + 1650.0 + (bonus * 0.35)
            btg = btg * 1.0092 + 1200.0 + (bonus * 0.20)
            xp = xp * rv_factors[i] + 1400.0 + (bonus * 0.20)
            avenue = avenue * intl_factors[i] + 1100.0
            icatu = icatu * 1.0088 + 950.0
            # Modest semiannual real estate appraisal update
            if i in (6, 12, 18, 23):
                imovel += 3500.0

            # Inactive account #1: Itaú Poupança active months 0..7, migrated at month 8
            if i < 8:
                itau_poup = itau_poup * 1.0052
            elif i == 8:
                tesouro += itau_poup * 0.6
                btg += itau_poup * 0.4
                itau_poup = 0.0

            # Inactive account #2: Mercado Bitcoin active months 0..13, redeemed at month 14
            if i < 14:
                crypto = crypto * crypto_factors[i]
            elif i == 14:
                avenue += crypto
                crypto = 0.0

            # Inactive account #3: Vehicle loan paid down months 0..15, paid off at month 16
            if i < 16:
                debt = min(0.0, debt + 2250.0)
            elif i == 16:
                debt = 0.0

        entries: dict[str, float] = {
            id_by_inst["Nubank"]: round(nubank, 2),
            id_by_inst["Tesouro Direto"]: round(tesouro, 2),
            id_by_inst["BTG Pactual"]: round(btg, 2),
            id_by_inst["XP Investimentos"]: round(xp, 2),
            id_by_inst["Avenue"]: round(avenue, 2),
            id_by_inst["Icatu"]: round(icatu, 2),
            id_by_inst["Imóvel"]: round(imovel, 2),
        }
        if i < 8 and itau_poup > 0:
            entries[id_by_inst["Itaú"]] = round(itau_poup, 2)
        if i < 14 and crypto > 0:
            entries[id_by_inst["Mercado Bitcoin"]] = round(crypto, 2)
        if i < 16 and debt < 0:
            entries[id_by_inst["Financiamento"]] = round(debt, 2)

        total = round(sum(entries.values()), 2)
        snapshots.append(
            {
                "id": ym,
                "month": ym,
                "reference_date": f"{ym}-01",
                "entries": entries,
                "total": total,
                "notes": month_notes.get(i, ""),
                "source": "demo_seed",
                "created_at": now,
                "updated_at": now,
                "updated_by": "system",
            }
        )

    return snapshots


def _build_demo_yearly_records(
    latest_snapshot: dict[str, Any],
    now: str,
    end_year: int = 2026,
) -> list[dict[str, Any]]:
    """Build 12 annual history records (2015..2026) aligned with the latest monthly snapshot."""
    latest_entries = latest_snapshot.get("entries", {})
    latest_assets = round(sum(v for v in latest_entries.values() if v > 0), 2)
    latest_liab = round(sum(v for v in latest_entries.values() if v < 0), 2)
    latest_capital = round(float(latest_snapshot["total"]), 2)

    # 11 historical years prior to end_year, plus end_year matching latest_snapshot
    historical = [
        (end_year - 11, 52400.0, 52400.0, 0.0, "Início da formação da reserva financeira."),
        (end_year - 10, 74800.0, 74800.0, 0.0, "Primeiros aportes consistentes em renda fixa."),
        (end_year - 9, 108500.0, 108500.0, 0.0, "Superação do marco inicial de R$ 100 mil."),
        (end_year - 8, 146200.0, 146200.0, 0.0, "Início da diversificação em renda variável."),
        (end_year - 7, 198400.0, 210400.0, -12000.0, "Aportes em ações, FIIs e previdência privada."),
        (end_year - 6, 241900.0, 249900.0, -8000.0, "Ano volátil com forte disciplina de aportes."),
        (end_year - 5, 326500.0, 326500.0, 0.0, "Entrada e aquisição do imóvel residencial."),
        (end_year - 4, 312800.0, 324800.0, -12000.0, "Ano de correção em renda variável."),
        (end_year - 3, 448600.0, 466600.0, -18000.0, "Recuperação forte e início da carteira internacional."),
        (end_year - 2, 594200.0, 632200.0, -38000.0, "Crescimento em renda fixa/variável + financiamento veículo."),
        (end_year - 1, 742500.0, 756000.0, -13500.0, "Avanço consistente e redução acelerada do passivo."),
        (
            end_year,
            latest_capital,
            latest_assets,
            latest_liab,
            "Quitação do financiamento e fechamento consolidado (dados fictícios).",
        ),
    ]

    docs: list[dict[str, Any]] = []
    for year, capital, assets, liabilities, notes in historical:
        docs.append(
            {
                "id": str(year),
                "year": year,
                "capital": round(capital, 2),
                "assets": round(assets, 2),
                "liabilities": round(liabilities, 2),
                "adjustment": 0.0,
                "notes": notes,
                "source": "demo_seed",
                "created_at": now,
                "updated_at": now,
                "updated_by": "system",
            }
        )
    return docs


def seed_demo_workspace(
    root_store: DocumentStore,
    *,
    email: str = DEFAULT_DEMO_EMAIL,
    workspace_id: str = DEFAULT_DEMO_WORKSPACE_ID,
    birth_year: int = DEFAULT_DEMO_BIRTH_YEAR,
    end_year: int = 2026,
    end_month: int = 12,
    replace_existing: bool = True,
) -> dict[str, Any]:
    """Create or replace a demo user workspace with 10 accounts, 24 months, and 12 years."""
    normalized_email = email.strip().lower()
    now = _utc_now_iso()

    ws_service = WorkspaceService(root_store)
    existing_ws = ws_service._find_workspace_by_owner_email(normalized_email)
    target_ws_id = existing_ws["id"] if existing_ws else workspace_id

    ws_doc = {
        "id": target_ws_id,
        "name": "Portfólio Demo",
        "owner_user_id": existing_ws.get("owner_user_id", "") if existing_ws else "",
        "owner_email": normalized_email,
        "birth_year": birth_year,
        "currency": "BRL",
        "hide_monetary_values": bool(existing_ws.get("hide_monetary_values", False))
        if existing_ws
        else False,
        "is_demo": True,
        "members": {
            normalized_email: {
                "role": "owner",
                "added_at": existing_ws.get("created_at", now) if existing_ws else now,
            }
        },
        "created_at": existing_ws.get("created_at", now) if existing_ws else now,
        "updated_at": now,
    }
    root_store.set_doc(COL_WORKSPACES, target_ws_id, ws_doc)
    ws_service._set_owner_index(normalized_email, target_ws_id)

    scoped = root_store.for_workspace(target_ws_id)
    if replace_existing:
        for col in (COL_ACCOUNTS, COL_SNAPSHOTS, COL_YEARLY, COL_ANALYTICS):
            scoped.clear_collection(col)

    accounts = _build_demo_accounts(now)
    snapshots = _build_demo_monthly_snapshots(
        accounts, now, end_year=end_year, end_month=end_month
    )
    yearly = _build_demo_yearly_records(snapshots[-1], now, end_year=end_year)

    scoped.batch_set(COL_ACCOUNTS, {a["id"]: a for a in accounts})
    scoped.batch_set(COL_SNAPSHOTS, {s["id"]: s for s in snapshots})
    scoped.batch_set(COL_YEARLY, {y["id"]: y for y in yearly})

    analytics_run = AnalyticsEngine(scoped, birth_year=birth_year).recompute(
        trigger_event="demo_seed",
        triggered_by="system",
        target_ref=target_ws_id,
    )

    active_count = sum(1 for a in accounts if a["is_active"])
    inactive_count = len(accounts) - active_count
    return {
        "email": normalized_email,
        "workspace_id": target_ws_id,
        "is_demo": True,
        "accounts_total": len(accounts),
        "accounts_active": active_count,
        "accounts_inactive": inactive_count,
        "months_seeded": len(snapshots),
        "first_month": snapshots[0]["month"],
        "latest_month": snapshots[-1]["month"],
        "latest_net_worth": snapshots[-1]["total"],
        "years_seeded": len(yearly),
        "first_year": yearly[0]["year"],
        "latest_year": yearly[-1]["year"],
        "analytics_run": analytics_run,
    }


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Cria/atualiza o usuário e portfólio de demonstração do Capital."
    )
    parser.add_argument(
        "--email",
        default=DEFAULT_DEMO_EMAIL,
        help=f"E-mail do usuário demo (padrão: {DEFAULT_DEMO_EMAIL})",
    )
    parser.add_argument(
        "--backend",
        choices=["auto", "firestore", "local"],
        default="auto",
        help="Backend de persistência alvo (padrão: auto)",
    )
    parser.add_argument(
        "--project",
        default="annular-haven-371112",
        help="Projeto GCP alvo quando --backend=firestore",
    )
    parser.add_argument(
        "--no-replace",
        action="store_true",
        help="Não limpar dados antigos antes de gravar",
    )
    args = parser.parse_args()

    cfg = Settings(db_backend=args.backend, gcp_project=args.project)
    store = create_document_store(cfg)
    summary = seed_demo_workspace(
        store,
        email=args.email,
        replace_existing=not args.no_replace,
    )

    print("Carga de demonstração concluída com sucesso!")
    print(f"  E-mail        : {summary['email']}")
    print(f"  Workspace ID  : {summary['workspace_id']} (is_demo={summary['is_demo']})")
    print(
        f"  Contas        : {summary['accounts_total']} "
        f"({summary['accounts_active']} ativas, {summary['accounts_inactive']} inativas)"
    )
    print(
        f"  Meses         : {summary['months_seeded']} "
        f"({summary['first_month']} -> {summary['latest_month']}, "
        f"patrimônio final R$ {summary['latest_net_worth']:,.2f})"
    )
    print(
        f"  Anos          : {summary['years_seeded']} "
        f"({summary['first_year']} -> {summary['latest_year']})"
    )
    print(f"  Analytics     : {summary['analytics_run']['duration_ms']} ms")


if __name__ == "__main__":
    main()
