/**
 * Exact 2-decimal monetary string representation (e.g., "300.00") matching
 * offline-wallet's Pydantic Decimal serialization. Never use JS floats.
 */
export type DecimalString = string;

/** UTC ISO-8601 timestamp string. */
export type IsoTimestamp = string;

/** Operational state of a local wallet (offline_wallet.models.wallet.WalletStatus). */
export const WalletStatus = {
  ACTIVE: 'ACTIVE',
  SUSPENDED: 'SUSPENDED',
  LOCKED: 'LOCKED',
} as const;

export type WalletStatus = (typeof WalletStatus)[keyof typeof WalletStatus];

/** Payload to initialize a local offline wallet (CreateWalletRequest). */
export interface CreateWalletRequest {
  wallet_id: string;
  currency?: string;
  owner_id?: string | null;
  device_id?: string | null;
}

/** Payload shared with backend when registering/syncing a wallet profile. */
export interface WalletRegistrationPayload {
  wallet_id: string;
  owner_id?: string | null;
  device_id?: string | null;
  currency: string;
}

/**
 * Full local wallet state distinguishing allowance, provisional, pending,
 * and settled funds (offline_wallet.models.wallet.WalletState).
 */
export interface WalletState {
  wallet_id: string;
  owner_id: string | null;
  device_id: string | null;
  currency: string;
  authorised_offline_allowance: DecimalString;
  available_offline_balance: DecimalString;
  total_offline_spending: DecimalString;
  total_incoming_provisional: DecimalString;
  total_outgoing_pending: DecimalString;
  settled_incoming_total: DecimalString;
  settled_outgoing_total: DecimalString;
  status: WalletStatus;
  last_sync_at: IsoTimestamp | null;
  version: number;
  created_at: IsoTimestamp;
  updated_at: IsoTimestamp;
}
