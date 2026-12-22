/**
 * Main Application Controller:
 * - Google Identity Services (GIS) & Local Dev Authentication
 * - Navigation structure: Início | Mensal (Lançamentos / Analítico) | Anual (Lançamentos / Analítico)
 *   + Pipeline/Import utility view via topbar status pill
 * - Reusable Modals, Toasts & live Analytics Pipeline indicator
 */

import { api } from './api.js';
import { escapeHtml, formatMonth, isMonetaryHidden, setHideMonetaryValues } from './format.js';
import { renderHomeView } from './views/home.js';
import { renderMonthlyEntriesView } from './views/monthly_entries.js';
import { renderMonthlyAnalyticsView } from './views/monthly_analytics.js';
import { renderAnnualEntriesView } from './views/annual_entries.js';
import { renderAnnualAnalyticsView } from './views/annual_analytics.js';
import { renderSystemView } from './views/system.js';

const state = {
  authConfig: null,
  user: null,
  workspace: null,
  bundle: null,
  accountsData: null,
  route: 'home',
  routeParams: {},
};

const ROUTE_ALIASES = {
  overview: 'home',
  entry: 'monthly-entries',
  accounts: 'monthly-analytics',
  yearly: 'annual-analytics',
};

const VALID_ROUTES = [
  'home',
  'monthly-entries',
  'monthly-analytics',
  'annual-entries',
  'annual-analytics',
  'system',
];

function toast(message, type = 'success') {
  const container = document.getElementById('toast-container');
  const el = document.createElement('div');
  el.className = `toast toast-${type}`;
  el.textContent = message;
  container.appendChild(el);
  setTimeout(() => {
    el.style.opacity = '0';
    setTimeout(() => el.remove(), 220);
  }, 4200);
}

function showAuthError(msg) {
  const el = document.getElementById('auth-error');
  if (!msg) {
    el.classList.add('hidden');
    el.textContent = '';
  } else {
    el.textContent = msg;
    el.classList.remove('hidden');
  }
}

function setupGoogleSignIn(clientId) {
  const slot = document.getElementById('google-btn-slot');
  const note = document.getElementById('google-unconfigured-note');
  slot.innerHTML = '';

  if (!clientId) {
    note.classList.remove('hidden');
    return;
  }
  note.classList.add('hidden');

  const tryInit = (attempts = 0) => {
    if (window.google && window.google.accounts && window.google.accounts.id) {
      window.google.accounts.id.initialize({
        client_id: clientId,
        callback: async (response) => {
          showAuthError('');
          try {
            const res = await api.loginGoogle(response.credential);
            state.user = res.user;
            state.workspace = res.workspace || null;
            await enterApp();
          } catch (err) {
            showAuthError(err.message || 'Falha no login com Google.');
          }
        },
      });
      window.google.accounts.id.renderButton(slot, {
        theme: 'outline',
        size: 'large',
        width: 340,
        text: 'signin_with',
        shape: 'rectangular',
        locale: 'pt-BR',
      });
    } else if (attempts < 25) {
      setTimeout(() => tryInit(attempts + 1), 200);
    } else {
      slot.innerHTML =
        '<p class="auth-hint">Não foi possível carregar o script do Google Sign-In (verifique conexão com accounts.google.com).</p>';
    }
  };
  tryInit();
}

function showAuthScreen() {
  document.getElementById('app-shell').classList.add('hidden');
  document.getElementById('auth-screen').classList.remove('hidden');

  const cfg = state.authConfig || {};
  const gcpEl = document.getElementById('auth-gcp-project');
  if (gcpEl) gcpEl.textContent = cfg.gcp_project || 'annular-haven-371112';

  setupGoogleSignIn(cfg.google_client_id);

  const devBox = document.getElementById('dev-login-section');
  if (cfg.dev_auth_bypass) {
    devBox.classList.remove('hidden');
    document.getElementById('dev-login-email').textContent = cfg.default_dev_email || 'viniciusmayer@gmail.com';
  } else {
    devBox.classList.add('hidden');
  }
}

