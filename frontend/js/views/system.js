/**
 * Importar & Rotinas — XLSX Spreadsheet Upload, JSON/CSV Export,
 * NoSQL Database Info, and Post-Write Analytics Pipeline Execution Log.
 */

import { api } from '../api.js';
import { escapeHtml, formatDateTime } from '../format.js';

const EVENT_LABELS = {
  spreadsheet_imported: 'Importação Planilha (.xlsx)',
  snapshot_created: 'Novo Mês Lançado',
  snapshot_updated: 'Mês Atualizado',
  snapshot_deleted: 'Mês Excluído',
  balance_patched: 'Saldo Alterado',
  account_created: 'Conta Criada',
  account_updated: 'Conta Atualizada',
  account_deleted: 'Conta Excluída',
  yearly_record_created: 'Novo Lançamento Anual',
  yearly_record_updated: 'Lançamento Anual Atualizado',
  yearly_record_deleted: 'Lançamento Anual Removido',
  yearly_record_upserted: 'Histórico Anual Atualizado',
  manual_recompute: 'Recálculo Manual',
  workspace_updated: 'Configurações do Portfólio',
  demo_seed: 'Carga de Demonstração',
  startup_bootstrap: 'Inicialização do Sistema',
};

export function renderSystemView(container, ctx) {
  const { bundle, authConfig, refreshAll, toast } = ctx;
  const meta = bundle.pipeline_meta || {};
  const runs = meta.recent_runs || [];
  const db = authConfig.database || {};

  container.innerHTML = `
    <div class="page-header">
      <div>
        <h1 class="page-title">Importação &amp; Rotinas Analíticas</h1>
        <p class="page-subtitle">Importe planilhas <code>.xlsx</code>, exporte backups e acompanhe as rotinas estatísticas executadas automaticamente após cada escrita.</p>
      </div>
      <div class="header-actions">
        <button type="button" class="btn btn-primary" id="btn-manual-recompute">
          Executar Rotina Analítica Agora
        </button>
      </div>
    </div>

    <div class="grid-2" style="margin-top:0;">
      <section class="card">
        <div class="card-header">
          <div>
            <h2 class="card-title">Carga de Dados da Planilha (.xlsx)</h2>
            <p class="card-subtitle">Importa <code>capital-monthly</code>, <code>capital-monthly-2020/2021</code> e <code>capital-yearly</code></p>
          </div>
        </div>

        <div class="dropzone" id="xlsx-dropzone">
          <p style="margin:0 0 8px; font-weight:600;">Arraste sua planilha <code>.xlsx</code> ou clique para selecionar</p>
          <p class="muted" style="margin:0 0 14px; font-size:12.5px;">A rotina analítica será executada automaticamente logo após a carga.</p>
          <input type="file" id="xlsx-file-input" accept=".xlsx" class="hidden" />
          <button type="button" class="btn btn-secondary btn-sm" id="btn-pick-xlsx">Escolher arquivo .xlsx</button>
        </div>

        <div style="margin-top:14px; display:flex; align-items:center; justify-content:space-between; flex-wrap:wrap; gap:10px;">
          <label class="checkbox-row">
            <input type="checkbox" id="xlsx-replace-checkbox" />
            Substituir dados existentes antes de importar
          </label>
          <div class="header-actions">
            <a href="/api/data/export/csv" class="btn btn-secondary btn-sm">Exportar CSV</a>
            <a href="/api/data/export/json" class="btn btn-secondary btn-sm">Backup JSON</a>
          </div>
        </div>
        <div id="xlsx-import-result" class="hidden" style="margin-top:14px;"></div>
      </section>

      <section class="card">
        <div class="card-header">
          <div>
            <h2 class="card-title">Arquitetura &amp; Banco NoSQL</h2>
            <p class="card-subtitle">Configuração ativa de persistência e materialização</p>
          </div>
        </div>

        <div class="stats-grid">
          <div class="stat-cell">
            <div class="stat-cell-label">Banco de Dados NoSQL</div>
            <div class="stat-cell-value" style="font-size:14px;">${escapeHtml(db.backend || 'local_nosql')}</div>
            <div class="stat-cell-sub">Modo: ${escapeHtml(db.mode || 'local')} • Compatível Firestore</div>
          </div>
          <div class="stat-cell">
            <div class="stat-cell-label">Projeto GCP Alvo</div>
            <div class="stat-cell-value" style="font-size:14px;"><code>${escapeHtml(authConfig.gcp_project || 'annular-haven-371112')}</code></div>
            <div class="stat-cell-sub">Autenticação Google: ${authConfig.google_enabled ? 'Ativa (OAuth2)' : 'Modo Local Dev'}</div>
          </div>
          <div class="stat-cell">
            <div class="stat-cell-label">Total de Execuções Analíticas</div>
            <div class="stat-cell-value tabular">${meta.total_runs ?? runs.length}</div>
            <div class="stat-cell-sub">Última duração: ${meta.last_run ? meta.last_run.duration_ms + ' ms' : '—'}</div>
          </div>
          <div class="stat-cell">
            <div class="stat-cell-label">Coleções Materializadas</div>
            <div class="stat-cell-value tabular">${(meta.materialized_docs || []).length}</div>
            <div class="stat-cell-sub">overview, monthly, yearly, allocation, accounts</div>
          </div>
        </div>
      </section>
    </div>

    <section class="card" style="margin-top:22px;">
      <div class="card-header">
        <div>
          <h2 class="card-title">Histórico de Execução das Rotinas Analíticas</h2>
          <p class="card-subtitle">Toda inclusão ou edição de saldo dispara o <code>AnalyticsEngine</code> e persiste os documentos estatísticos no banco NoSQL</p>
        </div>
      </div>

      <div class="table-scroll">
        <table class="data-table">
          <thead>
            <tr>
              <th>Run ID</th>
              <th>Evento Disparador</th>
              <th>Referência</th>
              <th>Usuário / Origem</th>
              <th>Executado em</th>
              <th class="num">Meses</th>
              <th class="num">Contas</th>
              <th class="num">Duração</th>
            </tr>
          </thead>
          <tbody>
            ${
              runs.length === 0
                ? '<tr><td colspan="8" class="muted" style="text-align:center;">Nenhuma execução registrada ainda.</td></tr>'
                : runs
                    .map(
                      (r) => `
                    <tr>
                      <td><code>${escapeHtml(r.run_id)}</code></td>
                      <td><span class="badge badge-event">${escapeHtml(EVENT_LABELS[r.trigger_event] || r.trigger_event)}</span></td>
                      <td><code>${escapeHtml(r.target_ref || '—')}</code></td>
                      <td>${escapeHtml(r.triggered_by || '—')}</td>
                      <td class="tabular">${formatDateTime(r.executed_at)}</td>
                      <td class="num">${r.months_processed}</td>
                      <td class="num">${r.accounts_processed}</td>
                      <td class="num positive"><strong>${r.duration_ms} ms</strong></td>
                    </tr>
                  `
                    )
                    .join('')
            }
          </tbody>
        </table>
      </div>
    </section>
  `;

  // Manual recompute
  container.querySelector('#btn-manual-recompute').addEventListener('click', async () => {
    try {
      const res = await api.recomputeAnalytics();
      toast(`Rotina analítica concluída em ${res.analytics_run.duration_ms} ms.`, 'success');
      await refreshAll();
      renderSystemView(container, ctx);
    } catch (err) {
      toast(err.message || 'Erro ao recalcular análises.', 'error');
    }
  });

  // Upload XLSX
  const dropzone = container.querySelector('#xlsx-dropzone');
  const fileInput = container.querySelector('#xlsx-file-input');
  const pickBtn = container.querySelector('#btn-pick-xlsx');

  async function handleFile(file) {
    if (!file) return;
    const replace = container.querySelector('#xlsx-replace-checkbox').checked;
    const resultEl = container.querySelector('#xlsx-import-result');
    resultEl.classList.remove('hidden');
    resultEl.innerHTML = '<p class="muted">Processando planilha e executando rotinas analíticas...</p>';
    try {
      const res = await api.importXlsx(file, replace);
      const s = res.summary;
      resultEl.innerHTML = `
        <div class="stat-cell" style="background:var(--positive-bg); border-color:#b7dfc8;">
          <strong>Importação concluída com sucesso!</strong>
          <div style="font-size:12.5px; margin-top:4px;">
            ${s.months_imported} meses (${s.first_month} a ${s.latest_month}) • ${s.accounts_imported} contas (${s.active_accounts} ativas) • ${s.yearly_records_imported} anos históricos • Análises recalculadas em <strong>${s.analytics_run.duration_ms} ms</strong>.
          </div>
        </div>
      `;
      toast('Planilha importada e análises atualizadas!', 'success');
      await refreshAll();
    } catch (err) {
      resultEl.innerHTML = `<div class="alert alert-error">${escapeHtml(err.message)}</div>`;
      toast(err.message || 'Falha ao importar planilha.', 'error');
    }
  }

  pickBtn.addEventListener('click', (e) => {
    e.stopPropagation();
    fileInput.click();
  });
  dropzone.addEventListener('click', () => fileInput.click());
  fileInput.addEventListener('change', (e) => handleFile(e.target.files[0]));
  dropzone.addEventListener('dragover', (e) => {
    e.preventDefault();
    dropzone.classList.add('dragover');
  });
  dropzone.addEventListener('dragleave', () => dropzone.classList.remove('dragover'));
  dropzone.addEventListener('drop', (e) => {
    e.preventDefault();
    dropzone.classList.remove('dragover');
    if (e.dataTransfer.files.length > 0) handleFile(e.dataTransfer.files[0]);
  });
}
