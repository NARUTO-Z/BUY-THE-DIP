// Prices are decimal strings. A fixed common scale keeps decision boundaries exact.
const SCALE = 10n ** 12n;
export const thresholds = [20, 30, 40];
export const etfs = ['0050', 'VOO', 'QQQM', 'SOXQ'];
export const indices = ['TAIEX', 'SPX', 'NDX', 'SOX', 'DJIA'];
export const simulatorSymbols = etfs.slice(0, 3);

export function units(value) {
  const [whole, fraction = ''] = value.split('.');
  return BigInt(whole) * SCALE + BigInt(fraction.padEnd(12, '0'));
}

export function fixed(value, divisor = SCALE, digits = 2) {
  const factor = 10n ** BigInt(digits);
  const negative = value < 0n;
  const rounded = ((negative ? -value : value) * factor + divisor / 2n) / divisor;
  return (negative && rounded > 0n ? '−' : '') + (rounded / factor).toLocaleString('en-US') +
    (digits ? '.' + String(rounded % factor).padStart(digits, '0') : '');
}

export function change(current, base) {
  return fixed((current - base) * 100n, base);
}

export function target(quote, issue, threshold) {
  if (!quote?.ath) return null;
  const close = units(quote.rows.at(-1).close);
  const peak = units(quote.ath.close);
  const target100 = peak * BigInt(100 - threshold);
  const gap100 = close * 100n - target100;
  const reached = gap100 <= 0n;
  const eligible = !issue && quote.ath.verified && ['official', 'cross_checked'].includes(quote.grade);
  return {
    value: fixed(target100, SCALE * 100n, 4),
    gap: fixed(gap100, SCALE * 100n, 4),
    remaining: fixed(gap100 > 0n ? gap100 : 0n, close),
    reached,
    eligible,
    alert: reached && eligible,
  };
}

export const vixLevels = [
  ['平靜', '< 15', '#4de4ae'], ['正常', '15–<20', '#79cdff'],
  ['緊張', '20–<30', '#ffc66c'], ['恐慌', '30–<40', '#ff9861'],
  ['極度恐慌', '≥ 40', '#ff7884'],
];

export function vixLevel(close) {
  return [15, 20, 30, 40].filter(boundary => units(close) >= BigInt(boundary) * SCALE).length;
}

export function splitBudget(total, weights) {
  // Largest-remainder apportionment assigns every dollar and breaks ties in display order.
  const fractions = weights.map((weight, index) => {
    const product = BigInt(total) * BigInt(weight);
    return { index, base: Number(product / 100n), remainder: Number(product % 100n) };
  });
  const result = fractions.map(item => item.base);
  let leftover = total - result.reduce((sum, value) => sum + value, 0);
  fractions.sort((a, b) => b.remainder - a.remainder || a.index - b.index);
  for (const item of fractions) {
    if (!leftover) break;
    result[item.index]++;
    leftover--;
  }
  return result;
}

export function weightsFor(tw, voo) {
  const constrained = Math.min(voo, 100 - tw);
  return [tw, constrained, 100 - tw - constrained];
}

export function calculateStage(total, weights, spent, eligible) {
  if (!Number.isSafeInteger(total) || total < 0 || total > 1e12 ||
      weights.length !== 3 || spent.length !== 3 || eligible.length !== 3 ||
      !weights.every(value => Number.isInteger(value) && value >= 0 && value <= 100) ||
      weights.reduce((sum, value) => sum + value, 0) !== 100 ||
      !spent.every(value => Number.isSafeInteger(value) && value >= 0 && value <= total)) return null;
  const caps = splitBudget(total, weights);
  const used = spent.reduce((sum, value) => sum + value, 0);
  if (used > total || spent.some((value, index) => value > caps[index])) return null;
  const amounts = caps.map((cap, index) => eligible[index] ? cap - spent[index] : 0);
  return { caps, amounts, reserve: total - used - amounts.reduce((sum, value) => sum + value, 0) };
}