const EYE_OPEN_SVG = `<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7-10-7-10-7Z"/><circle cx="12" cy="12" r="3"/></svg>`;
const EYE_OFF_SVG = `<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M9.88 9.88a3 3 0 1 0 4.24 4.24"/><path d="M10.73 5.08A10.43 10.43 0 0 1 12 5c7 0 10 7 10 7a13.16 13.16 0 0 1-1.67 2.68"/><path d="M6.61 6.61A13.526 13.526 0 0 0 2 12s3 7 10 7a9.74 9.74 0 0 0 5.39-1.61"/><line x1="2" x2="22" y1="2" y2="22"/></svg>`;

function syncWorkspaceIndicators() {
  const ws = state.workspace || {};
  const isDemo = Boolean(ws.is_demo);
  const hideValues = Boolean(ws.hide_monetary_values);

  setHideMonetaryValues(hideValues);

  const demoBanner = document.getElementById('demo-banner');
  if (demoBanner) demoBanner.classList.toggle('hidden', !isDemo);
  const demoTag = document.getElementById('demo-topbar-tag');
  if (demoTag) demoTag.classList.toggle('hidden', !isDemo);

  const privBtn = document.getElementById('btn-toggle-privacy');
  const privIcon = document.getElementById('privacy-toggle-icon');
  const privLabel = document.getElementById('privacy-toggle-label');
  if (privBtn && privIcon && privLabel) {
    privBtn.classList.toggle('active', hideValues);
    privBtn.setAttribute('aria-pressed', hideValues ? 'true' : 'false');
    privIcon.innerHTML = hideValues ? EYE_OFF_SVG : EYE_OPEN_SVG;
    privLabel.textContent = hideValues ? 'R$ ocultos' : 'Ocultar R$';
    privBtn.title = hideValues
      ? 'Valores monetários ocultos (clique para exibir novamente)'
      : 'Ocultar valores monetários (modo apresentação)';
  }
}

async function toggleHideMonetaryValues(nextValue = null) {
  const target = nextValue === null ? !isMonetaryHidden() : Boolean(nextValue);
  const privBtn = document.getElementById('btn-toggle-privacy');
  if (privBtn) privBtn.disabled = true;
  try {
    const res = await api.updateWorkspace({ hide_monetary_values: target });
    state.workspace = res.workspace;
    syncWorkspaceIndicators();
    toast(
      target
        ? 'Valores monetários ocultos (percentuais e gráficos seguem visíveis).'
        : 'Valores monetários visíveis novamente.',
      'success'
    );
    await navigate(state.route, state.routeParams);
  } catch (err) {
    toast(err.message || 'Erro ao atualizar privacidade do portfólio.', 'error');
  } finally {
    if (privBtn) privBtn.disabled = false;
  }
}

function updateTopbarUser() {
  const u = state.user;
  if (!u) return;
  const wsName = (state.workspace && state.workspace.name) || 'Gestão Patrimonial';
  const wsEl = document.getElementById('brand-workspace-name');
  if (wsEl) wsEl.textContent = wsName;
  document.title = `${wsName} — Capital`;

  document.getElementById('user-name').textContent = u.name || u.email;
  document.getElementById('user-email').textContent = u.email;
  const avatar = document.getElementById('user-avatar');
  const initials = document.getElementById('user-initials');
  if (u.picture) {
    avatar.src = u.picture;
    avatar.classList.remove('hidden');
    initials.classList.add('hidden');
  } else {
    avatar.classList.add('hidden');
    initials.classList.remove('hidden');
    const parts = (u.name || u.email).split(/\s+/);
    initials.textContent = (parts[0][0] + (parts[1] ? parts[1][0] : '')).toUpperCase();
  }
  syncWorkspaceIndicators();
}

function updatePipelinePill() {
  const pillText = document.getElementById('pipeline-pill-text');
  const lastRun = state.bundle && state.bundle.pipeline_meta && state.bundle.pipeline_meta.last_run;
  if (lastRun) {
    const latestMonth = state.bundle.overview && state.bundle.overview.latest_month;
    pillText.textContent = `Análises: ${lastRun.duration_ms}ms • ${latestMonth ? formatMonth(latestMonth) : ''}`;
  } else {
    pillText.textContent = 'Análises prontas';
  }
}

async function refreshAll() {
  const [bundle, accountsData, wsData] = await Promise.all([
    api.getAnalyticsBundle(),
    api.listAccounts(true),
    api.getWorkspace(),
  ]);
  state.bundle = bundle;
  state.accountsData = accountsData;
  if (wsData && wsData.workspace) {
    state.workspace = wsData.workspace;
    updateTopbarUser();
  }
  updatePipelinePill();
}

