import { TransactionStatus, TransportChannel } from '../types';
import type { IncomingTransportPayload } from '../types';
import { fromMinorUnits, toMinorUnits } from './money';

export interface PaymentRequestQrData {
  kind: 'PAYMENT_REQUEST';
  wallet_id: string;
  amount?: string;
  currency?: string;
  description?: string;
}

export interface IncomingEnvelopeQrData {
  kind: 'INCOMING_TRANSACTION';
  payload: IncomingTransportPayload;
}

export type ParsedQrScanResult =
  | { ok: true; data: PaymentRequestQrData | IncomingEnvelopeQrData }
  | { ok: false; error: string };

const VALID_CHANNELS = new Set<string>(Object.values(TransportChannel));

function asNonEmptyString(val: unknown): string | null {
  if (typeof val !== 'string') return null;
  const trimmed = val.trim();
  return trimmed.length > 0 ? trimmed : null;
}

function normalizeIso(val: unknown): string | null {
  if (typeof val !== 'string') return null;
  const trimmed = val.trim();
  if (!trimmed) return null;
  const ts = Date.parse(trimmed);
  if (Number.isNaN(ts)) return null;
  return new Date(ts).toISOString();
}

/**
 * Validates raw QR / pasted JSON text against either:
 * 1) A Receive Money payment request QR (`type: "OFFLINECASH_PAYMENT_REQUEST"`)
 * 2) An IncomingTransportPayload / OutgoingTransportEnvelope voucher
 */
export function parseAndValidateQrPayload(rawText: string): ParsedQrScanResult {
  const trimmed = rawText.trim();
  if (!trimmed) {
    return { ok: false, error: 'Payload is empty. Scan a QR code or paste JSON payload.' };
  }

  let parsed: unknown;
  try {
    parsed = JSON.parse(trimmed);
  } catch {
    return {
      ok: false,
      error: 'Invalid QR format. Expected an OfflineCash JSON payment voucher or request.',
    };
  }

  if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
    return { ok: false, error: 'Payload must be a JSON object.' };
  }

  const obj = parsed as Record<string, unknown>;

  if (obj.type === 'OFFLINECASH_PAYMENT_REQUEST') {
    const walletId = asNonEmptyString(obj.wallet_id);
    if (!walletId) {
      return { ok: false, error: 'Payment request QR is missing a valid wallet_id.' };
    }
    let formattedAmount: string | undefined;
    if (obj.amount !== undefined && obj.amount !== null && obj.amount !== '') {
      if (typeof obj.amount === 'number') {
        return {
          ok: false,
          error: 'Payment request amount must be an exact decimal string (floats are rejected).',
        };
      }
      try {
        const minor = toMinorUnits(String(obj.amount));
        if (minor <= 0) {
          return { ok: false, error: 'Requested amount must be greater than zero.' };
        }
        formattedAmount = fromMinorUnits(minor);
      } catch (err) {
        return {
          ok: false,
          error: err instanceof Error ? err.message : 'Invalid payment request amount.',
        };
      }
    }

    return {
      ok: true,
      data: {
        kind: 'PAYMENT_REQUEST',
        wallet_id: walletId,
        amount: formattedAmount,
        currency: asNonEmptyString(obj.currency)?.toUpperCase() ?? 'INR',
        description: asNonEmptyString(obj.description) ?? undefined,
      },
    };
  }

  const transactionId = asNonEmptyString(obj.transaction_id);
  const senderWalletId = asNonEmptyString(obj.sender_wallet_id);
  const receiverWalletId = asNonEmptyString(obj.receiver_wallet_id);
  const signature = asNonEmptyString(obj.signature);
  const currency = asNonEmptyString(obj.currency)?.toUpperCase() ?? null;
  const createdAt = normalizeIso(obj.created_at);

  if (!transactionId || !senderWalletId || !receiverWalletId || !signature || !currency || !createdAt) {
    return {
      ok: false,
      error:
        'Missing required transaction fields (transaction_id, sender_wallet_id, receiver_wallet_id, amount, currency, signature, created_at).',
    };
  }

  if (typeof obj.amount !== 'string' && typeof obj.amount !== 'bigint') {
    return {
      ok: false,
      error: 'Transaction amount must be an exact decimal string (e.g. "250.00").',
    };
  }

  let normalizedAmount: string;
  try {
    const minor = toMinorUnits(obj.amount);
    if (minor <= 0) {
      return { ok: false, error: 'Transaction amount must be greater than zero.' };
    }
    normalizedAmount = fromMinorUnits(minor);
  } catch (err) {
    return {
      ok: false,
      error: err instanceof Error ? err.message : 'Invalid transaction amount.',
    };
  }

  const channelRaw = asNonEmptyString(obj.channel)?.toUpperCase();
  const channel =
    channelRaw && VALID_CHANNELS.has(channelRaw)
      ? (channelRaw as TransportChannel)
      : TransportChannel.QR;

  const expiresAt =
    obj.expires_at === undefined || obj.expires_at === null ? null : normalizeIso(obj.expires_at);
  if (obj.expires_at !== undefined && obj.expires_at !== null && expiresAt === null) {
    return { ok: false, error: 'Invalid expires_at timestamp in payload.' };
  }

  const signedAt =
    obj.signed_at === undefined || obj.signed_at === null ? null : normalizeIso(obj.signed_at);

  return {
    ok: true,
    data: {
      kind: 'INCOMING_TRANSACTION',
      payload: {
        transaction_id: transactionId,
        sender_wallet_id: senderWalletId,
        receiver_wallet_id: receiverWalletId,
        amount: normalizedAmount,
        currency,
        description: asNonEmptyString(obj.description),
        signature,
        signer_device_id: asNonEmptyString(obj.signer_device_id),
        payload_hash: asNonEmptyString(obj.payload_hash),
        created_at: createdAt,
        signed_at: signedAt,
        expires_at: expiresAt,
        channel,
        metadata:
          obj.metadata && typeof obj.metadata === 'object' && !Array.isArray(obj.metadata)
            ? (obj.metadata as Record<string, unknown>)
            : {},
      },
    },
  };
}

export function isTerminalStatus(status: TransactionStatus): boolean {
  return (
    status === TransactionStatus.SETTLED ||
    status === TransactionStatus.REJECTED ||
    status === TransactionStatus.EXPIRED
  );
}
