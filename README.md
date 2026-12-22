# Capital — Gestão Patrimonial (Eleonor & Vinicius)

Aplicação web em **Python (FastAPI)** com banco de dados **NoSQL compatível com Google Cloud Firestore** e **rotinas analíticas pós-gravação** para substituir a planilha `EleonorVinicius-Capital`.

## Arquitetura

```mermaid
flowchart TB
    subgraph ClientEdge["Cliente & Borda (HTTPS / DNS)"]
        Browser["Navegador do Usuário (SPA Vanilla JS + SVG + Cookie __session)"]
        Edge["DNS + Cloud Run Domain Mapping (capital.eleonorvinicius.com -> ghs.googlehosted.com)"]
    end

    subgraph CloudRun["Google Cloud Run — us-east1 (capital-web • Python 3.12 + FastAPI)"]
        MW["Middleware de Segurança & Telemetria (main.py • Rate Limit, CSRF, CSP/HSTS, Trace, JSON Logs)"]
        SPA["Frontend Estático (/, /static, /privacy, /terms)"]
        API["API REST Routers (/api/auth, workspace, accounts, snapshots, yearly, analytics, import_export, health)"]
        AuthSvc["AuthService (RS256 JWKS + Cookie HMAC)"]
        DomainSvc["Serviços de Domínio (WorkspaceService, PortfolioService, SpreadsheetImporter)"]
        Analytics["AnalyticsEngine (Recomputação Pós-Escrita -> 6 views)"]
    end

    subgraph DataLayer["Camada de Dados (NoSQL • DocumentStore)"]
        Firestore["Google Cloud Firestore (default) — southamerica-east1 (Free Tier • Delete Protection)"]
        LocalDB["LocalDocumentStore (Dev / Testes — JSON atômico)"]
    end

    subgraph GCPServices["Identidade, Segredos & Observabilidade (GCP)"]
        OAuth["Google Identity Services (OAuth 2.0 + JWKS RS256)"]
        Secrets["Secret Manager (capital-session-secret -> SESSION_SECRET)"]
        Logging["Cloud Logging & Error Reporting (jsonPayload.event + trace)"]
        Uptime["Cloud Monitoring Uptime Check (GET /api/health a cada 5 min • 3 regiões)"]
        Alert["Alert Policy -> E-mail (falha em >= 2 regiões por 5 min)"]
    end

    Browser -- "HTTPS" --> Edge
    Browser -. "ID Token (GIS)" .-> OAuth
    Edge -- "X-Cloud-Trace-Context" --> MW
    MW -- "/, /static" --> SPA
    MW -- "/api/*" --> API
    API --> AuthSvc
    API --> DomainSvc
    API --> Analytics
    DomainSvc -- "recompute()" --> Analytics
    AuthSvc -. "Valida JWKS" .-> OAuth
    AuthSvc -. "SESSION_SECRET" .-> Secrets
    DomainSvc -- "CRUD / gRPC" --> Firestore
    Analytics -- "batch_set views" --> Firestore
    DomainSvc -. "Dev / Testes" .-> LocalDB
    MW -- "stdout JSON" --> Logging
    Uptime -. "HTTPS + SSL + $.status" .-> Edge
    Uptime --> Alert
```

- **Backend (`backend/`)**: Serviços REST em Python 3.12 + FastAPI + Pydantic v2 no **Cloud Run (`us-east1`)** com **Domain Mapping nativo** (`capital.eleonorvinicius.com`, SSL gerenciado pelo Google).
- **Banco de Dados NoSQL (`backend/db/`)**:
  - `FirestoreStore`: adaptador nativo para **Google Cloud Firestore** `(default)` em `southamerica-east1` (projeto `annular-haven-371112`, Free Tier) e Firestore Emulator.
  - `LocalDocumentStore`: banco de documentos JSON atômico com paridade 1:1 de coleções/documentos (`accounts`, `monthly_snapshots`, `yearly_history`, `analytics`) para desenvolvimento local sem configuração prévia.
