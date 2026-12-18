import type { IsoTimestamp } from './wallet';

export interface AuthUser {
  id: string;
  email: string;
  phone: string | null;
  full_name: string;
  role: string;
  status: string;
  created_at: IsoTimestamp;
}

export interface TokenResponse {
  access_token: string;
  refresh_token: string;
  token_type: string;
  expires_in_seconds: number;
  user: AuthUser;
}

export interface BackendWallet {
  id: string;
  user_id: string;
  currency: string;
  status: string;
  available_minor: number;
  reserved_minor: number;
  ledger_balance_minor: number;
  next_allowance_epoch: number;
  created_at: IsoTimestamp;
  updated_at: IsoTimestamp;
}

export interface BackendWalletBalance {
  wallet_id: string;
  currency: string;
  available_minor: number;
  reserved_minor: number;
  ledger_balance_minor: number;
  status: string;
  updated_at: IsoTimestamp;
}

export interface BackendWalletHistoryItem {
  tx_id: string;
  tx_type: string;
  direction: 'DEBIT' | 'CREDIT' | 'INTERNAL';
  counterparty_wallet_id: string | null;
  amount_minor: number;
  currency: string;
  status: string;
  failure_code: string | null;
  failure_reason: string | null;
  created_at: IsoTimestamp;
  settled_at: IsoTimestamp | null;
}

export interface LinkedBankAccount {
  id: string;
  user_id: string;
  wallet_id: string;
  provider_code: string;
  masked_account: string;
  bank_name: string;
  routing_code: string;
  status: string;
  last_synced_at: IsoTimestamp | null;
  created_at: IsoTimestamp;
}

export interface LocalDeviceBinding {
  device_id: string;
  wallet_id: string;
  kid: string;
  public_key_b64: string;
  fingerprint_hash: string;
  status: string;
}
