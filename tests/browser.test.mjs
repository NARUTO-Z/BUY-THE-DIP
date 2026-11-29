import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { createServer } from 'node:http';
import test from 'node:test';
import { chromium } from 'playwright';

const root = new URL('../v3/', import.meta.url);
const seed = JSON.parse(await readFile(new URL('market_snapshot.json', root), 'utf8'));
const paths = new Map([
  ['', 'text/html'], ['assets/style.css', 'text/css'], ['assets/app.js', 'text/javascript'],
  ['assets/market.mjs', 'text/javascript'], ['market_snapshot.json', 'application/json'],
]);
const time = '2026-11-28T00:00:00Z';

function fixture(complete) {
  const data = structuredClone(seed);
  data.updated_at = complete ? time : null;
  for (const [market, group] of Object.entries(data.markets)) {
    group.attempted_at = data.updated_at;
    group.expected_dates = complete ? [market === 'tw' ? '2026-11-26' : '2026-11-25', '2026-11-27'] : [];
    for (const [symbol, item] of Object.entries(group.instruments)) {
      item.issue = complete ? null : 'pending';
      item.quote = complete ? {
        grade: 'candidate', sources: ['QA fixture'], verified_at: time, session: 'regular',
        basis: ['VOO', 'QQQM', 'SOXQ'].includes(symbol) ? 'split_adjusted' : symbol === '0050' ? 'as_traded' : 'price_index',
        ath: symbol === 'VIX' ? null : { close: '100', date: '2026-11-20', start: '2026-11-20', verified: false },
        rows: group.expected_dates.map((date, index) => (symbol === 'VIX' ?
          { date, close: index ? '31' : '22' } :
          { date, open: '62', high: '69', low: '54', close: index ? '56.25' : '64.2' })),
      } : null;
    }
  }
  return data;
}

