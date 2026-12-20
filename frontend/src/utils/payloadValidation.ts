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

function decodeOc1SmsPayload(rawText: string): string | null {
  if (rawText.startsWith('OCBLE1:')) {
    return rawText.slice(7).trim() || null;
  }
  if (!rawText.startsWith('OC1:')) return rawText;
  const body = rawText.slice(4).trim();
  if (!body) return null;
  const b64 = body.replace(/-/g, '+').replace(/_/g, '/');
  const padded = b64 + '='.repeat((4 - (b64.length % 4)) % 4);
  try {
    const binary = atob(padded);
    const bytes = new Uint8Array(binary.length);
    for (let i = 0; i < binary.length; i += 1) {
      bytes[i] = binary.charCodeAt(i);
    }
    return new TextDecoder().decode(bytes);
  } catch {
    return null;
  }
}

/**
 * Validates raw QR / pasted JSON / OC1 SMS text against either:
 * 1) A Receive Money payment request QR (`type: "OFFLINECASH_PAYMENT_REQUEST"`)
 * 2) An IncomingTransportPayload / OutgoingTransportEnvelope voucher
 */
export function parseAndValidateQrPayload(rawText: string): ParsedQrScanResult {
  const trimmed = rawText.trim();
  if (!trimmed) {
    return { ok: false, error: 'Payload is empty. Scan a QR code or paste JSON/SMS payload.' };
  }

  const isSms = trimmed.startsWith('OC1:');
  const isBlePacket = trimmed.startsWith('OCBLE1:');
  const jsonText = decodeOc1SmsPayload(trimmed);
  if (jsonText === null) {
    return {
      ok: false,
      error: isBlePacket
        ? 'Corrupted or invalid OCBLE1 Bluetooth packet.'
        : 'Corrupted or invalid OC1 SMS payload encoding.',
    };
  }

  let parsed: unknown;
  try {
    parsed = JSON.parse(jsonText);
  } catch {
    return {
      ok: false,
      error:
        'Invalid QR/SMS format. Expected an OfflineCash JSON payment voucher, request, or OC1 SMS payload.',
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
  const channel = isSms
    ? TransportChannel.SMS
    : isBlePacket
      ? TransportChannel.BLUETOOTH
      : channelRaw && VALID_CHANNELS.has(channelRaw)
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
