/**
 * Mensal → Lançamentos
 * Gestão completa dos lançamentos mensais:
 *   - Pesquisa com filtros (texto, ano, resultado positivo/negativo)
 *   - Inclusão de novo mês (com pré-preenchimento do mês anterior)
 *   - Edição completa de saldos por conta (suporta expressões como =1500+320,50)
 *   - Remoção de lançamentos mensais
 *   - Gestão de contas (criar/editar/arquivar)
 */

import { api } from '../api.js';
import {
  escapeHtml,
  formatBRL,
  formatMonth,
  formatPct,
  isMonetaryHidden,
  nextMonth,
  parseMoneyExpression,
} from '../format.js';

function monthlySubnavHtml(active) {
  return `
    <div class="section-subnav" role="tablist" aria-label="Seção Mensal">
      <button type="button" class="section-subnav-btn ${active === 'entries' ? 'active' : ''}" data-sub-route="monthly-entries">Lançamentos</button>
      <button type="button" class="section-subnav-btn ${active === 'analytics' ? 'active' : ''}" data-sub-route="monthly-analytics">Analítico</button>
    </div>
  `;
}

export async function renderMonthlyEntriesView(container, ctx) {
  const { bundle, accountsData, refreshAll, navigate, toast, openAccountModal, toggleHideMonetaryValues, params = {} } = ctx;
  const monthlySeries = [...((bundle.monthly_series && bundle.monthly_series.items) || [])].reverse();
  const latestMonth = monthlySeries[0] ? monthlySeries[0].month : '';

  // Mode: 'list' (search/filter/manage months) | 'editor' (add/edit month balances) | 'accounts' (manage accounts)
  let viewMode = params.editor ? 'editor' : params.manageAccounts ? 'accounts' : 'list';
  let editMonth = params.month || (params.newMonth ? nextMonth(latestMonth) : latestMonth || nextMonth(''));

  // List filters
  let filterSearch = '';
  let filterYear = 'ALL';
  let filterSign = 'ALL';

  function bindSubnav() {
    container.querySelectorAll('[data-sub-route]').forEach((btn) => {
      btn.addEventListener('click', () => navigate(btn.dataset.subRoute));
    });
  }

  async function render() {
    if (viewMode === 'editor') {
      await renderMonthEditor();
    } else if (viewMode === 'accounts') {
      renderAccountManager();
    } else {
      renderMonthList();
    }
  }

  function renderMonthList() {
    const years = Array.from(new Set(monthlySeries.map((m) => m.month.slice(0, 4)))).sort().reverse();
    const q = filterSearch.trim().toLowerCase();

    const filtered = monthlySeries.filter((m) => {
      if (filterYear !== 'ALL' && !m.month.startsWith(filterYear)) return false;
      if (filterSign === 'POS' && !(m.mom_diff !== null && m.mom_diff > 0)) return false;
      if (filterSign === 'NEG' && !(m.mom_diff !== null && m.mom_diff < 0)) return false;
      if (q) {
        const hay = `${m.month} ${formatMonth(m.month)} ${m.notes || ''} ${m.source || ''}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });

    container.innerHTML = `
      ${monthlySubnavHtml('entries')}
      <div class="page-header">
        <div>
          <h1 class="page-title">Mensal — Lançamentos</h1>
          <p class="page-subtitle">Pesquise, inclua, edite ou remova lançamentos mensais. Toda alteração dispara automaticamente as rotinas analíticas.</p>
        </div>
        <div class="header-actions">
          <button type="button" class="btn btn-secondary" id="btn-manage-accounts">Gerenciar Contas (${(accountsData.items || []).length})</button>
          <button type="button" class="btn btn-primary" id="btn-new-month-entry">+ Novo Lançamento Mensal</button>
        </div>
      </div>

      <section class="card">
        <div class="entry-toolbar">
          <div class="entry-filters">
            <input type="search" id="ml-search" value="${escapeHtml(filterSearch)}" placeholder="Pesquisar mês ou observação..." style="min-width:240px;" />
            <select id="ml-year" aria-label="Filtrar por ano">
              <option value="ALL">Todos os anos</option>
              ${years.map((y) => `<option value="${y}" ${y === filterYear ? 'selected' : ''}>${y}</option>`).join('')}
            </select>
            <select id="ml-sign" aria-label="Filtrar por variação">
              <option value="ALL" ${filterSign === 'ALL' ? 'selected' : ''}>Todas as variações</option>
              <option value="POS" ${filterSign === 'POS' ? 'selected' : ''}>Apenas meses positivos (+)</option>
              <option value="NEG" ${filterSign === 'NEG' ? 'selected' : ''}>Apenas meses negativos (-)</option>
            </select>
            ${
              filterSearch || filterYear !== 'ALL' || filterSign !== 'ALL'
                ? '<button type="button" class="btn btn-ghost btn-sm" id="ml-clear">Limpar filtros</button>'
                : ''
            }
          </div>
          <span class="muted" style="font-size:12.5px;">Exibindo <strong>${filtered.length}</strong> de ${monthlySeries.length} meses</span>
        </div>

        <div class="table-scroll">
          <table class="data-table">
            <thead>
              <tr>
                <th>Mês</th>
                <th class="num">Patrimônio Total</th>
                <th class="num">Sem Imóveis</th>
                <th class="num">Variação Mensal</th>
                <th class="num">Acum. Ano</th>
                <th class="num">Contas</th>
                <th>Observações</th>
                <th class="num">Ações</th>
              </tr>
            </thead>
            <tbody>
              ${
                filtered.length === 0
                  ? '<tr><td colspan="8" class="muted" style="text-align:center; padding:24px;">Nenhum lançamento mensal encontrado com os filtros atuais.</td></tr>'
                  : filtered
                      .map((m) => {
                        const cls = (m.mom_diff || 0) >= 0 ? 'positive' : 'negative';
                        const yCls = (m.ytd_diff || 0) >= 0 ? 'positive' : 'negative';
                        return `
                          <tr>
                            <td>
                              <strong>${formatMonth(m.month)}</strong>
                              <div class="muted" style="font-size:11px;">${m.month}</div>
                            </td>
                            <td class="num"><strong>${formatBRL(m.total)}</strong></td>
                            <td class="num muted">${formatBRL(m.financial_net_worth)}</td>
                            <td class="num ${cls}">
                              ${m.mom_diff !== null ? `${formatBRL(m.mom_diff, { signed: true })}<div style="font-size:11px;">${formatPct(m.mom_pct)}</div>` : '—'}
                            </td>
                            <td class="num ${yCls}">${m.ytd_diff !== null ? formatPct(m.ytd_pct) : '—'}</td>
                            <td class="num">${m.account_count}</td>
                            <td class="muted" style="max-width:220px; overflow:hidden; text-overflow:ellipsis; white-space:nowrap;" title="${escapeHtml(m.notes || '')}">
                              ${escapeHtml(m.notes || '—')}
                            </td>
                            <td class="num">
                              <button type="button" class="btn btn-secondary btn-sm" data-edit-m="${m.month}">Editar</button>
                              <button type="button" class="btn btn-danger btn-sm" data-del-m="${m.month}">Remover</button>
                            </td>
                          </tr>
                        `;
                      })
                      .join('')
              }
            </tbody>
          </table>
        </div>
      </section>
    `;

    bindSubnav();
    container.querySelector('#btn-new-month-entry').addEventListener('click', () => {
      editMonth = nextMonth(latestMonth);
      viewMode = 'editor';
      render();
    });
    container.querySelector('#btn-manage-accounts').addEventListener('click', () => {
      viewMode = 'accounts';
      render();
    });
    container.querySelector('#ml-search').addEventListener('input', (e) => {
      filterSearch = e.target.value;
      renderMonthList();
      const inp = container.querySelector('#ml-search');
      if (inp) { inp.focus(); inp.setSelectionRange(inp.value.length, inp.value.length); }
    });
    container.querySelector('#ml-year').addEventListener('change', (e) => {
      filterYear = e.target.value;
      renderMonthList();
    });
    container.querySelector('#ml-sign').addEventListener('change', (e) => {
      filterSign = e.target.value;
      renderMonthList();
    });
    const clearBtn = container.querySelector('#ml-clear');
    if (clearBtn) {
      clearBtn.addEventListener('click', () => {
        filterSearch = '';
        filterYear = 'ALL';
        filterSign = 'ALL';
        renderMonthList();
      });
    }
    container.querySelectorAll('[data-edit-m]').forEach((btn) => {
      btn.addEventListener('click', () => {
        editMonth = btn.dataset.editM;
        viewMode = 'editor';
        render();
      });
    });
    container.querySelectorAll('[data-del-m]').forEach((btn) => {
      btn.addEventListener('click', async () => {
        const m = btn.dataset.delM;
        if (!confirm(`Remover o lançamento mensal de ${formatMonth(m)}? As análises serão recalculadas.`)) return;
        try {
          const res = await api.deleteSnapshot(m);
          toast(`Lançamento de ${formatMonth(m)} removido (análises atualizadas em ${res.analytics_run.duration_ms} ms).`, 'success');
          await refreshAll();
          navigate('monthly-entries');
        } catch (err) {
          toast(err.message || 'Erro ao remover lançamento.', 'error');
        }
      });
    });
  }

  function renderAccountManager() {
    const accounts = accountsData.items || [];
    let q = '';
    let showInactive = true;

    const draw = () => {
      const filtered = accounts.filter((a) => {
        if (!showInactive && !a.is_active) return false;
        if (q && !`${a.label} ${a.institution} ${a.category}`.toLowerCase().includes(q.toLowerCase())) return false;
        return true;
      });

      container.innerHTML = `
        ${monthlySubnavHtml('entries')}
        <div class="page-header">
          <div>
            <h1 class="page-title">Mensal — Contas Cadastradas</h1>
            <p class="page-subtitle">Cadastre, edite, categorize ou arquive contas utilizadas nos lançamentos mensais.</p>
          </div>
          <div class="header-actions">
            <button type="button" class="btn btn-secondary" id="btn-back-to-months">← Voltar aos Lançamentos</button>
            <button type="button" class="btn btn-primary" id="btn-create-acct">+ Nova Conta</button>
          </div>
        </div>

        <section class="card">
          <div class="entry-toolbar">
            <div class="entry-filters">
              <input type="search" id="am-search" value="${escapeHtml(q)}" placeholder="Buscar conta ou instituição..." style="min-width:250px;" />
              <label class="checkbox-row">
                <input type="checkbox" id="am-inactive" ${showInactive ? 'checked' : ''} />
                Mostrar inativas
              </label>
            </div>
            <span class="muted" style="font-size:12.5px;">${filtered.length} contas</span>
          </div>

          <div class="table-scroll">
            <table class="data-table">
              <thead>
                <tr>
                  <th>Conta</th>
                  <th>Instituição</th>
                  <th>Categoria</th>
                  <th>Status</th>
                  <th class="num">Ações</th>
                </tr>
              </thead>
              <tbody>
                ${filtered
                  .map(
                    (a) => `
                  <tr>
                    <td><strong>${escapeHtml(a.label)}</strong></td>
                    <td>${escapeHtml(a.institution)}</td>
                    <td><span class="badge">${escapeHtml(a.category)}</span></td>
                    <td><span class="badge ${a.is_active ? 'badge-active' : 'badge-inactive'}">${a.is_active ? 'Ativa' : 'Inativa'}</span></td>
                    <td class="num">
                      <button type="button" class="btn btn-ghost btn-sm" data-edit-a="${escapeHtml(a.id)}">Editar</button>
                      <button type="button" class="btn btn-ghost btn-sm" data-toggle-a="${escapeHtml(a.id)}">${a.is_active ? 'Arquivar' : 'Ativar'}</button>
                    </td>
                  </tr>
                `
                  )
                  .join('')}
              </tbody>
            </table>
          </div>
        </section>
      `;

      bindSubnav();
      container.querySelector('#btn-back-to-months').addEventListener('click', () => {
        viewMode = 'list';
        render();
      });
      container.querySelector('#btn-create-acct').addEventListener('click', () => {
        openAccountModal(null, async () => {
          await refreshAll();
          navigate('monthly-entries', { manageAccounts: true });
        });
      });
      container.querySelector('#am-search').addEventListener('input', (e) => {
        q = e.target.value;
        draw();
        const inp = container.querySelector('#am-search');
        if (inp) { inp.focus(); inp.setSelectionRange(inp.value.length, inp.value.length); }
      });
      container.querySelector('#am-inactive').addEventListener('change', (e) => {
        showInactive = e.target.checked;
        draw();
      });
      container.querySelectorAll('[data-edit-a]').forEach((btn) => {
        btn.addEventListener('click', () => {
          const acct = accounts.find((x) => x.id === btn.dataset.editA);
          openAccountModal(acct, async () => {
            await refreshAll();
            navigate('monthly-entries', { manageAccounts: true });
          });
        });
      });
      container.querySelectorAll('[data-toggle-a]').forEach((btn) => {
        btn.addEventListener('click', async () => {
          const acct = accounts.find((x) => x.id === btn.dataset.toggleA);
          if (!acct) return;
          try {
            await api.updateAccount(acct.id, { is_active: !acct.is_active });
            toast(`Conta "${acct.label}" ${acct.is_active ? 'arquivada' : 'reativada'}.`, 'success');
            await refreshAll();
            navigate('monthly-entries', { manageAccounts: true });
          } catch (err) {
            toast(err.message || 'Erro ao atualizar conta.', 'error');
          }
        });
      });
    };
    draw();
  }

  async function renderMonthEditor() {
    const accounts = accountsData.items || [];
    const categories = accountsData.categories || [];
    let showInactive = false;
    let searchQuery = '';
    let filterCategory = 'ALL';
    let snapshotExists = false;
    let currentEntries = {};
    let prevEntries = {};
    let prevMonthLabel = null;
    let monthNotes = '';

    container.innerHTML = `
      ${monthlySubnavHtml('entries')}
      <div class="page-header">
        <div>
          <h1 class="page-title">Lançamento Mensal — Editor de Saldos</h1>
          <p class="page-subtitle">Atualize os saldos das contas. Aceita expressões como <code>1500+320,50</code> — ao salvar, as análises são recalculadas automaticamente.</p>
        </div>
        <div class="header-actions">
          <button type="button" class="btn btn-secondary" id="btn-editor-back">← Voltar à Lista</button>
          <input type="month" id="entry-month-picker" value="${escapeHtml(editMonth)}" aria-label="Selecionar mês" />
          <button type="button" class="btn btn-secondary" id="btn-entry-copy-prev" ${isMonetaryHidden() ? 'disabled' : ''}>Copiar Mês Anterior</button>
          <button type="button" class="btn btn-secondary" id="btn-entry-add-account">+ Nova Conta</button>
        </div>
      </div>

      ${
        isMonetaryHidden()
          ? `
        <div class="privacy-editor-notice" role="status">
          <span><strong>Valores monetários ocultos:</strong> desative o modo de privacidade para visualizar ou alterar saldos.</span>
          <button type="button" class="btn btn-secondary btn-sm" id="btn-editor-reveal-values">Exibir valores para editar</button>
        </div>
      `
          : ''
      }

      <div class="entry-summary-bar" id="entry-summary-bar">
        <div class="entry-kpis">
          <div class="entry-kpi">
            <small id="entry-status-badge">Mês selecionado</small>
            <strong class="tabular" id="entry-total-live">${formatBRL(0)}</strong>
          </div>
          <div class="entry-kpi">
            <small id="entry-prev-label">vs Mês Anterior</small>
            <strong class="tabular" id="entry-delta-live">—</strong>
          </div>
          <div class="entry-kpi">
            <small>Contas preenchidas</small>
            <strong class="tabular" id="entry-count-live">0</strong>
          </div>
        </div>

        <div class="header-actions">
          <button type="button" class="btn btn-danger btn-sm hidden" id="btn-entry-delete">Remover Mês</button>
          <button type="button" class="btn btn-primary" id="btn-entry-save" ${isMonetaryHidden() ? 'disabled' : ''}>
            Salvar Mês e Recalcular Análises
          </button>
        </div>
      </div>

      <section class="card">
        <div class="entry-toolbar">
          <div class="entry-filters">
            <input type="search" id="entry-search" placeholder="Filtrar conta ou instituição..." style="min-width:230px;" />
            <select id="entry-category-filter" aria-label="Filtrar categoria">
              <option value="ALL">Todas as categorias</option>
              ${categories.map((c) => `<option value="${escapeHtml(c)}">${escapeHtml(c)}</option>`).join('')}
            </select>
            <label class="checkbox-row">
              <input type="checkbox" id="entry-show-inactive" />
              Mostrar contas inativas
            </label>
          </div>
        </div>

        <div id="entry-rows-container">
          <div class="loading-state"><div class="spinner"></div><p>Carregando saldos...</p></div>
        </div>

        <div style="margin-top:20px; padding-top:16px; border-top:1px solid var(--border-subtle);">
          <label class="field-label" for="entry-notes">Observações do Mês (opcional)</label>
          <input type="text" id="entry-notes" style="width:100%;" placeholder="Ex: Resgate parcial de previdência, pagamento de parcela, etc." />
        </div>
      </section>
    `;

    bindSubnav();

    async function loadMonth(month) {
      editMonth = month;
      container.querySelector('#entry-month-picker').value = month;
      try {
        const res = await api.getSnapshot(month);
        snapshotExists = Boolean(res.exists);
        prevMonthLabel = res.previous_snapshot ? res.previous_snapshot.month : null;
        prevEntries = (res.previous_snapshot && res.previous_snapshot.entries) || {};

        if (snapshotExists && res.snapshot) {
          currentEntries = { ...(res.snapshot.entries || {}) };
          monthNotes = res.snapshot.notes || '';
        } else {
          currentEntries = {};
          for (const acct of accounts) {
            if (acct.is_active && prevEntries[acct.id] !== undefined) {
              currentEntries[acct.id] = prevEntries[acct.id];
            }
          }
          monthNotes = '';
        }

        container.querySelector('#entry-notes').value = monthNotes;
        container.querySelector('#btn-entry-delete').classList.toggle('hidden', !snapshotExists);
        container.querySelector('#entry-status-badge').textContent = snapshotExists
          ? `Editando ${formatMonth(month)}`
          : `Novo lançamento • ${formatMonth(month)} (pré-preenchido)`;
        container.querySelector('#entry-prev-label').textContent = prevMonthLabel
          ? `vs ${formatMonth(prevMonthLabel)}`
          : 'Sem mês anterior';

        renderRows();
        updateSummaryBar();
      } catch (err) {
        toast(err.message || 'Erro ao carregar mês', 'error');
      }
    }

    function updateSummaryBar() {
      let total = 0;
      let prevTotal = 0;
      let count = 0;
      for (const v of Object.values(currentEntries)) {
        if (v !== null && v !== undefined && !Number.isNaN(Number(v))) {
          total += Number(v);
          count += 1;
        }
      }
      for (const v of Object.values(prevEntries)) {
        if (v !== null && v !== undefined && !Number.isNaN(Number(v))) {
          prevTotal += Number(v);
        }
      }
      container.querySelector('#entry-total-live').textContent = formatBRL(total);
      container.querySelector('#entry-count-live').textContent = String(count);

      const deltaEl = container.querySelector('#entry-delta-live');
      if (prevMonthLabel) {
        const diff = total - prevTotal;
        const pct = Math.abs(prevTotal) > 1e-6 ? diff / Math.abs(prevTotal) : null;
        deltaEl.textContent = `${formatBRL(diff, { signed: true })} (${formatPct(pct)})`;
        deltaEl.className = `tabular ${diff >= 0 ? 'positive' : 'negative'}`;
      } else {
        deltaEl.textContent = '—';
        deltaEl.className = 'tabular muted';
      }
    }

    function renderRows() {
      const q = searchQuery.trim().toLowerCase();
      const visible = accounts.filter((a) => {
        const hasVal = currentEntries[a.id] !== undefined && currentEntries[a.id] !== null;
        if (!showInactive && !a.is_active && !hasVal) return false;
        if (filterCategory !== 'ALL' && a.category !== filterCategory) return false;
        if (q && !`${a.institution} ${a.account_type} ${a.category}`.toLowerCase().includes(q)) return false;
        return true;
      });

      const grouped = new Map();
      for (const acct of visible) {
        const cat = acct.category || 'Outros';
        if (!grouped.has(cat)) grouped.set(cat, []);
        grouped.get(cat).push(acct);
      }

      const rowsEl = container.querySelector('#entry-rows-container');
      if (visible.length === 0) {
        rowsEl.innerHTML = '<p class="muted" style="padding:20px; text-align:center;">Nenhuma conta corresponde ao filtro atual.</p>';
        return;
      }

      let html = '';
      for (const [cat, list] of grouped.entries()) {
        const catSum = list.reduce((acc, a) => acc + Number(currentEntries[a.id] ?? 0), 0);
        html += `
          <div class="category-group" data-category="${escapeHtml(cat)}">
            <div class="category-group-header">
              <span>${escapeHtml(cat)} (${list.length})</span>
              <span class="tabular" data-cat-sum="${escapeHtml(cat)}">${formatBRL(catSum)}</span>
            </div>
            ${list
              .map((a) => {
                const val = currentEntries[a.id];
                const prev = prevEntries[a.id];
                const masked = isMonetaryHidden();
                const displayVal =
                  val !== undefined && val !== null
                    ? masked
                      ? '•••••'
                      : Number(val).toFixed(2).replace('.', ',')
                    : '';
                const diff = val !== undefined && val !== null && prev !== undefined ? Number(val) - Number(prev) : null;
                const diffHtml =
                  diff === null || Math.abs(diff) < 0.01
                    ? '<span class="muted">—</span>'
                    : `<span class="${diff >= 0 ? 'positive' : 'negative'}">${formatBRL(diff, { signed: true })}</span>`;
                const isNeg = !masked && val !== undefined && val !== null && Number(val) < 0;
                const isChanged = !masked && val !== undefined && prev !== undefined && Math.abs(Number(val) - Number(prev)) > 0.009;
                return `
                  <div class="entry-row">
                    <div>
                      <div class="entry-account-name">${escapeHtml(a.label)} ${!a.is_active ? '<span class="badge badge-inactive">Inativa</span>' : ''}</div>
                      <div class="entry-account-meta">${escapeHtml(a.institution)}${a.account_type ? ` • ${escapeHtml(a.account_type)}` : ''}</div>
                    </div>
                    <div class="tabular muted" style="text-align:right; font-size:12.5px;">
                      ${prev !== undefined ? `Ant: ${formatBRL(prev)}` : 'Ant: —'}
                    </div>
                    <div>
                      <input type="text"
                        class="entry-input ${isChanged ? 'changed' : ''} ${isNeg ? 'is-negative' : ''}"
                        data-acct-id="${escapeHtml(a.id)}"
                        data-category="${escapeHtml(cat)}"
                        value="${displayVal}"
                        placeholder="${masked ? '•••••' : '0,00'}"
                        ${masked ? 'disabled' : ''}
                        aria-label="Saldo de ${escapeHtml(a.label)}" />
                    </div>
                    <div class="tabular" style="text-align:right; font-size:12.5px;" data-diff-for="${escapeHtml(a.id)}">
                      ${diffHtml}
                    </div>
                  </div>
                `;
              })
              .join('')}
          </div>
        `;
      }

      rowsEl.innerHTML = html;

      rowsEl.querySelectorAll('.entry-input').forEach((input) => {
        const acctId = input.dataset.acctId;
        const cat = input.dataset.category;
        const applyValue = (formatBack = false) => {
          const raw = input.value.trim();
          if (!raw) {
            delete currentEntries[acctId];
            input.classList.remove('changed', 'is-negative');
          } else {
            const parsed = parseMoneyExpression(raw);
            if (Number.isNaN(parsed)) {
              input.style.borderColor = '#b42318';
              return;
            }
            input.style.borderColor = '';
            currentEntries[acctId] = parsed;
            if (formatBack) input.value = parsed.toFixed(2).replace('.', ',');
            input.classList.toggle('is-negative', parsed < 0);
            const prev = prevEntries[acctId];
            input.classList.toggle('changed', prev !== undefined && Math.abs(parsed - Number(prev)) > 0.009);
          }

          const diffSlot = rowsEl.querySelector(`[data-diff-for="${CSS.escape(acctId)}"]`);
          const val = currentEntries[acctId];
          const prev = prevEntries[acctId];
          if (diffSlot) {
            if (val !== undefined && prev !== undefined && Math.abs(val - prev) >= 0.01) {
              const d = val - prev;
              diffSlot.innerHTML = `<span class="${d >= 0 ? 'positive' : 'negative'}">${formatBRL(d, { signed: true })}</span>`;
            } else {
              diffSlot.innerHTML = '<span class="muted">—</span>';
            }
          }
          const catSumEl = rowsEl.querySelector(`[data-cat-sum="${CSS.escape(cat)}"]`);
          if (catSumEl) {
            const sum = accounts
              .filter((a) => (a.category || 'Outros') === cat)
              .reduce((acc, a) => acc + Number(currentEntries[a.id] ?? 0), 0);
            catSumEl.textContent = formatBRL(sum);
          }
          updateSummaryBar();
        };

        input.addEventListener('input', () => applyValue(false));
        input.addEventListener('blur', () => applyValue(true));
        input.addEventListener('keydown', (e) => {
          if (e.key === 'Enter') {
            applyValue(true);
            const allInputs = Array.from(rowsEl.querySelectorAll('.entry-input'));
            const idx = allInputs.indexOf(input);
            if (idx >= 0 && idx + 1 < allInputs.length) {
              allInputs[idx + 1].focus();
              allInputs[idx + 1].select();
            }
          }
        });
      });
    }

    const revealBtn = container.querySelector('#btn-editor-reveal-values');
    if (revealBtn && toggleHideMonetaryValues) {
      revealBtn.addEventListener('click', () => toggleHideMonetaryValues(false));
    }

    container.querySelector('#btn-editor-back').addEventListener('click', () => {
      viewMode = 'list';
      render();
    });
    container.querySelector('#entry-month-picker').addEventListener('change', (e) => {
      if (e.target.value) loadMonth(e.target.value);
    });
    container.querySelector('#btn-entry-copy-prev').addEventListener('click', () => {
      if (!prevMonthLabel) {
        toast('Não há mês anterior para copiar.', 'error');
        return;
      }
      currentEntries = { ...prevEntries };
      renderRows();
      updateSummaryBar();
      toast(`Saldos copiados de ${formatMonth(prevMonthLabel)}.`, 'success');
    });
    container.querySelector('#btn-entry-add-account').addEventListener('click', () => {
      openAccountModal(null, async () => {
        await refreshAll();
        navigate('monthly-entries', { editor: true, month: editMonth });
      });
    });
    container.querySelector('#entry-search').addEventListener('input', (e) => {
      searchQuery = e.target.value;
      renderRows();
    });
    container.querySelector('#entry-category-filter').addEventListener('change', (e) => {
      filterCategory = e.target.value;
      renderRows();
    });
    container.querySelector('#entry-show-inactive').addEventListener('change', (e) => {
      showInactive = e.target.checked;
      renderRows();
    });
    container.querySelector('#btn-entry-save').addEventListener('click', async () => {
      const btn = container.querySelector('#btn-entry-save');
      btn.disabled = true;
      btn.textContent = 'Salvando e recalculando...';
      try {
        const notes = container.querySelector('#entry-notes').value.trim();
        const res = await api.upsertSnapshot(editMonth, {
          month: editMonth,
          reference_date: `${editMonth}-01`,
          entries: currentEntries,
          notes,
          source: 'manual',
        });
        toast(`Saldos de ${formatMonth(editMonth)} salvos! Análises atualizadas em ${res.analytics_run.duration_ms} ms.`, 'success');
        await refreshAll();
        navigate('monthly-entries', { editor: true, month: editMonth });
      } catch (err) {
        toast(err.message || 'Erro ao salvar saldos.', 'error');
      } finally {
        btn.disabled = false;
        btn.textContent = 'Salvar Mês e Recalcular Análises';
      }
    });
    container.querySelector('#btn-entry-delete').addEventListener('click', async () => {
      if (!confirm(`Remover todos os lançamentos do mês ${formatMonth(editMonth)}?`)) return;
      try {
        await api.deleteSnapshot(editMonth);
        toast(`Mês ${formatMonth(editMonth)} removido e análises recalculadas.`, 'success');
        await refreshAll();
        navigate('monthly-entries');
      } catch (err) {
        toast(err.message || 'Erro ao remover mês.', 'error');
      }
    });

    await loadMonth(editMonth);
  }

  await render();
}
