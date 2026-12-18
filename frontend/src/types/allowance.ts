import type { DecimalString, IsoTimestamp } from './wallet';

/** Lifecycle states of an authorised offline spending allowance (AllowanceStatus). */
export const AllowanceStatus = {
  ACTIVE: 'ACTIVE',
  EXHAUSTED: 'EXHAUSTED',
  EXPIRED: 'EXPIRED',
  REVOKED: 'REVOKED',
} as const;

export type AllowanceStatus = (typeof AllowanceStatus)[keyof typeof AllowanceStatus];

/** Authorised offline spending allowance stored on a local wallet (OfflineAllowance). */
export interface OfflineAllowance {
  allowance_id: string;
  wallet_id: string;
  currency: string;
  authorised_amount: DecimalString;
  remaining_amount: DecimalString;
  status: AllowanceStatus;
  issuer_reference: string | null;
  security_proof: string | null;
  is_simulated: boolean;
  issued_at: IsoTimestamp;
  expires_at: IsoTimestamp | null;
  created_at: IsoTimestamp;
  updated_at: IsoTimestamp;
}

/** Request to register an authorised offline allowance on a local wallet (GrantAllowanceRequest). */
export interface GrantAllowanceRequest {
  allowance_id: string;
  wallet_id: string;
  currency: string;
  authorised_amount: DecimalString;
  issued_at?: IsoTimestamp;
  expires_at?: IsoTimestamp | null;
  issuer_reference?: string | null;
  security_proof?: string | null;
  is_simulated?: boolean;
}

/** Authorised offline spending allowance payload issued by the backend (AuthorisedAllowancePayload). */
export interface AuthorisedAllowancePayload {
  allowance_id: string;
  wallet_id: string;
  currency: string;
  authorised_amount: DecimalString;
  issued_at: IsoTimestamp;
  expires_at: IsoTimestamp | null;
  issuer_reference: string | null;
  security_proof: string | null;
  is_simulated: boolean;
}
