import {
  calculateStage, change, etfs, fixed, indices, simulatorSymbols, splitBudget,
  target, thresholds, units, vixLevel, vixLevels, weightsFor,
} from './market.mjs';

const byId = id => document.getElementById(id);
const names = { TAIEX: '台灣加權', SPX: 'S&P 500', NDX: 'Nasdaq-100', SOX: '費城半導體',
  DJIA: '道瓊工業', '0050': '元大台灣 50', VOO: 'Vanguard S&P 500',
  QQQM: 'Invesco Nasdaq 100', SOXQ: 'Invesco PHLX Semiconductor' };
const googleTickers = {
  SPX: '.INX:INDEXSP', NDX: 'NDX:INDEXNASDAQ', SOX: 'SOX:INDEXNASDAQ',
  DJIA: '.DJI:INDEXDJX', VOO: 'VOO:NYSEARCA', QQQM: 'QQQM:NASDAQ',
  SOXQ: 'SOXQ:NASDAQ', VIX: 'VIX:INDEXCBOE',
};
const issues = { pending: '尚未同步', source_unconfigured: '尚未設定具展示授權的來源',
  source_failed: '更新失敗或交易日未齊', source_conflict: '獨立來源數值不一致', session_pending: '正常交易時段尚未結束', stale: '已過預期更新時間' };
