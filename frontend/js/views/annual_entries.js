/**
 * Anual → Lançamentos
 * Gestão completa e independente dos lançamentos anuais (`yearly_history`):
 *   - Pesquisa com filtros (texto, faixa de anos, variação positiva/negativa)
 *   - Inclusão de novo ano (com botão auxiliar para puxar o saldo mensal mais recente, se desejar)
 *   - Edição de qualquer ano existente
 *   - Remoção de registro anual
 *   - Toda escrita dispara automaticamente o AnalyticsEngine
 */

import { api } from '../api.js';
import { escapeHtml, formatBRL, formatMonth, formatPct, isMonetaryHidden, parseMoneyExpression } from '../format.js';

export function renderAnnualEntriesView(container, ctx) {
  const { bundle, refreshAll, navigate, toast, openModal, closeModal, toggleHideMonetaryValues, params = {} } = ctx;
  const yearlyItems = ((bundle.yearly_series && bundle.yearly_series.items) || [])
    .filter((i) => !i.is_projection)
    .slice()
    .reverse();
  const ov = bundle.overview || {};

  let search = '';
  let periodFilter = 'ALL'; // 'ALL' | 'LAST5' | '2020+' | 'PRE2020'
  let signFilter = 'ALL'; // 'ALL' | 'POS' | 'NEG'

  function openAnnualModal(existing = null) {
    const isEdit = Boolean(existing);
    const masked = isMonetaryHidden();
    const maxYear = yearlyItems.reduce((m, r) => Math.max(m, r.year), 2025);
    const defaultYear = isEdit ? existing.year : maxYear + 1;
    const fmtInput = (v, fallback = '') => {
      if (v === null || v === undefined) return fallback;
      return masked ? '•••••' : Number(v).toFixed(2).replace('.', ',');
    };

    openModal(
      isEdit ? `Editar Lançamento Anual — ${existing.year}` : 'Novo Lançamento Anual',
      `
        ${
          masked
            ? `
          <div class="privacy-editor-notice" style="margin-bottom:14px;" role="status">
            <span><strong>Valores monetários ocultos:</strong> desative o modo privacidade para visualizar ou salvar valores em R$.</span>
            <button type="button" class="btn btn-secondary btn-sm" id="btn-annual-reveal">Exibir valores</button>
          </div>
        `
            : ''
        }
        <form id="annual-entry-form">
          <div class="form-grid">
            <div>
              <label class="field-label" for="y-year">Ano *</label>
              <input type="number" id="y-year" min="1990" max="2100" required style="width:100%;" value="${defaultYear}" ${isEdit || masked ? 'readonly' : ''} />
            </div>
            <div>
              <label class="field-label" for="y-capital">Patrimônio Anual (R$) *</label>
              <input type="text" id="y-capital" required style="width:100%; text-align:right;" value="${isEdit ? fmtInput(existing.capital) : ''}" placeholder="${masked ? '•••••' : 'Ex: 968511,60'}" ${masked ? 'disabled' : ''} />
            </div>
            ${
              ov.current_net_worth && !masked
                ? `
              <div class="form-full">
                <button type="button" class="btn btn-secondary btn-sm" id="btn-fill-from-monthly">
                  Preencher com último saldo mensal (${formatMonth(ov.latest_month)}: ${formatBRL(ov.current_net_worth)})
                </button>
              </div>
            `
                : ''
            }
            <div>
              <label class="field-label" for="y-assets">Ativos Brutos (opcional)</label>
              <input type="text" id="y-assets" style="width:100%; text-align:right;" value="${isEdit ? fmtInput(existing.assets) : ''}" placeholder="${masked ? '•••••' : 'Opcional'}" ${masked ? 'disabled' : ''} />
            </div>
            <div>
              <label class="field-label" for="y-liab">Passivos / Dívidas (opcional)</label>
              <input type="text" id="y-liab" style="width:100%; text-align:right;" value="${isEdit ? fmtInput(existing.liabilities) : ''}" placeholder="${masked ? '•••••' : 'Ex: -20227,00'}" ${masked ? 'disabled' : ''} />
            </div>
            <div class="form-full">
              <label class="field-label" for="y-adj">Ajuste de Base na Diferença Anual (opcional)</label>
              <input type="text" id="y-adj" style="width:100%; text-align:right;" value="${isEdit && existing.adjustment ? fmtInput(existing.adjustment) : masked ? '•••••' : '0,00'}" placeholder="${masked ? '•••••' : 'Ex: 200000,00'}" ${masked ? 'disabled' : ''} />
            </div>
            <div class="form-full">
              <label class="field-label" for="y-notes">Observações</label>
              <input type="text" id="y-notes" style="width:100%;" value="${escapeHtml(isEdit ? existing.notes || '' : '')}" placeholder="Ex: Fechamento de ano, compra de imóvel, etc." ${masked ? 'disabled' : ''} />
            </div>
          </div>
          <div class="modal-footer">
            <button type="button" class="btn btn-secondary" id="y-cancel">Cancelar</button>
            <button type="submit" class="btn btn-primary" ${masked ? 'disabled' : ''}>${isEdit ? 'Salvar Alterações' : 'Incluir Lançamento Anual'}</button>
          </div>
        </form>
      `
    );

    const revealBtn = document.getElementById('btn-annual-reveal');
    if (revealBtn && toggleHideMonetaryValues) {
      revealBtn.addEventListener('click', async () => {
        closeModal();
        await toggleHideMonetaryValues(false);
      });
    }

    const fillBtn = document.getElementById('btn-fill-from-monthly');
    if (fillBtn) {
      fillBtn.addEventListener('click', () => {
        document.getElementById('y-capital').value = Number(ov.current_net_worth).toFixed(2).replace('.', ',');
        if (ov.total_assets !== undefined) {
          document.getElementById('y-assets').value = Number(ov.total_assets).toFixed(2).replace('.', ',');
        }
        if (ov.total_liabilities !== undefined) {
          document.getElementById('y-liab').value = Number(ov.total_liabilities).toFixed(2).replace('.', ',');
        }
      });
    }

    document.getElementById('y-cancel').addEventListener('click', closeModal);
    document.getElementById('annual-entry-form').addEventListener('submit', async (e) => {
      e.preventDefault();
      const year = parseInt(document.getElementById('y-year').value, 10);
      const capital = parseMoneyExpression(document.getElementById('y-capital').value);
      const assetsRaw = document.getElementById('y-assets').value.trim();
      const liabRaw = document.getElementById('y-liab').value.trim();
      const adjRaw = document.getElementById('y-adj').value.trim();
      const notes = document.getElementById('y-notes').value.trim();

      if (Number.isNaN(capital) || capital === null) {
        toast('Informe um valor de patrimônio válido.', 'error');
        return;
      }
      const assets = assetsRaw ? parseMoneyExpression(assetsRaw) : null;
      const liabilities = liabRaw ? parseMoneyExpression(liabRaw) : null;
      const adjustment = adjRaw ? parseMoneyExpression(adjRaw) : 0;

      try {
        const res = await api.upsertYearlyRecord(year, {
          year,
          capital,
          assets: Number.isNaN(assets) ? null : assets,
          liabilities: Number.isNaN(liabilities) ? null : liabilities,
          adjustment: Number.isNaN(adjustment) || adjustment === null ? 0 : adjustment,
          notes,
        });
        toast(`Lançamento anual de ${year} salvo! Análises recalculadas em ${res.analytics_run.duration_ms} ms.`, 'success');
        closeModal();
        await refreshAll();
        navigate('annual-entries');
      } catch (err) {
        toast(err.message || 'Erro ao salvar lançamento anual.', 'error');
      }
    });
  }

  function draw() {
    const q = search.trim().toLowerCase();
    const maxYr = yearlyItems[0] ? yearlyItems[0].year : 2025;
    const filtered = yearlyItems.filter((r) => {
      if (periodFilter === 'LAST5' && r.year <= maxYr - 5) return false;
      if (periodFilter === '2020+' && r.year < 2020) return false;
      if (periodFilter === 'PRE2020' && r.year >= 2020) return false;
      if (signFilter === 'POS' && !(r.diff !== null && r.diff > 0)) return false;
      if (signFilter === 'NEG' && !(r.diff !== null && r.diff < 0)) return false;
      if (q) {
        const hay = `${r.year} ${r.age ?? ''} ${r.notes || ''} ${r.source || ''}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });

    container.innerHTML = `
      <div class="section-subnav" role="tablist" aria-label="Seção Anual">
        <button type="button" class="section-subnav-btn active" data-sub-route="annual-entries">Lançamentos</button>
        <button type="button" class="section-subnav-btn" data-sub-route="annual-analytics">Analítico</button>
      </div>

      <div class="page-header">
        <div>
          <h1 class="page-title">Anual — Lançamentos</h1>
          <p class="page-subtitle">Gestão independente dos lançamentos anuais de fechamento patrimonial (<code>capital-yearly</code>). Toda alteração dispara automaticamente as análises.</p>
        </div>
        <div class="header-actions">
          <button type="button" class="btn btn-primary" id="btn-new-annual">+ Novo Lançamento Anual</button>
        </div>
      </div>

      <section class="card">
        <div class="entry-toolbar">
          <div class="entry-filters">
            <input type="search" id="al-search" value="${escapeHtml(search)}" placeholder="Pesquisar por ano ou observação..." style="min-width:240px;" />
            <select id="al-period" aria-label="Filtrar período">
              <option value="ALL" ${periodFilter === 'ALL' ? 'selected' : ''}>Todos os períodos</option>
              <option value="LAST5" ${periodFilter === 'LAST5' ? 'selected' : ''}>Últimos 5 anos</option>
              <option value="2020+" ${periodFilter === '2020+' ? 'selected' : ''}>2020 em diante</option>
              <option value="PRE2020" ${periodFilter === 'PRE2020' ? 'selected' : ''}>2010 a 2019</option>
            </select>
            <select id="al-sign" aria-label="Filtrar variação">
              <option value="ALL" ${signFilter === 'ALL' ? 'selected' : ''}>Todas as variações</option>
              <option value="POS" ${signFilter === 'POS' ? 'selected' : ''}>Apenas anos positivos (+)</option>
              <option value="NEG" ${signFilter === 'NEG' ? 'selected' : ''}>Apenas anos negativos (-)</option>
            </select>
            ${
              search || periodFilter !== 'ALL' || signFilter !== 'ALL'
                ? '<button type="button" class="btn btn-ghost btn-sm" id="al-clear">Limpar filtros</button>'
                : ''
            }
          </div>
          <span class="muted" style="font-size:12.5px;">Exibindo <strong>${filtered.length}</strong> de ${yearlyItems.length} anos</span>
        </div>

        <div class="table-scroll">
          <table class="data-table">
            <thead>
              <tr>
                <th>Ano</th>
                <th>Idade</th>
                <th class="num">Patrimônio</th>
                <th class="num">Ativos</th>
                <th class="num">Passivos</th>
                <th class="num">Diferença Anual</th>
                <th class="num">% Anual</th>
                <th>Observações</th>
                <th class="num">Ações</th>
              </tr>
            </thead>
            <tbody>
              ${
                filtered.length === 0
                  ? '<tr><td colspan="9" class="muted" style="text-align:center; padding:24px;">Nenhum lançamento anual encontrado com os filtros atuais.</td></tr>'
                  : filtered
                      .map((r) => {
                        const cls = (r.diff || 0) >= 0 ? 'positive' : 'negative';
                        return `
                          <tr>
                            <td><strong>${r.year}</strong></td>
                            <td class="tabular muted">${r.age ?? '—'}</td>
                            <td class="num"><strong>${formatBRL(r.capital)}</strong></td>
                            <td class="num muted">${r.assets !== null && r.assets !== undefined ? formatBRL(r.assets, { compact: true }) : '—'}</td>
                            <td class="num ${r.liabilities < 0 ? 'negative' : 'muted'}">${r.liabilities !== null && r.liabilities !== undefined ? formatBRL(r.liabilities, { compact: true }) : '—'}</td>
                            <td class="num ${cls}">
                              ${r.diff !== null ? formatBRL(r.diff, { signed: true }) : '—'}
                              ${r.adjustment ? `<div class="muted" style="font-size:10.5px;">(ajuste ${formatBRL(-r.adjustment, { compact: true })})</div>` : ''}
                            </td>
                            <td class="num ${cls}">${formatPct(r.pct)}</td>
                            <td class="muted" style="max-width:220px; overflow:hidden; text-overflow:ellipsis; white-space:nowrap;" title="${escapeHtml(r.notes || '')}">
                              ${escapeHtml(r.notes || '—')}
                            </td>
                            <td class="num">
                              <button type="button" class="btn btn-secondary btn-sm" data-edit-y="${r.year}">Editar</button>
                              <button type="button" class="btn btn-danger btn-sm" data-del-y="${r.year}">Remover</button>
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

    container.querySelectorAll('[data-sub-route]').forEach((btn) => {
      btn.addEventListener('click', () => navigate(btn.dataset.subRoute));
    });
    container.querySelector('#btn-new-annual').addEventListener('click', () => openAnnualModal(null));
    container.querySelector('#al-search').addEventListener('input', (e) => {
      search = e.target.value;
      draw();
      const inp = container.querySelector('#al-search');
      if (inp) { inp.focus(); inp.setSelectionRange(inp.value.length, inp.value.length); }
    });
    container.querySelector('#al-period').addEventListener('change', (e) => {
      periodFilter = e.target.value;
      draw();
    });
    container.querySelector('#al-sign').addEventListener('change', (e) => {
      signFilter = e.target.value;
      draw();
    });
    const clearBtn = container.querySelector('#al-clear');
    if (clearBtn) {
      clearBtn.addEventListener('click', () => {
        search = '';
        periodFilter = 'ALL';
        signFilter = 'ALL';
        draw();
      });
    }
    container.querySelectorAll('[data-edit-y]').forEach((btn) => {
      btn.addEventListener('click', () => {
        const yr = parseInt(btn.dataset.editY, 10);
        const rec = yearlyItems.find((x) => x.year === yr);
        openAnnualModal(rec);
      });
    });
    container.querySelectorAll('[data-del-y]').forEach((btn) => {
      btn.addEventListener('click', async () => {
        const yr = parseInt(btn.dataset.delY, 10);
        if (!confirm(`Remover o lançamento anual de ${yr}? As estatísticas anuais serão recalculadas.`)) return;
        try {
          const res = await api.deleteYearlyRecord(yr);
          toast(`Lançamento anual de ${yr} removido (análises atualizadas em ${res.analytics_run.duration_ms} ms).`, 'success');
          await refreshAll();
          navigate('annual-entries');
        } catch (err) {
          toast(err.message || 'Erro ao remover lançamento anual.', 'error');
        }
      });
    });
  }

  draw();
  if (params.openNew) openAnnualModal(null);
}
