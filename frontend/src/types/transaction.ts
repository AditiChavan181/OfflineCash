import type { DecimalString, IsoTimestamp } from './wallet';

/** Project-wide shared offline transaction statuses (all 12 values from offline_wallet). */
export const TransactionStatus = {
  CREATED: 'CREATED',
  SIGNED: 'SIGNED',
  DELIVERED: 'DELIVERED',
  PROVISIONAL: 'PROVISIONAL',
  OFFLINE_ACCEPTED: 'OFFLINE_ACCEPTED',
  SYNC_PENDING: 'SYNC_PENDING',
  VALIDATED: 'VALIDATED',
  SETTLEMENT_PENDING: 'SETTLEMENT_PENDING',
  SETTLED: 'SETTLED',
  REJECTED: 'REJECTED',
  EXPIRED: 'EXPIRED',
  DISPUTED: 'DISPUTED',
} as const;

export type TransactionStatus = (typeof TransactionStatus)[keyof typeof TransactionStatus];

/** Direction of the transaction relative to the local wallet. */
export const TransactionDirection = {
  OUTGOING: 'OUTGOING',
  INCOMING: 'INCOMING',
} as const;

export type TransactionDirection =
  (typeof TransactionDirection)[keyof typeof TransactionDirection];

/** Offline communication transport channels (managed by communication module). */
export const TransportChannel = {
  QR: 'QR',
  BLUETOOTH: 'BLUETOOTH',
  NFC: 'NFC',
  SMS: 'SMS',
  UNKNOWN: 'UNKNOWN',
} as const;

export type TransportChannel = (typeof TransportChannel)[keyof typeof TransportChannel];

/** Tracks how much an outgoing transaction reserved from a specific allowance. */
export interface AllowanceAllocation {
  allowance_id: string;
  amount: DecimalString;
}

/** Validated input to initiate an outgoing offline transaction (CreateOutgoingTransactionRequest). */
export interface CreateOutgoingTransactionRequest {
  sender_wallet_id: string;
  receiver_wallet_id: string;
  amount: DecimalString;
  currency?: string;
  description?: string | null;
  expires_at?: IsoTimestamp | null;
  ttl_seconds?: number | null;
  transport_channel?: TransportChannel;
  idempotency_key?: string | null;
  metadata?: Record<string, unknown>;
}

/** Persistent offline transaction entity (TransactionRecord). */
export interface TransactionRecord {
  transaction_id: string;
  idempotency_key: string | null;
  wallet_id: string;
  direction: TransactionDirection;
  sender_wallet_id: string;
  receiver_wallet_id: string;
  amount: DecimalString;
  currency: string;
  description: string | null;
  status: TransactionStatus;
  allowance_id: string | null;
  allowance_allocations: AllowanceAllocation[];
  transport_channel: TransportChannel;
  payload_hash: string | null;
  signature: string | null;
  signer_device_id: string | null;
  signed_at: IsoTimestamp | null;
  expires_at: IsoTimestamp | null;
  delivered_at: IsoTimestamp | null;
  synced_at: IsoTimestamp | null;
  settled_at: IsoTimestamp | null;
  failure_reason: string | null;
  backend_reference: string | null;
  metadata: Record<string, unknown>;
  created_at: IsoTimestamp;
  updated_at: IsoTimestamp;
}

/** Audit trail entry for every transaction status transition (TransactionStatusHistoryEntry). */
export interface TransactionStatusHistoryEntry {
  history_id: number | null;
  transaction_id: string;
  from_status: TransactionStatus | null;
  to_status: TransactionStatus;
  reason: string | null;
  actor: string;
  metadata: Record<string, unknown>;
  created_at: IsoTimestamp;
}

/** Transaction record paired with its complete status transition history (TransactionDetail). */
export interface TransactionDetail {
  transaction: TransactionRecord;
  status_history: TransactionStatusHistoryEntry[];
}

/** Result returned when initiating an outgoing transaction (OutgoingTransactionResult). */
export interface OutgoingTransactionResult {
  transaction: TransactionRecord;
  is_duplicate: boolean;
  ready_for_delivery: boolean;
}

/** Result returned when processing an incoming transaction payload (IncomingTransactionResult). */
export interface IncomingTransactionResult {
  transaction: TransactionRecord | null;
  accepted: boolean;
  is_duplicate: boolean;
  status: TransactionStatus;
  reason: string | null;
}