test('v3 browser layout, quotes, failure retention, polls and local-only simulation', async () => {
  let requests = 0;
  let mode = 'missing';
  const server = createServer(async (request, response) => {
    const path = new URL(request.url, 'http://localhost').pathname.replace(/^\/BUY-THE-DIP\/v3\//, '');
    const contentType = paths.get(path);
    if (!contentType) return response.writeHead(404).end();
    if (path === 'market_snapshot.json') {
      requests++;
      if (mode === 'error') return response.writeHead(503).end();
      const data = fixture(mode !== 'missing');
      if (mode === 'partial') {
        const { SPX, VIX } = data.markets.us.instruments;
        SPX.quote.rows = SPX.quote.rows.slice(-1).map(({ date, close }) => ({ date, close }));
        SPX.quote.ath.verified = true;
        SPX.quote.grade = 'cross_checked';
        SPX.quote.sources = ['Fixture One', 'Fixture Two'];
        VIX.quote.rows = VIX.quote.rows.slice(-1);
      }
      return response.writeHead(200, { 'content-type': contentType }).end(JSON.stringify(data));
    }
    response.writeHead(200, { 'content-type': contentType });
    return response.end(await readFile(new URL(path || 'index.html', root)));
  });
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
  let browser;
  try {
    browser = await chromium.launch({ executablePath: process.env.CHROMIUM_BIN });
    const page = await browser.newPage({ viewport: { width: 360, height: 810 }, isMobile: true, deviceScaleFactor: 2,
      hasTouch: true });
    const errors = [];
    const outgoing = [];
    page.on('pageerror', error => errors.push(error.message));
    page.on('request', req => outgoing.push(req));
    await page.clock.install({ time: new Date(time) });
    const url = `http://127.0.0.1:${server.address().port}/BUY-THE-DIP/v3/`;
    await page.goto(url);
    await page.locator('#update-status').getByText(/尚未執行/).waitFor();
    assert.equal(await page.locator('.risk-bar').count(), 9);
    assert.equal(await page.locator('.no-chart').count(), 9);
    assert.equal(await page.locator('#etfs .target').count(), 12);
    assert.equal(await page.locator('#indices .target').count(), 3);
    assert.equal(await page.locator('#vix .level').count(), 5);
    assert.equal(await page.getByRole('link', { name: /Google Finance 人工查詢/ }).count(), 8);
    assert.equal(await page.locator('#vix').getByText('雙日 VIX 收盤缺值').count(), 1);
    for (const width of [320, 360, 430, 1280]) {
      await page.setViewportSize({ width, height: 900 });
      assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth), `overflow at ${width}px`);
    }
    await page.setViewportSize({ width: 360, height: 810 });

    mode = 'partial';
    await page.getByRole('button', { name: '重新讀取' }).click();
    await page.locator('#update-status').getByText(/核心行情 66\/74.*核心策略可用 1\/9.*雙日收盤 8\/10/).waitFor();
    const spx = page.locator('[data-symbol="SPX"]');
    assert.equal(await spx.locator('.quote').textContent(), '56.25');
    assert.equal(await spx.getByText('正式達標', { exact: true }).count(), 1);
    assert.equal(await spx.locator('.no-chart').count(), 1);
    assert.match(await page.locator('#vix-card').innerText(), /前收缺值/);

    mode = 'full';
    await page.clock.fastForward(300000);
    await page.locator('canvas').first().waitFor();
    assert.ok(requests >= 2);
    assert.equal(await page.locator('canvas').count(), 9);
    assert.equal(await page.getByText('相對已觀測高點回檔', { exact: true }).count(), 9);
    assert.equal(await page.getByText(/已觀測最高收盤/).count(), 9);
    assert.equal(await page.locator('tbody td').count(), 72);
    assert.equal(await page.locator('.bar-label strong').first().textContent(), '43.75%');
    assert.equal(await page.locator('.risk-bar .fill').first().evaluate(node => node.style.width), '100%');
    assert.equal(await page.locator('#etfs').getByText('正式達標', { exact: true }).count(), 0);
    assert.equal(await page.locator('#vix .level.active').innerText(), '恐慌\n30–<40');
    assert.match(await page.locator('#vix-card').innerText(), /\+9\.00 點.*\+40\.91%/);
    await page.locator('canvas').first().evaluate(canvas => new Promise((resolve, reject) => {
      const timeout = Date.now() + 5000;
      function check() {
        const pixels = canvas.getContext('2d').getImageData(0, 0, canvas.width, canvas.height).data;
        if (pixels.some((value, index) => index % 4 === 3 && value > 0)) resolve();
        else if (Date.now() > timeout) reject(new Error('Candlestick canvas is blank'));
        else requestAnimationFrame(check);
      }
      check();
    }));

    const stages = page.locator('.stage');
    await stages.first().getByLabel('0050 假設達標').check();
    const firstSpent = stages.first().getByRole('spinbutton', { name: '20% 階段 0050 已投入' });
    await firstSpent.fill('1000');
    await stages.nth(1).getByRole('spinbutton', { name: '30% 階段 0050 已投入' }).fill('2000');
    await firstSpent.fill('-1');
    assert.match(await page.locator('#sim-error').textContent(), /非負整數/);
    await firstSpent.fill('60001');
    assert.match(await page.locator('#sim-error').textContent(), /未超過/);
    await firstSpent.fill('1000');
    await page.reload();
    assert.equal(await firstSpent.inputValue(), '1000');
    assert.equal(await stages.nth(1).getByRole('spinbutton', { name: '30% 階段 0050 已投入' }).inputValue(), '2000');

    mode = 'error';
    await page.locator('canvas').first().waitFor();
    await page.getByRole('button', { name: '重新讀取' }).click();
    await page.locator('#update-status').getByText(/顯示此頁前次讀取資料/).waitFor();
    assert.equal(await page.locator('canvas').count(), 9);
    assert.equal(await page.locator('.market-card').getByText(/顯示前次有效行情/).count(), 9);
    assert.deepEqual(errors, []);
    assert.ok(outgoing.every(req => req.method() === 'GET' && req.url().startsWith(url)));
  } finally {
    await browser?.close();
    await new Promise(resolve => server.close(resolve));
  }
});