function openWorkspaceSettingsModal(onSaved = null) {
  const ws = state.workspace || {};
  openModal(
    'Configurações do Portfólio',
    `
      <form id="workspace-modal-form">
        <div class="form-grid">
          <div class="form-full">
            <label class="field-label" for="ws-name">Nome do Portfólio *</label>
            <input type="text" id="ws-name" required maxlength="100" style="width:100%;" value="${escapeHtml(ws.name || '')}" placeholder="Ex: Meu Patrimônio, Família Silva" />
          </div>
          <div class="form-full">
            <label class="field-label" for="ws-birth-year">Ano de Nascimento (opcional)</label>
            <input type="number" id="ws-birth-year" min="1900" max="2025" style="width:100%;" value="${ws.birth_year ? escapeHtml(String(ws.birth_year)) : ''}" placeholder="Ex: 1990 (usado para calcular a coluna Idade na visão anual)" />
          </div>
          <div class="form-full privacy-setting-box">
            <label class="checkbox-row" style="font-weight:600;">
              <input type="checkbox" id="ws-hide-monetary" ${ws.hide_monetary_values ? 'checked' : ''} />
              Ocultar valores monetários (modo apresentação)
            </label>
            <p class="muted" style="margin:6px 0 0; font-size:12px;">
              Substitui valores em <code>R$</code> por <code>R$ •••••</code> nos lançamentos mensais, anuais, cards e gráficos, mantendo percentuais, datas e proporções visíveis.
            </p>
          </div>
        </div>
        <div class="modal-footer">
          <button type="button" class="btn btn-secondary" id="ws-cancel">Cancelar</button>
          <button type="submit" class="btn btn-primary">Salvar Configurações</button>
        </div>
      </form>
    `
  );

  document.getElementById('ws-cancel').addEventListener('click', closeModal);
  document.getElementById('workspace-modal-form').addEventListener('submit', async (e) => {
    e.preventDefault();
    const name = document.getElementById('ws-name').value.trim();
    const birthRaw = document.getElementById('ws-birth-year').value.trim();
    const hideMonetary = document.getElementById('ws-hide-monetary').checked;
    const payload = {
      name,
      birth_year: birthRaw ? parseInt(birthRaw, 10) : null,
      clear_birth_year: !birthRaw,
      hide_monetary_values: hideMonetary,
    };
    try {
      const res = await api.updateWorkspace(payload);
      state.workspace = res.workspace;
      updateTopbarUser();
      closeModal();
      toast('Configurações do portfólio atualizadas!', 'success');
      await refreshAll();
      if (onSaved) {
        await onSaved();
      } else {
        await navigate(state.route, state.routeParams);
      }
    } catch (err) {
      toast(err.message || 'Erro ao salvar configurações.', 'error');
    }
  });
}

function openModal(title, bodyHtml) {
  document.getElementById('modal-title').textContent = title;
  document.getElementById('modal-body').innerHTML = bodyHtml;
  document.getElementById('modal-backdrop').classList.remove('hidden');
}

function closeModal() {
  document.getElementById('modal-backdrop').classList.add('hidden');
}

