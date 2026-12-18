import type { AuthorisedAllowancePayload } from './allowance';
import type { TransactionDirection, TransactionStatus } from './transaction';
import type { DecimalString, IsoTimestamp } from './wallet';

/** Purpose of a persistent queue item (offline_wallet.models.sync.QueueType). */
export const QueueType = {
  DELIVERY: 'DELIVERY',
  SYNC: 'SYNC',
  BACKEND_VALIDATION: 'BACKEND_VALIDATION',
} as const;

export type QueueType = (typeof QueueType)[keyof typeof QueueType];

/** Operational state of an item in the persistent queue (QueueStatus). */
export const QueueStatus = {
  PENDING: 'PENDING',
  IN_PROGRESS: 'IN_PROGRESS',
  SUBMITTED: 'SUBMITTED',
  FAILED: 'FAILED',
  COMPLETED: 'COMPLETED',
  DEAD_LETTER: 'DEAD_LETTER',
} as const;

export type QueueStatus = (typeof QueueStatus)[keyof typeof QueueStatus];

/** Persistent queue entry surviving restarts, disconnects, and retries (SyncQueueItem). */
export interface SyncQueueItem {
  queue_id: number | null;
  transaction_id: string;
  wallet_id: string;
  queue_type: QueueType;
  queue_status: QueueStatus;
  priority: number;
  retry_count: number;
  max_retries: number;
  next_retry_at: IsoTimestamp | null;
  last_attempt_at: IsoTimestamp | null;
  last_error: string | null;
  submission_batch_id: string | null;
  payload_snapshot_json: string | null;
  created_at: IsoTimestamp;
  updated_at: IsoTimestamp;
}

/** Frontend-friendly snapshot of wallet synchronization and queue health (SyncStatusSummary). */
export interface SyncStatusSummary {
  wallet_id: string;
  last_sync_at: IsoTimestamp | null;
  pending_delivery_count: number;
  pending_sync_count: number;
  submitted_count: number;
  failed_sync_count: number;
  awaiting_validation_count: number;
  incoming_provisional_count: number;
  disputed_count: number;
}

/** Summary of actions performed during crash/restart recovery (RecoveryReport). */
export interface RecoveryReport {
  wallet_id: string;
  rolled_back_unsigned_transactions: string[];
  reset_interrupted_sync_items: string[];
  expired_allowances: string[];
  expired_transactions: string[];
  consistency_ok: boolean;
  consistency_warnings: string[];
  recovered_at: IsoTimestamp;
}

/** Authoritative per-transaction decision returned by the backend (ReconciliationStatus). */
export const ReconciliationStatus = {
  VALIDATED: 'VALIDATED',
  SETTLEMENT_PENDING: 'SETTLEMENT_PENDING',
  SETTLED: 'SETTLED',
  REJECTED: 'REJECTED',
  DISPUTED: 'DISPUTED',
  EXPIRED: 'EXPIRED',
} as const;

export type ReconciliationStatus =
  (typeof ReconciliationStatus)[keyof typeof ReconciliationStatus];

/** Backend reconciliation outcome for a single transaction (ReconciliationItem). */
export interface ReconciliationItem {
  transaction_id: string;
  status: ReconciliationStatus;
  backend_reference: string | null;
  reason: string | null;
  release_allowance: boolean;
  settled_at: IsoTimestamp | null;
}

/** Canonical transaction payload exported to the backend for synchronization (SyncTransactionItem). */
export interface SyncTransactionItem {
  transaction_id: string;
  idempotency_key: string | null;
  direction: TransactionDirection;
  sender_wallet_id: string;
  receiver_wallet_id: string;
  amount: DecimalString;
  currency: string;
  status: TransactionStatus;
  signature: string | null;
  signer_device_id: string | null;
  payload_hash: string | null;
  created_at: IsoTimestamp;
  signed_at: IsoTimestamp | null;
  delivered_at: IsoTimestamp | null;
  expires_at: IsoTimestamp | null;
  metadata: Record<string, unknown>;
}

/** Idempotent synchronization batch submitted to the backend (SyncBatchRequest). */
export interface SyncBatchRequest {
  batch_id: string;
  wallet_id: string;
  idempotency_key: string;
  transactions: SyncTransactionItem[];
  submitted_at: IsoTimestamp;
}

/** Authoritative backend response for a synchronization batch (SyncBatchResponse). */
export interface SyncBatchResponse {
  batch_id: string;
  wallet_id: string;
  processed_at: IsoTimestamp;
  results: ReconciliationItem[];
  new_allowances: AuthorisedAllowancePayload[];
}
