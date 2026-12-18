import type { IsoTimestamp } from './wallet';

/** Security key role (offlinecash_security.schemas.KeyRole). */
export const KeyRole = {
  ISSUER: 'ISSUER',
  DEVICE: 'DEVICE',
  MERCHANT: 'MERCHANT',
  AUDIT: 'AUDIT',
} as const;

export type KeyRole = (typeof KeyRole)[keyof typeof KeyRole];

/** Security key status (offlinecash_security.schemas.KeyStatus). */
export const KeyStatus = {
  ACTIVE: 'ACTIVE',
  ROTATED: 'ROTATED',
  REVOKED: 'REVOKED',
} as const;

export type KeyStatus = (typeof KeyStatus)[keyof typeof KeyStatus];

/** Device trust status (offlinecash_security.schemas.DeviceStatus). */
export const DeviceStatus = {
  ACTIVE: 'ACTIVE',
  QUARANTINED: 'QUARANTINED',
  REVOKED: 'REVOKED',
} as const;

export type DeviceStatus = (typeof DeviceStatus)[keyof typeof DeviceStatus];

/** Double-spending assessment verdict (DoubleSpendVerdict). */
export const DoubleSpendVerdict = {
  CLEAR: 'CLEAR',
  SUSPECT_HOLD: 'SUSPECT_HOLD',
  CONFIRMED_DOUBLE_SPEND: 'CONFIRMED_DOUBLE_SPEND',
} as const;

export type DoubleSpendVerdict = (typeof DoubleSpendVerdict)[keyof typeof DoubleSpendVerdict];

/** Fraud risk action (FraudAction). */
export const FraudAction = {
  ALLOW: 'ALLOW',
  CHALLENGE: 'CHALLENGE',
  BLOCK_AND_QUARANTINE: 'BLOCK_AND_QUARANTINE',
} as const;

export type FraudAction = (typeof FraudAction)[keyof typeof FraudAction];

/** Risk level (RiskLevel). */
export const RiskLevel = {
  LOW: 'LOW',
  MEDIUM: 'MEDIUM',
  HIGH: 'HIGH',
  CRITICAL: 'CRITICAL',
} as const;

export type RiskLevel = (typeof RiskLevel)[keyof typeof RiskLevel];

/** Public metadata for a managed Ed25519 key (never includes private bytes). */
export interface KeyMetadata {
  kid: string;
  owner_id: string;
  role: KeyRole;
  public_key_b64: string;
  status: KeyStatus;
  created_at: IsoTimestamp;
  expires_at: IsoTimestamp | null;
  revoked_at: IsoTimestamp | null;
  revocation_reason: string | null;
  replaced_by_kid: string | null;
}

/** Registered device bound to an Ed25519 public key and hardware fingerprint (DeviceRecord). */
export interface DeviceRecord {
  device_id: string;
  wallet_id: string;
  public_key_b64: string;
  kid: string;
  fingerprint_hash: string;
  status: DeviceStatus;
  registered_at: IsoTimestamp;
  last_seen_at: IsoTimestamp | null;
  attestation_verified_at: IsoTimestamp | null;
  quarantine_reason: string | null;
  is_rooted_or_tampered: boolean;
}

/** One-time CSPRNG challenge issued to prove possession of a device key (DeviceAttestationChallenge). */
export interface DeviceAttestationChallenge {
  challenge_id: string;
  device_id: string;
  nonce_b64: string;
  issued_at: IsoTimestamp;
  expires_at: IsoTimestamp;
}

/** Signed device attestation proof returned by the client device (DeviceAttestationResponse). */
export interface DeviceAttestationResponse {
  challenge_id: string;
  device_id: string;
  nonce_b64: string;
  fingerprint_hash: string;
  device_clock: IsoTimestamp;
  is_rooted_or_tampered: boolean;
  signature_b64: string;
}

/** Canonical signed payload authorizing bounded offline spending (OfflineAllowancePayload). */
export interface OfflineAllowancePayload {
  allowance_id: string;
  wallet_id: string;
  device_id: string;
  allowance_epoch: number;
  currency: string;
  max_total_minor: number;
  max_tx_minor: number;
  issued_at: IsoTimestamp;
  expires_at: IsoTimestamp;
  issuer_kid: string;
}

/** Offline allowance certificate signed by the issuing authority (SignedOfflineAllowance). */
export interface SignedOfflineAllowance {
  payload: OfflineAllowancePayload;
  signature_b64: string;
}

