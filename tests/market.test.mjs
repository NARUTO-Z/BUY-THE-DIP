import assert from 'node:assert/strict';
import test from 'node:test';
import { calculateStage, splitBudget, target, vixLevel, weightsFor } from '../v3/assets/market.mjs';

test('stage budgets and NT$ integer remainders conserve every dollar', () => {
  assert.deepEqual(splitBudget(300000, [20, 30, 50]), [60000, 90000, 150000]);
  for (let amount = 0; amount < 101; amount++) {
    const budgets = splitBudget(amount, [20, 30, 50]);
    assert.equal(budgets.reduce((a, b) => a + b), amount);
    for (const budget of budgets) {
      assert.equal(splitBudget(budget, [60, 20, 20]).reduce((a, b) => a + b), budget);
    }
  }
});

test('allocation extremes, linked VOO and QQQM, and retained unqualified funds', () => {
  assert.deepEqual(weightsFor(100, 20), [100, 0, 0]);
  assert.deepEqual(weightsFor(0, 40), [0, 40, 60]);
  assert.deepEqual(weightsFor(75, 60), [75, 25, 0]);
  const actual = calculateStage(60000, [60, 20, 20], [1000, 0, 0], [true, false, false]);
  assert.deepEqual(actual, { caps: [36000, 12000, 12000], amounts: [35000, 0, 0], reserve: 24000 });
});

test('negative, fractional and excess simulator inputs are rejected', () => {
  for (const spent of [[-1, 0, 0], [0, 10.5, 0], [61, 0, 0], [0, 0, 101]]) {
    assert.equal(calculateStage(100, [60, 20, 20], spent, [true, true, true]), null);
  }
  assert.equal(calculateStage(-1, [60, 20, 20], [0, 0, 0], [true, true, true]), null);
});

test('no candidate or stale signals and no rounding across a threshold', () => {
  const quote = { rows: [{}, { close: '80.000000000001' }], ath: { close: '100', verified: true },
    grade: 'cross_checked' };
  assert.equal(target(quote, null, 20).reached, false);
  quote.rows[1].close = '80';
  assert.equal(target(quote, null, 20).alert, true);
  assert.equal(target(quote, 'stale', 20).alert, false);
  assert.equal(target({ ...quote, grade: 'candidate' }, null, 20).alert, false);
  assert.equal(target({ ...quote, ath: { ...quote.ath, verified: false } }, null, 20).alert, false);
});

test('all five VIX level boundaries use exact decimals', () => {
  for (const [input, expected] of [['14.99', 0], ['15', 1], ['19.99', 1], ['20', 2], ['30', 3], ['40', 4]]) {
    assert.equal(vixLevel(input), expected);
  }
});
