import { describe, expect, it } from 'vitest';
import { formatUsd, validDecimal } from './format';

describe('USD decimal display', () => {
  it('retains tiny costs without floating point arithmetic', () => {
    expect(formatUsd('0.000000000001')).toBe('$0.000000000001');
    expect(formatUsd('100.000000000000')).toBe('$100.00');
    expect(formatUsd('-0.010000000000')).toBe('-$0.01');
  });
  it('checks lexical precision and maximum values', () => {
    expect(validDecimal('100.000000000001', 12)).toBe(true);
    expect(validDecimal('0.0000001', 6)).toBe(false);
    expect(validDecimal('1000000.000001', 6)).toBe(false);
    expect(validDecimal('-1', 12)).toBe(false);
  });
});