/** Canonical payload for an offline P2P / merchant payment voucher (OfflineTransactionPayload). */
export interface OfflineTransactionPayload {
  tx_id: string;
  wallet_id: string;
  device_id: string;
  recipient_id: string;
  allowance_id: string;
  allowance_epoch: number;
  spend_seq: number;
  amount_minor: number;
  currency: string;
  nonce: string;
  prev_tx_hash: string;
  created_at: IsoTimestamp;
  signer_kid: string;
}

/** Signed offline transaction accompanied by its authorizing allowance token (SignedOfflineTransaction). */
export interface SignedOfflineTransaction {
  payload: OfflineTransactionPayload;
  signature_b64: string;
  allowance: SignedOfflineAllowance;
}

/** Structured fraud risk evaluation result (FraudAssessment). */
export interface FraudAssessment {
  score: number;
  risk_level: RiskLevel;
  action: FraudAction;
  triggered_rules: string[];
  details: Record<string, unknown>;
}

/** Double-spending evaluation result during offline sync or validation (DoubleSpendAssessment). */
export interface DoubleSpendAssessment {
  verdict: DoubleSpendVerdict;
  reason: string;
  conflicting_tx_ids: string[];
  cumulative_spent_minor: number;
  allowance_limit_minor: number;
}

/** Unified output of the SecurityEngine offline transaction verification pipeline (VerificationResult). */
export interface VerificationResult {
  accepted: boolean;
  tx_id: string;
  tx_hash: string;
  remaining_allowance_minor: number;
  double_spend: DoubleSpendAssessment;
  fraud: FraudAssessment;
  audit_entry_hash: string;
}

/** Tamper-evident hash-chained audit record (AuditLogEntry). */
export interface AuditLogEntry {
  seq: number;
  timestamp: IsoTimestamp;
  event_type: string;
  actor_id: string;
  outcome: string;
  details: Record<string, unknown>;
  prev_entry_hash: string;
  entry_hash: string;
}

/** FastAPI POST /security/v1/devices/register body. */
export interface RegisterDeviceRequest {
  device_id: string;
  wallet_id: string;
  public_key_b64: string;
  device_fingerprint: string;
  is_rooted_or_tampered?: boolean;
}

/** FastAPI POST /security/v1/allowances/issue body. */
export interface IssueAllowanceRequest {
  allowance_id: string;
  wallet_id: string;
  device_id: string;
  allowance_epoch: number;
  issuer_kid: string;
  max_total_minor: number;
  max_tx_minor: number;
  currency?: string;
  ttl_seconds?: number | null;
}

/** FastAPI POST /security/v1/keys body. */
export interface CreateKeyRequest {
  owner_id: string;
  role?: KeyRole;
  ttl_seconds?: number | null;
}

/** FastAPI POST revoke endpoint request body. */
export interface RevokeRequest {
  reason?: string;
}

/** FastAPI GET /security/v1/audit/verify response. */
export interface AuditVerificationResponse {
  valid: boolean;
  verified_entries: number;
}

/** Error codes emitted by offlinecash_security.exceptions.SecurityError subclasses. */
export const SecurityErrorCode = {
  CANONICALIZATION_ERROR: 'CANONICALIZATION_ERROR',
  CRYPTOGRAPHY_ERROR: 'CRYPTOGRAPHY_ERROR',
  INVALID_SIGNATURE: 'INVALID_SIGNATURE',
  KEY_MANAGEMENT_ERROR: 'KEY_MANAGEMENT_ERROR',
  DEVICE_SECURITY_ERROR: 'DEVICE_SECURITY_ERROR',
  ALLOWANCE_VIOLATION: 'ALLOWANCE_VIOLATION',
  FRAUD_BLOCKED: 'FRAUD_BLOCKED',
  REPLAY_DETECTED: 'REPLAY_DETECTED',
  DOUBLE_SPEND_DETECTED: 'DOUBLE_SPEND_DETECTED',
  AUDIT_INTEGRITY_ERROR: 'AUDIT_INTEGRITY_ERROR',
} as const;

export type SecurityErrorCode = (typeof SecurityErrorCode)[keyof typeof SecurityErrorCode];

/** Structured error payload returned by create_security_app's SecurityError handler. */
export interface SecurityErrorResponse {
  error_code: SecurityErrorCode | string;
  detail: string;
}

/**
 * Headers required by offlinecash_security.api.dependencies.require_signed_api_request.
 * Signature covers canonical JSON of {method, path, device_id, wallet_id, timestamp, nonce, body_sha256}
 * (plus "query" when query string is non-empty) under domain API_REQUEST.
 */
export interface SignedApiHeaders {
  'X-Device-Id': string;
  'X-Wallet-Id': string;
  'X-Device-Key-Id': string;
  'X-Request-Timestamp': IsoTimestamp;
  'X-Request-Nonce': string;
  'X-Request-Signature': string;
}
