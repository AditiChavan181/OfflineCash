import type {
  CreateOutgoingTransactionRequest,
  CreateWalletRequest,
  DeliveryReceipt,
  DeviceAttestationChallenge,
  DeviceAttestationResponse,
  DeviceRecord,
  IncomingTransactionResult,
  IncomingTransportPayload,
  OfflineAllowance,
  OutgoingTransactionResult,
  OutgoingTransportEnvelope,
  RecoveryReport,
  RegisterDeviceRequest,
  SignedApiHeaders,
  SignedOfflineTransaction,
  SyncBatchResponse,
  SyncQueueItem,
  SyncStatusSummary,
  TransactionDetail,
  TransactionDirection,
  TransactionRecord,
  TransactionStatus,
  TransportChannel,
  VerificationResult,
  WalletState,
} from '../types';
import type { DecimalString, IsoTimestamp } from '../types/wallet';

export type AdapterMode = 'mock' | 'http';

export interface TransactionHistoryFilter {
  statuses?: TransactionStatus[];
  direction?: TransactionDirection;
  limit?: number;
}

/**
 * Structured error thrown when a FastAPI security endpoint returns
 * {"error_code": ..., "detail": ...}.
 */
export class SecurityApiError extends Error {
  public readonly status: number;
  public readonly errorCode: string;

  constructor(status: number, errorCode: string, detail: string) {
    super(detail);
    this.name = 'SecurityApiError';
    this.status = status;
    this.errorCode = errorCode;
  }
}

/**
 * Explicit error raised by HttpOfflineCashAdapter for backend/wallet endpoints
 * that Person 1 has not implemented yet (backend/ currently contains only .gitkeep).
 */
export class UnimplementedBackendEndpointError extends Error {
  public readonly operation: string;
  public readonly plannedEndpoint: string;

  constructor(operation: string, plannedEndpoint: string) {
    super(
      `Backend endpoint for "${operation}" (${plannedEndpoint}) is not implemented yet. ` +
        `Person 1's backend/ module currently contains only a placeholder. Use VITE_API_MODE=mock for frontend development.`
    );
    this.name = 'UnimplementedBackendEndpointError';
    this.operation = operation;
    this.plannedEndpoint = plannedEndpoint;
  }
}

/**
 * Unified service contract bridging the React frontend with:
 * - Person 3's WalletEngine operations (offline-wallet)
 * - Person 4's Security endpoints (/security/v1/*)
 * - Person 1's Backend/Banking sync endpoints (pending implementation)
 */
export interface OfflineCashService {
  readonly mode: AdapterMode;

  // Wallet & Allowance Management (WalletEngine)
  createWallet(request: CreateWalletRequest): Promise<WalletState>;
  getWalletState(walletId: string): Promise<WalletState>;
  listAllowances(walletId: string): Promise<OfflineAllowance[]>;
  grantSimulatedAllowance(
    walletId: string,
    amount: DecimalString,
    options?: {
      currency?: string;
      allowanceId?: string;
      expiresAt?: IsoTimestamp | null;
      issuerReference?: string;
    }
  ): Promise<OfflineAllowance>;

  // Outgoing Offline Payments (WalletEngine + CommunicationInterface)
  createOutgoingTransaction(
    request: CreateOutgoingTransactionRequest
  ): Promise<OutgoingTransactionResult>;
  prepareOutgoingEnvelope(
    transactionId: string,
    channel?: TransportChannel
  ): Promise<OutgoingTransportEnvelope>;
  recordDeliveryReceipt(receipt: DeliveryReceipt): Promise<TransactionRecord>;

  // Incoming Offline Payments (WalletEngine)
  processIncomingTransaction(
    walletId: string,
    payload: IncomingTransportPayload
  ): Promise<IncomingTransactionResult>;
  confirmIncomingTransaction(
    walletId: string,
    transactionId: string
  ): Promise<TransactionRecord>;
  rejectIncomingTransaction(
    walletId: string,
    transactionId: string,
    reason?: string
  ): Promise<TransactionRecord>;

  // Queries & Lifecycle Inspection (WalletEngine)
  getTransactionHistory(
    walletId: string,
    filter?: TransactionHistoryFilter
  ): Promise<TransactionRecord[]>;
  getPendingTransactions(walletId: string): Promise<TransactionRecord[]>;
  getTransactionDetails(transactionId: string): Promise<TransactionDetail>;
  getQueueItems(walletId: string): Promise<SyncQueueItem[]>;

  // Synchronization & Recovery (WalletEngine + BackendInterface)
  getSyncStatus(walletId: string): Promise<SyncStatusSummary>;
  synchronize(walletId: string): Promise<SyncBatchResponse | null>;
  recoverWallet(walletId: string): Promise<RecoveryReport>;

  // Device Trust & Security Verification (/security/v1/*)
  registerDevice(request: RegisterDeviceRequest): Promise<DeviceRecord>;
  requestAttestationChallenge(deviceId: string): Promise<DeviceAttestationChallenge>;
  verifyAttestation(response: DeviceAttestationResponse): Promise<DeviceRecord>;
  verifySignedTransaction(
    signedTx: SignedOfflineTransaction,
    headers?: Partial<SignedApiHeaders>
  ): Promise<VerificationResult>;
}
