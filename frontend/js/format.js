/**
 * Formatting helpers (BRL currency, PT-BR percentages/months, safe math evaluator).
 */

const BRL_FULL = new Intl.NumberFormat('pt-BR', {
  style: 'currency',
  currency: 'BRL',
  minimumFractionDigits: 2,
  maximumFractionDigits: 2,
});

const BRL_COMPACT = new Intl.NumberFormat('pt-BR', {
  style: 'currency',
  currency: 'BRL',
  maximumFractionDigits: 0,
});

const MONTHS_PT = [
  'Jan', 'Fev', 'Mar', 'Abr', 'Mai', 'Jun',
  'Jul', 'Ago', 'Set', 'Out', 'Nov', 'Dez',
];

let _hideMonetaryValues = false;

export function setHideMonetaryValues(hidden) {
  _hideMonetaryValues = Boolean(hidden);
}

export function isMonetaryHidden() {
  return _hideMonetaryValues;
}

export function formatBRL(value, { signed = false, compact = false, allowMask = true } = {}) {
  if (value === null || value === undefined || Number.isNaN(Number(value))) return '—';
  if (allowMask && _hideMonetaryValues) return 'R$ •••••';
  const num = Number(value);
  const absFormatted = (compact ? BRL_COMPACT : BRL_FULL).format(Math.abs(num));
  if (num < 0) return `-${absFormatted}`;
  if (signed && num > 0) return `+${absFormatted}`;
  return absFormatted;
}

export function formatShortBRL(value, { allowMask = true } = {}) {
  if (value === null || value === undefined || Number.isNaN(Number(value))) return '—';
  if (allowMask && _hideMonetaryValues) return 'R$ •••';
  const num = Number(value);
  const abs = Math.abs(num);
  const sign = num < 0 ? '-' : '';
  if (abs >= 1_000_000) return `${sign}R$ ${(abs / 1_000_000).toFixed(2).replace('.', ',')}M`;
  if (abs >= 1_000) return `${sign}R$ ${(abs / 1_000).toFixed(0)}k`;
  return `${sign}R$ ${abs.toFixed(0)}`;
}

export function formatPct(ratio, { signed = true, decimals = 2 } = {}) {
  if (ratio === null || ratio === undefined || Number.isNaN(Number(ratio))) return '—';
  const pct = Number(ratio) * 100;
  const formatted = Math.abs(pct).toFixed(decimals).replace('.', ',');
  if (pct < 0) return `-${formatted}%`;
  if (signed && pct > 0) return `+${formatted}%`;
  return `${formatted}%`;
}

export function formatMonth(ym) {
  if (!ym || !/^\d{4}-\d{2}$/.test(ym)) return ym || '—';
  const [y, m] = ym.split('-');
  return `${MONTHS_PT[parseInt(m, 10) - 1]}/${y}`;
}

export function formatDateTime(iso) {
  if (!iso) return '—';
  try {
    const d = new Date(iso);
    return new Intl.DateTimeFormat('pt-BR', {
      dateStyle: 'short',
      timeStyle: 'medium',
    }).format(d);
  } catch {
    return iso;
  }
}

export function nextMonth(ym) {
  if (!ym || !/^\d{4}-\d{2}$/.test(ym)) {
    const now = new Date();
    return `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}`;
  }
  let y = parseInt(ym.slice(0, 4), 10);
  let m = parseInt(ym.slice(5, 7), 10) + 1;
  if (m > 12) {
    m = 1;
    y += 1;
  }
  return `${y}-${String(m).padStart(2, '0')}`;
}

export function escapeHtml(str) {
  return String(str ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

function evalArithmeticTokens(expr) {
  const tokens = expr.match(/\d+(?:\.\d+)?|\.\d+|[+\-*/()]/g);
  if (!tokens || tokens.join('') !== expr) return Number.NaN;
  let pos = 0;

  function parseExpr(depth) {
    if (depth > 20) return Number.NaN;
    let val = parseTerm(depth + 1);
    while (pos < tokens.length && (tokens[pos] === '+' || tokens[pos] === '-')) {
      const op = tokens[pos++];
      const rhs = parseTerm(depth + 1);
      val = op === '+' ? val + rhs : val - rhs;
    }
    return val;
  }

  function parseTerm(depth) {
    if (depth > 20) return Number.NaN;
    let val = parseFactor(depth + 1);
    while (pos < tokens.length && (tokens[pos] === '*' || tokens[pos] === '/')) {
      const op = tokens[pos++];
      const rhs = parseFactor(depth + 1);
      val = op === '*' ? val * rhs : val / rhs;
    }
    return val;
  }

  function parseFactor(depth) {
    if (depth > 20 || pos >= tokens.length) return Number.NaN;
    const tok = tokens[pos];
    if (tok === '+' || tok === '-') {
      pos++;
      const inner = parseFactor(depth + 1);
      return tok === '-' ? -inner : inner;
    }
    if (tok === '(') {
      pos++;
      const inner = parseExpr(depth + 1);
      if (tokens[pos] !== ')') return Number.NaN;
      pos++;
      return inner;
    }
    pos++;
    const num = Number(tok);
    return Number.isFinite(num) ? num : Number.NaN;
  }

  const result = parseExpr(0);
  if (pos !== tokens.length || !Number.isFinite(result)) return Number.NaN;
  return result;
}

/**
 * Parse a Brazilian or US number OR a simple arithmetic expression like
 * "=1500+320.50" or "5880,89-4062,55" (matching the user's spreadsheet habit)
 * without eval() or Function() so strict CSP works without 'unsafe-eval'.
 */
export function parseMoneyExpression(raw) {
  if (raw === null || raw === undefined) return null;
  let s = String(raw).trim();
  if (!s || s.length > 120) return s ? Number.NaN : null;
  if (s.startsWith('=')) s = s.slice(1).trim();
  s = s.replace(/R\$/gi, '').replace(/\s+/g, '');

  // If pure PT-BR formatted number with dots as thousands and comma as decimal (e.g. 12.345,67)
  if (/^[+-]?\d{1,3}(\.\d{3})+(,\d+)?$/.test(s)) {
    s = s.replace(/\./g, '').replace(',', '.');
  } else {
    // Convert decimal commas to dots
    s = s.replace(/,/g, '.');
  }

  // Strictly allow only arithmetic tokens: digits, decimal dot, + - * / ( )
  if (!/^[0-9.+\-*/()]+$/.test(s)) {
    return Number.NaN;
  }
  const result = evalArithmeticTokens(s);
  if (typeof result !== 'number' || !Number.isFinite(result)) return Number.NaN;
  return Math.round(result * 100) / 100;
}

export const CATEGORY_COLORS = {
  'Imóveis': '#0f5132',
  'Previdência': '#0f766e',
  'Renda Variável': '#1d4ed8',
  'Renda Fixa & Tesouro': '#b45309',
  'Caixa & Liquidez': '#4d7c0f',
  'Benefícios': '#0369a1',
  'Cripto & Moedas': '#7c3aed',
  'Passivos & Dívidas': '#b42318',
  'Outros': '#64748b',
};

const PALETTE = [
  '#0f5132', '#0f766e', '#1d4ed8', '#b45309',
  '#4d7c0f', '#0369a1', '#c2410c', '#64748b',
];

export function colorForGroup(name, idx = 0, isLiability = false) {
  if (isLiability) return '#b42318';
  return CATEGORY_COLORS[name] || PALETTE[idx % PALETTE.length];
}