function openAccountModal(existingAcct = null, onSaved = null) {
  const categories = (state.accountsData && state.accountsData.categories) || [
    'Imóveis',
    'Previdência',
    'Renda Variável',
    'Renda Fixa & Tesouro',
    'Caixa & Liquidez',
    'Benefícios',
    'Cripto & Moedas',
    'Passivos & Dívidas',
    'Outros',
  ];
  const isEdit = Boolean(existingAcct);
  openModal(
    isEdit ? `Editar Conta — ${existingAcct.label}` : 'Nova Conta',
    `
      <form id="account-modal-form">
        <div class="form-grid">
          <div>
            <label class="field-label" for="m-inst">Instituição *</label>
            <input type="text" id="m-inst" required style="width:100%;" value="${escapeHtml(existingAcct ? existingAcct.institution : '')}" placeholder="Ex: Nubank, BTG Pactual, Itaú" />
          </div>
          <div>
            <label class="field-label" for="m-type">Tipo / Subconta</label>
            <input type="text" id="m-type" style="width:100%;" value="${escapeHtml(existingAcct ? existingAcct.account_type : '')}" placeholder="Ex: Ações, Caixinhas, CC, FII" />
          </div>
          <div class="form-full">
            <label class="field-label" for="m-cat">Categoria</label>
            <select id="m-cat" style="width:100%;">
              ${categories
                .map(
                  (c) =>
                    `<option value="${escapeHtml(c)}" ${existingAcct && existingAcct.category === c ? 'selected' : ''}>${escapeHtml(c)}</option>`
                )
                .join('')}
            </select>
          </div>
          <div class="form-full" style="display:flex; flex-wrap:wrap; gap:16px;">
            <label class="checkbox-row">
              <input type="checkbox" id="m-active" ${!existingAcct || existingAcct.is_active ? 'checked' : ''} />
              Conta ativa
            </label>
            <label class="checkbox-row">
              <input type="checkbox" id="m-liquid" ${existingAcct && existingAcct.is_liquid ? 'checked' : ''} />
              Liquidez imediata
            </label>
            <label class="checkbox-row">
              <input type="checkbox" id="m-liability" ${existingAcct && existingAcct.is_liability ? 'checked' : ''} />
              Passivo / Dívida
            </label>
          </div>
          <div class="form-full">
            <label class="field-label" for="m-notes">Notas</label>
            <input type="text" id="m-notes" style="width:100%;" value="${escapeHtml(existingAcct ? existingAcct.notes : '')}" placeholder="Opcional" />
          </div>
        </div>
        <div class="modal-footer">
          <button type="button" class="btn btn-secondary" id="m-cancel">Cancelar</button>
          <button type="submit" class="btn btn-primary">${isEdit ? 'Salvar Alterações' : 'Criar Conta'}</button>
        </div>
      </form>
    `
  );

  document.getElementById('m-cancel').addEventListener('click', closeModal);
  document.getElementById('account-modal-form').addEventListener('submit', async (e) => {
    e.preventDefault();
    const payload = {
      institution: document.getElementById('m-inst').value.trim(),
      account_type: document.getElementById('m-type').value.trim(),
      category: document.getElementById('m-cat').value,
      is_active: document.getElementById('m-active').checked,
      is_liquid: document.getElementById('m-liquid').checked,
      is_liability: document.getElementById('m-liability').checked,
      notes: document.getElementById('m-notes').value.trim(),
    };
    try {
      if (isEdit) {
        await api.updateAccount(existingAcct.id, payload);
        toast('Conta atualizada e análises recalculadas.', 'success');
      } else {
        await api.createAccount(payload);
        toast('Conta criada com sucesso!', 'success');
      }
      closeModal();
      if (onSaved) await onSaved();
    } catch (err) {
      toast(err.message || 'Erro ao salvar conta.', 'error');
    }
  });
}

function closeAllDropdowns() {
  document.querySelectorAll('.nav-dropdown.open').forEach((dd) => {
    dd.classList.remove('open');
    const trigger = dd.querySelector('.nav-dropdown-trigger');
    if (trigger) trigger.setAttribute('aria-expanded', 'false');
  });
}

function syncNavActive(route) {
  document.getElementById('nav-home').classList.toggle('active', route === 'home');
  document.getElementById('nav-monthly').classList.toggle('active', route.startsWith('monthly-'));
  document.getElementById('nav-annual').classList.toggle('active', route.startsWith('annual-'));

  document.querySelectorAll('.nav-dropdown-item').forEach((item) => {
    item.classList.toggle('active', item.dataset.route === route);
  });
}