const grades = { official: '官方來源', cross_checked: '獨立來源交叉驗證', candidate: '單一來源候選' };
const colors = ['#4de4ae', '#79cdff', '#ffc66c'];
const money = amount => 'NT$ ' + amount.toLocaleString('en-US');
const fmt = value => value === undefined ? '—' : fixed(units(value));
const sign = value => value > 0n ? 'up' : value < 0n ? 'down' : '';
const positive = (formatted, value) => (value > 0n ? '+' : '') + formatted;
const timeFmt = new Intl.DateTimeFormat('zh-TW', { timeZone: 'Asia/Taipei', dateStyle: 'medium', timeStyle: 'medium' });
const safe = value => String(value).replace(/[&<>"']/g, char => (
  { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[char]
));
let snapshot = null;
let refreshing = false;
let refreshFailed = false;
let charts = [];

function instrument(symbol) {
  const market = ['TAIEX', '0050'].includes(symbol) ? 'tw' : 'us';
  const group = snapshot?.markets[market];
  const item = group?.instruments[symbol] ?? { quote: null, issue: 'pending' };
  if (!item.issue && (refreshFailed || Date.parse(group?.attempted_at) < lastDeadline(market))) {
    return { ...item, issue: refreshFailed ? 'source_failed' : 'stale' };
  }
  return item;
}

function lastDeadline(market) {
  const start = new Date();
  // Taiwan is UTC+8. Give the scheduled workflow two hours to publish.
  const hour = market === 'tw' ? 14 : 7;
  const local = new Date(start.getTime() + 8 * 3600000);
  local.setUTCHours(hour + 2, 0, 0, 0);
  while (local.getTime() - 8 * 3600000 > start.getTime() ||
    !(market === 'tw' ? [1, 2, 3, 4, 5] : [2, 3, 4, 5, 6]).includes(local.getUTCDay())) {
    local.setUTCDate(local.getUTCDate() - 1);
  }
  return local.getTime() - (8 + 2) * 3600000;
}

function sourceTag(quote) {
  return quote ? safe(quote.sources.join(' / ')) + ' · ' + grades[quote.grade] : '缺值';
}

function referenceLink(symbol) {
  const ticker = googleTickers[symbol];
  return ticker ? `<a class="quote-reference" href="https://www.google.com/finance/quote/${encodeURIComponent(ticker)}"
    target="_blank" rel="noopener noreferrer" aria-label="${symbol} Google Finance 人工查詢">Google Finance 人工查詢</a>` : '';
}

function issueTag(issue, quote) {
  return issue ? `<p class="warning">${issues[issue] ?? '行情不可用'}${quote ? ' · 顯示前次有效行情' : ''}</p>` : '';
}

function drawdown(quote) {
  if (!quote?.ath) return { value: '—', width: 0, color: '#4de4ae' };
  const peak = units(quote.ath.close);
  const delta = peak - units(quote.rows.at(-1).close);
  const percent = Number(delta * 10000n / peak) / 100;
  const color = percent >= 40 ? '#ff7884' : percent >= 30 ? '#ff9861' : percent >= 20 ? '#ffc66c' : '#4de4ae';
  return { value: fixed(delta * 100n, peak) + '%', width: Math.min(percent / 40 * 100, 100), color };
}

function targetRow(quote, issue, threshold, etf) {
  const result = target(quote, issue, threshold);
  const detail = !result ? '缺值' : result.alert ? '正式達標' :
    result.reached ? '參考達標' : result.eligible ? '未達標' : '參考 · 未達標';
  const progress = etf && result ? `<span class="muted">價差 ${result.gap} · 剩餘跌幅 ${result.remaining}%</span>` : '';
  return `<div class="target"><span>${threshold}% 門檻</span><span class="target-value">${result?.value ?? '—'}</span>
    <span class="${result?.alert ? 'warning' : 'muted'}">${detail}</span>${progress}</div>`;
}

function card(symbol, etf) {
  const { quote, issue } = instrument(symbol);
  const [last, prev] = quote ? [...quote.rows].reverse() : [];
  const completeCandles = !!prev && [last, prev].every(row => ["open", "high", "low"].every(key => key in row));
  const bar = drawdown(quote);
  const delta = prev ? units(last.close) - units(prev.close) : 0n;
  const levels = etf ? thresholds : ['TAIEX', 'SPX', 'NDX'].includes(symbol) ? [20] : [];
  const table = quote ? `<details class="sessions"><summary>雙日 OHLC</summary><table aria-label="${symbol} 雙日 OHLC">
    <thead><tr><th scope="col">交易日</th><th scope="col">開</th><th scope="col">高</th><th scope="col">低</th><th scope="col">收</th></tr></thead>
    <tbody>${[...quote.rows].reverse().map(row => `<tr><th scope="row">${safe(row.date)}</th>${['open', 'high', 'low', 'close'].map(key => `<td>${fmt(row[key])}</td>`).join('')}</tr>`).join('')}</tbody></table></details>` : '';
  const gap = prev && last.open ? units(last.open) - units(prev.close) : null;
  const spread = prev && last.high && last.low ? fixed((units(last.high) - units(last.low)) * 100n, units(prev.close)) + '%' : '—';
  const extra = `跳空 ${gap === null ? '—' : positive(change(units(last.open), units(prev.close)), gap) + '%'} · 振幅 ${spread}`;
  return `<article class="card market-card" data-symbol="${symbol}">
    <div class="market-heading"><h3>${symbol} <span class="market-name">${names[symbol]}</span></h3>
      <span class="source">${sourceTag(quote)}</span></div>
    <div class="quote-line"><span class="quote">${last ? fmt(last.close) : '—'}</span>
      <span class="metric ${sign(delta)}">${prev ? positive(change(units(last.close), units(prev.close)), delta) + '%' : '—'}</span></div>
    <p class="muted">最近兩個交易日 ${last ? `${safe(last.date)} · ${prev ? safe(prev.date) : '前收缺值'}` : '—'}</p>
    ${issueTag(issue, quote)}
    <div class="bar-label"><span>${quote?.ath?.verified ? '收盤回檔' : '相對已觀測高點回檔'}</span><strong>${bar.value}</strong></div>
    <div class="risk-bar" aria-label="回檔 ${bar.value}" role="img">
      <span class="fill" style="width:${bar.width}%;background:${bar.color}"></span>
      <i class="tick" style="left:50%"></i><i class="tick" style="left:75%"></i>
    </div>
    <div class="ticks"><span>0%</span><span>20%</span><span>30%</span><span>40%</span></div>
    <p class="muted">${quote?.ath?.verified ? '歷史最高收盤' : '已觀測最高收盤（參考）'} ${quote?.ath ? `${fmt(quote.ath.close)} · ${safe(quote.ath.date)}` : '—'}</p>
    ${quote?.ath ? `<p class="muted">觀測起點 ${safe(quote.ath.start)}${quote.ath.coverage === 'observations_only' ? ' · 區間可能缺日' : ''} · ${quote.basis === 'split_adjusted' ? '分割一致口徑' : quote.basis === 'as_traded' ? '交易原價' : '價格指數'}</p>` : ''}
    ${completeCandles ? `<canvas id="chart-${symbol}" role="img" aria-label="${symbol} 雙日 K 線與前收盤虛線"></canvas>` :
      '<div class="no-chart">雙日 K 線缺值</div>'}
    <p class="muted metric">${extra}</p>${table}
    <div class="targets">${levels.map(level => targetRow(quote, issue, level, etf)).join('')}</div>
    ${referenceLink(symbol)}
  </article>`;
}

function candlePlot(canvas, rows) {
  const ratio = window.devicePixelRatio || 1;
  const width = canvas.clientWidth;
  const height = canvas.clientHeight;
  if (!width || !height) return;
  canvas.width = Math.round(width * ratio);
  canvas.height = Math.round(height * ratio);
  const context = canvas.getContext('2d');
  context.scale(ratio, ratio);
  const min = Math.min(...rows.map(row => Number(row.low)));
  const max = Math.max(...rows.map(row => Number(row.high)));
  const span = max - min || max / 100;
  const y = value => 12 + (height - 40) * (max + span * .08 - Number(value)) / (span * 1.16);
  context.font = '12px system-ui';
  context.strokeStyle = '#a7bac8';
  context.setLineDash([4, 4]);
  const reference = y(rows[0].close);
  context.beginPath();
  context.moveTo(4, reference);
  context.lineTo(width - 4, reference);
  context.stroke();
  context.setLineDash([]);
  context.fillStyle = '#a7bac8';
  context.fillText('前收', 3, Math.min(height - 21, Math.max(11, reference - 5)));
  rows.forEach((row, index) => {
    const x = width * (.29 + index * .42);
    const open = y(row.open);
    const close = y(row.close);
    const color = units(row.close) >= units(row.open) ? '#ff7884' : '#5ce1a6';
    context.fillStyle = context.strokeStyle = color;
    context.lineWidth = 2;
    context.beginPath();
    context.moveTo(x, y(row.high));
    context.lineTo(x, y(row.low));
    context.stroke();
    context.fillRect(x - 12, Math.min(open, close), 24, Math.max(2, Math.abs(close - open)));
    context.fillStyle = '#a7bac8';
    context.textAlign = 'center';
    context.fillText(row.date, x, height - 6);
    context.textAlign = 'start';
  });
}

const resize = new ResizeObserver(entries => {
  for (const entry of entries) {
    const data = charts.find(chart => chart.canvas === entry.target);
    if (data) candlePlot(data.canvas, data.rows);
  }
});

function renderMarkets() {
  resize.disconnect();
  byId('index-cards').innerHTML = indices.map(symbol => card(symbol, false)).join('');
  byId('etf-cards').innerHTML = etfs.map(symbol => card(symbol, true)).join('');
  charts = [...indices, ...etfs].flatMap(symbol => {
    const canvas = byId('chart-' + symbol);
    return canvas ? [{ canvas, rows: instrument(symbol).quote.rows }] : [];
  });
  charts.forEach(({ canvas }) => resize.observe(canvas));

  const { quote, issue } = instrument('VIX');
  const [last, prev] = quote ? [...quote.rows].reverse() : [];
  const delta = prev ? units(last.close) - units(prev.close) : 0n;
  const active = last ? vixLevel(last.close) : -1;
  byId('vix-card').innerHTML = `<div class="market-heading"><h3>${vixLevels[active]?.[0] ?? '市場狀態缺值'}</h3>
      <span class="source">${sourceTag(quote)}</span></div>
    <div class="quote-line"><span class="quote">${last ? fmt(last.close) : '—'}</span>
      <span class="metric ${sign(delta)}">${prev ? positive(fixed(delta), delta) + ' 點 · ' +
      positive(change(units(last.close), units(prev.close)), delta) + '%' : '—'}</span></div>
    <p class="muted">${last ? `${safe(last.date)} · ${prev ? `前值 ${fmt(prev.close)}（${safe(prev.date)}）` : '前收缺值'}` : '雙日 VIX 收盤缺值'}</p>
    ${issueTag(issue, quote)}
    <div class="levels" role="img" aria-label="VIX 五階市場狀態">
      ${vixLevels.map(([label, range, color], index) =>
        `<div class="level ${active === index ? 'active' : ''}" style="--level:${color}">${label}<span>${safe(range)}</span></div>`).join('')}
    </div>${referenceLink('VIX')}`;
}

const storageKey = 'buy-the-dip-v3-simulator';
const total = byId('total');
const tw = byId('tw-weight');
const voo = byId('voo-weight');
const stageEntries = thresholds.map((threshold, stage) => {
  const article = document.createElement('article');
  article.className = 'stage';
  article.innerHTML = `<h3>回檔 ${threshold}% · 投入 ${[20, 30, 50][stage]}%</h3>
    <p class="funds"></p>${simulatorSymbols.map(symbol => `
      <div class="stage-entry">
        <label><input type="checkbox"> ${symbol} 假設達標 <small class="asset-plan"></small></label>
        <label>已投入（NT$） <input type="number" min="0" step="1" inputmode="numeric" value="0" aria-label="${threshold}% 階段 ${symbol} 已投入"></label>
      </div>`).join('')}<p class="funds reserve"></p>`;
  byId('stages').append(article);
  return {
    budget: article.querySelector('.funds'), reserve: article.querySelector('.reserve'),
    plans: Array.from(article.querySelectorAll('.asset-plan')),
    checks: Array.from(article.querySelectorAll('input[type=checkbox]')),
    spent: Array.from(article.querySelectorAll('input[type=number]')),
  };
});

function restore() {
  try {
    const saved = JSON.parse(localStorage.getItem(storageKey));
    if (!saved) return;
    total.value = saved.total;
    tw.value = saved.tw;
    voo.max = 100 - Number(tw.value);
    voo.value = saved.voo;
    stageEntries.forEach((stage, i) => {
      stage.checks.forEach((input, j) => { input.checked = saved.checked[i][j] === true; });
      stage.spent.forEach((input, j) => { input.value = saved.spent[i][j]; });
    });
  } catch {
    byId('sim-error').textContent = '無法讀取上次試算紀錄。';
  }
}

function renderSimulator(save = false) {
  const weights = weightsFor(Number(tw.value), Number(voo.value));
  voo.max = 100 - weights[0];
  voo.value = weights[1];
  byId('tw-label').textContent = weights[0] + '%';
  byId('voo-label').textContent = weights[1] + '%';
  byId('allocation-bar').ariaLabel = simulatorSymbols.map((symbol, i) => symbol + ' ' + weights[i] + '%').join('，');
  byId('allocation-bar').innerHTML = weights.map((weight, i) =>
    `<span style="width:${weight}%;background:${colors[i]}"></span>`).join('');
  const amount = total.validity.valid && total.value !== '' ? Number(total.value) : null;
  const totalCaps = amount === null ? null : [0, 0, 0];
  const budgets = amount === null ? [] : splitBudget(amount, [20, 30, 50]);
  const checked = stageEntries.map(stage => stage.checks.map(input => input.checked));
  const spend = stageEntries.map(stage => stage.spent.map(input => input.value === '' ? 0 : Number(input.value)));
  let valid = amount !== null;
  stageEntries.forEach((stage, i) => {
    const budget = budgets[i];
    const caps = budget === undefined ? null : splitBudget(budget, weights);
    const official = simulatorSymbols.map(symbol => {
      const { quote, issue } = instrument(symbol);
      return target(quote, issue, thresholds[i])?.alert ?? false;
    });
    const eligible = checked[i].map((assumed, j) => assumed || official[j]);
    const result = budget !== undefined && stage.spent.every(input => !input.validity.badInput) ?
      calculateStage(budget, weights, spend[i], eligible) : null;
    stage.budget.textContent = budget === undefined ? '階段預算 —' : '階段預算 ' + money(budget);
    stage.reserve.textContent = result ? '保留資金 ' + money(result.reserve) : '保留資金 —';
    stage.plans.forEach((plan, j) => {
      stage.spent[j].max = caps?.[j] ?? '';
      if (caps) totalCaps[j] += caps[j];
      plan.textContent = caps ? `配置 ${money(caps[j])} · 可投入 ${result ? money(result.amounts[j]) : '—'}${official[j] ? ' · 正式達標' : ''}` : '配置 —';
    });
    valid = valid && Boolean(result);
  });
  byId('allocation-legend').innerHTML = simulatorSymbols.map((symbol, i) =>
    `<div><strong style="color:${colors[i]}">${symbol} ${weights[i]}%</strong><span>${totalCaps ? money(totalCaps[i]) : '—'}</span></div>`).join('');
  byId('sim-error').textContent = valid ? '' : '請輸入非負整數，並確認已投入金額未超過各標的階段配置。';
  if (save && valid) {
    try {
      localStorage.setItem(storageKey, JSON.stringify({ total: amount, tw: weights[0], voo: weights[1], checked, spent: spend }));
    } catch {
      byId('sim-error').textContent = '瀏覽器無法儲存，目前試算僅保留於此頁。';
    }
  }
}

function statusText(data) {
  const symbols = [...indices, ...etfs, 'VIX'];
  const coverage = symbols.map(symbol => ({ symbol, ...instrument(symbol) }));
  const values = coverage.reduce((sum, item) => sum + (item.quote?.rows.reduce(
    (count, row) => count + ['open', 'high', 'low', 'close'].filter(key => key in row).length, 0) ?? 0), 0);
  const strategy = coverage.filter(({ symbol, quote, issue }) => symbol !== 'VIX' && !issue &&
    quote?.ath?.verified && ['official', 'cross_checked'].includes(quote.grade)).length;
  const dual = coverage.filter(({ quote, issue }) => !issue && quote?.rows.length === 2).length;
  const groups = Object.entries(data.markets).map(([name, group]) => {
    const label = name === 'tw' ? '台股' : '美股';
    const instruments = Object.values(group.instruments);
    const verified = instruments.map(item => item.quote?.verified_at).filter(Boolean).sort().at(-1);
    return `${label} ${verified ? timeFmt.format(new Date(verified)) : '尚無有效同步'}${instruments.some(item => item.issue) ? '（部分或全部行情待更新）' : ''}`;
  });
  return `最近嘗試（台北） ${data.updated_at ? timeFmt.format(new Date(data.updated_at)) : '尚未執行'} · ${groups.join(' · ')} · 核心行情 ${values}/74 · 核心策略可用 ${strategy}/9 · 雙日收盤 ${dual}/10`;
}

function checkPayload(data) {
  if (data.version !== 3) throw new Error('snapshot version');
  for (const symbol of [...indices, ...etfs, 'VIX']) {
    const item = data.markets[['TAIEX', '0050'].includes(symbol) ? 'tw' : 'us'].instruments[symbol];
    if (!item) throw new Error('snapshot symbol');
    const quote = item.quote;
    if (!quote) continue;
    if (!grades[quote.grade] || quote.rows.length < 1 || quote.rows.length > 2 || quote.session !== 'regular' ||
        !Array.isArray(quote.sources)) throw new Error('snapshot quote');
    for (const row of quote.rows) {
      for (const key of symbol === 'VIX' ? ['close'] : ['open', 'high', 'low', 'close']) {
        if (key !== 'close' && !(key in row)) continue;
        if (!/^[0-9]{1,12}(\.[0-9]{1,12})?$/.test(row[key]) || units(row[key]) <= 0n) throw new Error('snapshot price');
      }
    }
    if (symbol !== 'VIX' && quote.ath && units(quote.ath.close) <= 0n) throw new Error('snapshot baseline');
  }
}

async function refresh() {
  if (refreshing) return;
  refreshing = byId('refresh').disabled = true;
  const retained = snapshot;
  try {
    const response = await fetch('./market_snapshot.json', { cache: 'no-store', signal: AbortSignal.timeout(12000) });
    if (!response.ok) throw new Error('snapshot fetch');
    const data = await response.json();
    checkPayload(data);
    if (snapshot?.updated_at && (!data.updated_at || data.updated_at < snapshot.updated_at)) throw new Error('snapshot regression');
    snapshot = data;
    refreshFailed = false;
    const text = statusText(data);
    renderMarkets();
    renderSimulator();
    byId('update-status').textContent = text;
  } catch {
    snapshot = retained;
    refreshFailed = true;
    renderMarkets();
    renderSimulator();
    byId('update-status').textContent = '行情 JSON 讀取失敗。' + (snapshot ? '顯示此頁前次讀取資料。' + statusText(snapshot) : '尚無可顯示資料。');
  } finally {
    refreshing = byId('refresh').disabled = false;
  }
}

restore();
renderMarkets();
renderSimulator();
byId('simulator').addEventListener('input', () => renderSimulator(true));
byId('refresh').addEventListener('click', refresh);
refresh();
setInterval(refresh, 5 * 60 * 1000);
