import type { DecimalString } from '../types/wallet';

const DECIMAL_PATTERN = /^(-)?(\d+)(?:\.(\d+))?$/;

/**
 * Converts an exact decimal string (or integer minor/major string) into integer minor units
 * (e.g. "300.00" -> 30000 paise/cents) without any floating-point arithmetic.
 *
 * Strictly rejects JavaScript non-integer numbers and more than 2 decimal places,
 * matching offline-wallet's normalize_money() and security's StrictInt minor-unit rules.
 */
export function toMinorUnits(amount: DecimalString | number | bigint): number {
  if (typeof amount === 'number') {
    if (!Number.isSafeInteger(amount)) {
      throw new Error(
        'Floating-point numbers are not allowed for monetary amounts; pass an exact decimal string or safe integer.'
      );
    }
    const scaled = amount * 100;
    if (!Number.isSafeInteger(scaled)) {
      throw new Error('Monetary amount exceeds safe integer range.');
    }
    return scaled;
  }

  if (typeof amount === 'bigint') {
    const scaled = amount * 100n;
    if (scaled > BigInt(Number.MAX_SAFE_INTEGER) || scaled < BigInt(Number.MIN_SAFE_INTEGER)) {
      throw new Error('Monetary amount exceeds safe integer range.');
    }
    return Number(scaled);
  }

  const trimmed = amount.trim();
  if (!trimmed) {
    throw new Error('Monetary amount cannot be blank.');
  }

  const match = DECIMAL_PATTERN.exec(trimmed);
  if (!match) {
    throw new Error(`Invalid monetary format: "${amount}"`);
  }

  const sign = match[1] === '-' ? -1n : 1n;
  const wholePart = BigInt(match[2] ?? '0');
  const fracRaw = match[3] ?? '';

  if (fracRaw.length > 2) {
    throw new Error(`Monetary amount "${amount}" has more than 2 decimal places.`);
  }

  const fracPadded = fracRaw.padEnd(2, '0');
  const minorBigInt = sign * (wholePart * 100n + BigInt(fracPadded));

  if (
    minorBigInt > BigInt(Number.MAX_SAFE_INTEGER) ||
    minorBigInt < BigInt(Number.MIN_SAFE_INTEGER)
  ) {
    throw new Error('Monetary amount exceeds safe integer range.');
  }

  return Number(minorBigInt);
}

/**
 * Converts integer minor units (e.g. 30000) back into a canonical 2-decimal string ("300.00")
 * using exact integer division and modulo—never floating-point division.
 */
export function fromMinorUnits(minorUnits: number): DecimalString {
  if (!Number.isSafeInteger(minorUnits)) {
    throw new Error(`Expected safe integer minor units, received: ${minorUnits}`);
  }

  const negative = minorUnits < 0;
  const abs = Math.abs(minorUnits);
  const whole = Math.floor(abs / 100);
  const frac = abs % 100;
  const formatted = `${whole}.${String(frac).padStart(2, '0')}`;
  return negative && abs !== 0 ? `-${formatted}` : formatted;
}

/** Exact addition of two monetary decimal strings using integer minor units. */
export function addDecimals(a: DecimalString, b: DecimalString): DecimalString {
  const sum = toMinorUnits(a) + toMinorUnits(b);
  if (!Number.isSafeInteger(sum)) {
    throw new Error('Monetary sum exceeds safe integer range.');
  }
  return fromMinorUnits(sum);
}

/** Exact subtraction (a - b) of two monetary decimal strings using integer minor units. */
export function subtractDecimals(a: DecimalString, b: DecimalString): DecimalString {
  const diff = toMinorUnits(a) - toMinorUnits(b);
  if (!Number.isSafeInteger(diff)) {
    throw new Error('Monetary difference exceeds safe integer range.');
  }
  return fromMinorUnits(diff);
}

/** Compares two monetary decimal strings (-1 if a < b, 0 if equal, 1 if a > b). */
export function compareDecimals(a: DecimalString, b: DecimalString): -1 | 0 | 1 {
  const ma = toMinorUnits(a);
  const mb = toMinorUnits(b);
  if (ma < mb) return -1;
  if (ma > mb) return 1;
  return 0;
}

const CURRENCY_SYMBOLS: Record<string, string> = {
  INR: '₹',
  USD: '$',
  EUR: '€',
  GBP: '£',
};

/**
 * Formats an exact decimal string (or integer minor units when `isMinorUnits` is true)
 * for UI display without using floating-point multiplication/division.
 */
export function formatCurrency(
  amount: DecimalString | number,
  currency = 'INR',
  options?: { isMinorUnits?: boolean; locale?: string }
): string {
  const minor = options?.isMinorUnits
    ? typeof amount === 'number'
      ? amount
      : toMinorUnits(amount)
    : toMinorUnits(amount);

  if (!Number.isSafeInteger(minor)) {
    throw new Error('Monetary amount must resolve to a safe integer in minor units.');
  }

  const normalizedCurrency = currency.trim().toUpperCase() || 'INR';
  const locale = options?.locale ?? (normalizedCurrency === 'INR' ? 'en-IN' : 'en-US');

  const negative = minor < 0;
  const abs = Math.abs(minor);
  const whole = Math.floor(abs / 100);
  const frac = String(abs % 100).padStart(2, '0');
  const formattedWhole = new Intl.NumberFormat(locale, { maximumFractionDigits: 0 }).format(whole);
  const symbol = CURRENCY_SYMBOLS[normalizedCurrency] ?? `${normalizedCurrency} `;
  const prefix = negative && abs !== 0 ? '-' : '';

  return `${prefix}${symbol}${formattedWhole}.${frac}`;
}