- **Rotinas Analíticas Pós-Gravação (`backend/services/analytics_engine.py`)**:
  - Toda criação, edição ou exclusão de conta/saldo mensal/importação dispara automaticamente `AnalyticsEngine.recompute(...)`.
  - Os resultados (KPIs, série mensal com médias móveis, série anual 2010+, alocação por categoria/instituição, estatísticas de volatilidade/CAGR/projeções e log de execuções) são materializados na coleção NoSQL `analytics`, garantindo leituras instantâneas.
- **Autenticação Google (`backend/services/auth_service.py`)**:
  - Login via **Google Identity Services (OAuth 2.0 ID Token)** com validação criptográfica RS256 contra o JWKS oficial do Google (`https://www.googleapis.com/oauth2/v3/certs`).
  - Suporte a modo multiusuário isolado por `workspace` (`ACCESS_MODE=open` ou `allowlist`) e cookie de sessão assinado (`__session`, `HttpOnly`, `Secure`, `SameSite=Lax`) com chave no **Secret Manager** (`capital-session-secret`).
- **Observabilidade (`backend/logging_config.py`)**:
  - Logs estruturados em JSON no `stdout` compatíveis com **Cloud Logging** e **Error Reporting** (`jsonPayload.event`, `duration_ms`, correlação automática via `X-Cloud-Trace-Context`), sem gravar valores financeiros, tokens ou e-mails em claro.
  - **Cloud Monitoring Uptime Check** em `GET /api/health` a cada 5 min a partir de 3 regiões, com alerta automático por e-mail em caso de indisponibilidade.
- **Carga de Dados da Planilha (`backend/services/spreadsheet_importer.py` + `scripts/seed_from_xlsx.py`)**:
  - Parser `.xlsx` em Python puro (sem dependências externas) que importa `capital-monthly` (2022–2026), `capital-monthly-2020`, `capital-monthly-2021` e `capital-yearly` (2010–2025), normalizando nomes de instituições e preservando continuidade entre anos.
- **Frontend (`frontend/`)**: HTML5, Vanilla CSS e ES Modules com gráficos SVG interativos (sem dependências de build/CDN).

## Executar Localmente

```bash
# 1. (Opcional) Importar dados da planilha exportada como .xlsx
python3 scripts/seed_from_xlsx.py /caminho/para/EleonorVinicius-Capital.xlsx --replace

# 2. Subir a aplicação
uvicorn backend.main:app --host 0.0.0.0 --port 8080 --reload
```

### Rodando com o Emulador do Google Cloud Firestore (Docker Compose)

```bash
docker compose up --build
```

## Configurar Login com Conta Google (Produção)

1. No Google Cloud Console do projeto **`annular-haven-371112`**, acesse **APIs e Serviços → Credenciais → Criar credenciais → ID do cliente OAuth (Aplicativo da Web)**.
2. Adicione sua URL em **Origens JavaScript autorizadas** (ex.: `http://localhost:8080` e a URL do Cloud Run).
3. Configure as variáveis de ambiente:
   ```bash
   GOOGLE_CLIENT_ID="seu-client-id.apps.googleusercontent.com"
   ALLOWED_EMAILS="viniciusmayer@gmail.com,outro-email@gmail.com"
   DEV_AUTH_BYPASS=false
   COOKIE_SECURE=true
   ```

## Deploy no Google Cloud Run (`annular-haven-371112`)

```bash
gcloud run deploy capital-web \
  --project annular-haven-371112 \
  --source . \
  --region us-east1 \
  --allow-unauthenticated \
  --set-env-vars "GCP_PROJECT=annular-haven-371112,DB_BACKEND=firestore,DEV_AUTH_BYPASS=false,COOKIE_SECURE=true,ALLOWED_EMAILS=viniciusmayer@gmail.com,GOOGLE_CLIENT_ID=<SEU_CLIENT_ID>,SESSION_SECRET=<SEGREDO_ALEATORIO>"
```

## Testes Automatizados

```bash
python3 -m unittest discover -s tests -v
```