async function navigate(rawRoute, params = {}) {
  const route = ROUTE_ALIASES[rawRoute] || (VALID_ROUTES.includes(rawRoute) ? rawRoute : 'home');
  state.route = route;
  state.routeParams = params;
  window.history.replaceState(null, '', `#${route}`);
  window.scrollTo({ top: 0, behavior: 'instant' });
  closeAllDropdowns();
  syncNavActive(route);

  const main = document.getElementById('main-content');
  const ctx = {
    bundle: state.bundle,
    accountsData: state.accountsData,
    authConfig: state.authConfig,
    workspace: state.workspace,
    refreshAll,
    navigate,
    toast,
    openModal,
    closeModal,
    openAccountModal,
    openWorkspaceSettingsModal,
    toggleHideMonetaryValues,
    params,
  };

  if (route === 'home') {
    renderHomeView(main, ctx);
  } else if (route === 'monthly-entries') {
    await renderMonthlyEntriesView(main, ctx);
  } else if (route === 'monthly-analytics') {
    await renderMonthlyAnalyticsView(main, ctx);
  } else if (route === 'annual-entries') {
    renderAnnualEntriesView(main, ctx);
  } else if (route === 'annual-analytics') {
    renderAnnualAnalyticsView(main, ctx);
  } else if (route === 'system') {
    renderSystemView(main, ctx);
  } else {
    renderHomeView(main, ctx);
  }
}

async function enterApp() {
  document.getElementById('auth-screen').classList.add('hidden');
  document.getElementById('app-shell').classList.remove('hidden');
  updateTopbarUser();

  try {
    await refreshAll();
    const initialHash = (window.location.hash || '#home').replace('#', '');
    await navigate(initialHash || 'home');
  } catch (err) {
    if (err.status === 401) {
      state.user = null;
      showAuthScreen();
    } else {
      toast(err.message || 'Erro ao carregar dados.', 'error');
    }
  }
}

function bindGlobalEvents() {
  document.getElementById('nav-home').addEventListener('click', () => navigate('home'));

  document.querySelectorAll('.nav-dropdown').forEach((dd) => {
    const trigger = dd.querySelector('.nav-dropdown-trigger');
    trigger.addEventListener('click', (e) => {
      e.stopPropagation();
      const wasOpen = dd.classList.contains('open');
      closeAllDropdowns();
      if (!wasOpen) {
        dd.classList.add('open');
        trigger.setAttribute('aria-expanded', 'true');
      }
    });
  });

  document.querySelectorAll('.nav-dropdown-item').forEach((item) => {
    item.addEventListener('click', (e) => {
      e.stopPropagation();
      navigate(item.dataset.route);
    });
  });

  document.addEventListener('click', closeAllDropdowns);
  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape') {
      closeAllDropdowns();
      closeModal();
    }
  });

  document.getElementById('brand-home-link').addEventListener('click', (e) => {
    e.preventDefault();
    navigate('home');
  });

  document.getElementById('btn-pipeline-pill').addEventListener('click', () => navigate('system'));
  document.getElementById('btn-toggle-privacy').addEventListener('click', () =>
    toggleHideMonetaryValues()
  );
  document.getElementById('btn-workspace-settings').addEventListener('click', () =>
    openWorkspaceSettingsModal()
  );

  document.getElementById('btn-logout').addEventListener('click', async () => {
    await api.logout();
    state.user = null;
    state.workspace = null;
    setHideMonetaryValues(false);
    const demoBanner = document.getElementById('demo-banner');
    if (demoBanner) demoBanner.classList.add('hidden');
    const demoTag = document.getElementById('demo-topbar-tag');
    if (demoTag) demoTag.classList.add('hidden');
    document.title = 'Capital — Gestão Patrimonial';
    showAuthScreen();
    toast('Sessão encerrada.', 'success');
  });

  document.getElementById('btn-dev-login').addEventListener('click', async () => {
    showAuthError('');
    try {
      const email = state.authConfig && state.authConfig.default_dev_email;
      const res = await api.loginDev(email, null);
      state.user = res.user;
      state.workspace = res.workspace || null;
      await enterApp();
    } catch (err) {
      showAuthError(err.message || 'Erro no login local.');
    }
  });

  document.getElementById('modal-close').addEventListener('click', closeModal);
  document.getElementById('modal-backdrop').addEventListener('click', (e) => {
    if (e.target === e.currentTarget) closeModal();
  });
}

async function bootstrap() {
  bindGlobalEvents();
  try {
    state.authConfig = await api.getAuthConfig();
    if (state.authConfig.authenticated && state.authConfig.user) {
      state.user = state.authConfig.user;
      state.workspace = state.authConfig.workspace || null;
      await enterApp();
    } else {
      showAuthScreen();
    }
  } catch (err) {
    showAuthScreen();
    showAuthError('Não foi possível conectar ao servidor backend.');
  }
}

bootstrap();
