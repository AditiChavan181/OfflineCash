import { describe, expect, it } from 'vitest';
import {
  addDecimals,
  compareDecimals,
  formatCurrency,
  fromMinorUnits,
  subtractDecimals,
  toMinorUnits,
} from '../utils/money';

describe('money utilities (exact integer minor-unit arithmetic)', () => {
  it('converts decimal strings to integer minor units and back without float drift', () => {
    expect(toMinorUnits('300.00')).toBe(30000);
    expect(toMinorUnits('0.01')).toBe(1);
    expect(toMinorUnits('19.5')).toBe(1950);
    expect(toMinorUnits('42')).toBe(4200);
    expect(fromMinorUnits(30000)).toBe('300.00');
    expect(fromMinorUnits(5)).toBe('0.05');
  });

  it('avoids IEEE-754 floating-point errors in addition and subtraction', () => {
    expect(addDecimals('0.10', '0.20')).toBe('0.30');
    expect(subtractDecimals('100.00', '33.33')).toBe('66.67');
    expect(compareDecimals('10.50', '10.5')).toBe(0);
    expect(compareDecimals('9.99', '10.00')).toBe(-1);
  });

  it('strictly rejects JS floating-point numbers and >2 decimal places', () => {
    expect(() => toMinorUnits(12.34)).toThrow();
    expect(() => toMinorUnits(0.1)).toThrow();
    expect(() => toMinorUnits('10.123')).toThrow();
    expect(() => toMinorUnits('')).toThrow();
    expect(() => fromMinorUnits(12.5)).toThrow();
  });

  it('formats both decimal strings and minor units for display', () => {
    expect(formatCurrency('1250.50', 'INR')).toBe('₹1,250.50');
    expect(formatCurrency(30000, 'INR', { isMinorUnits: true })).toBe('₹300.00');
    expect(formatCurrency('49.95', 'USD')).toBe('$49.95');
  });
});
