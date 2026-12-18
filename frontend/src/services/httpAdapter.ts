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
  SecurityErrorResponse,
  SignedApiHeaders,
  SignedOfflineTransaction,
  SyncBatchResponse,
  SyncQueueItem,
  SyncStatusSummary,
  TransactionDetail,
  TransactionRecord,
  TransportChannel,
  VerificationResult,
  WalletState,
} from '../types';
import type { DecimalString, IsoTimestamp } from '../types/wallet';
import {
  SecurityApiError,
  UnimplementedBackendEndpointError,
  type OfflineCashService,
  type TransactionHistoryFilter,
} from './offlineCashService';

/**
 * Typed FastAPI REST client for OfflineCash.
 *
 * Implemented endpoints (from origin/feature/person-4-security -> security_router):
 * - POST /security/v1/devices/register
 * - POST /security/v1/devices/{device_id}/attestation/challenge
 * - POST /security/v1/devices/attestation/verify
 * - POST /security/v1/transactions/verify
 *
 * Pending endpoints (Person 1's backend/ and local WalletEngine bridge are currently .gitkeep):
 * - Wallet CRUD, allowances, outgoing/incoming transaction lifecycle, sync batch & recovery.
 *   Those methods throw UnimplementedBackendEndpointError until Person 1 exposes FastAPI routes.
 */
export class HttpOfflineCashAdapter implements OfflineCashService {
  public readonly mode = 'http' as const;
  private readonly baseUrl: string;

  constructor(baseUrl = 'http://127.0.0.1:8000') {
    this.baseUrl = baseUrl.replace(/\/+$/, '');
  }

  private async requestJson<TResponse>(
    path: string,
    init?: RequestInit & { signedHeaders?: Partial<SignedApiHeaders> }
  ): Promise<TResponse> {
    const headers = new Headers(init?.headers);
    headers.set('Accept', 'application/json');
    if (init?.body && !headers.has('Content-Type')) {
      headers.set('Content-Type', 'application/json');
    }

    if (init?.signedHeaders) {
      for (const [key, value] of Object.entries(init.signedHeaders)) {
        if (value !== undefined) {
          headers.set(key, value);
        }
      }
    }

    const response = await fetch(`${this.baseUrl}${path}`, {
      ...init,
      headers,
      // Never allow browser HTTP cache or service worker to store sensitive financial payloads.
      cache: 'no-store',
    });

    if (!response.ok) {
      const payload = (await response.json().catch(() => null)) as
        | Partial<SecurityErrorResponse>
        | { detail?: string }
        | null;
      const errorCode =
        payload && 'error_code' in payload && typeof payload.error_code === 'string'
          ? payload.error_code
          : `HTTP_${response.status}`;
      const detail =
        payload && typeof payload.detail === 'string'
          ? payload.detail
          : response.statusText || 'Request failed';
      throw new SecurityApiError(response.status, errorCode, detail);
    }

    return (await response.json()) as TResponse;
  }

  // --- Implemented FastAPI Security Endpoints (/security/v1/*) ---

  public registerDevice(request: RegisterDeviceRequest): Promise<DeviceRecord> {
    return this.requestJson<DeviceRecord>('/security/v1/devices/register', {
      method: 'POST',
      body: JSON.stringify(request),
    });
  }

  public requestAttestationChallenge(deviceId: string): Promise<DeviceAttestationChallenge> {
    return this.requestJson<DeviceAttestationChallenge>(
      `/security/v1/devices/${encodeURIComponent(deviceId)}/attestation/challenge`,
      { method: 'POST' }
    );
  }

  public verifyAttestation(response: DeviceAttestationResponse): Promise<DeviceRecord> {
    return this.requestJson<DeviceRecord>('/security/v1/devices/attestation/verify', {
      method: 'POST',
      body: JSON.stringify(response),
    });
  }

  public verifySignedTransaction(
    signedTx: SignedOfflineTransaction,
    headers?: Partial<SignedApiHeaders>
  ): Promise<VerificationResult> {
    return this.requestJson<VerificationResult>('/security/v1/transactions/verify', {
      method: 'POST',
      body: JSON.stringify(signedTx),
      signedHeaders: headers,
    });
  }

  // --- Pending Backend / WalletEngine HTTP Endpoints (Person 1) ---

  public async createWallet(_request: CreateWalletRequest): Promise<WalletState> {
    throw new UnimplementedBackendEndpointError('createWallet', 'POST /wallet/v1/wallets');
  }

  public async getWalletState(_walletId: string): Promise<WalletState> {
    throw new UnimplementedBackendEndpointError(
      'getWalletState',
      'GET /wallet/v1/wallets/{wallet_id}'
    );
  }

  public async listAllowances(_walletId: string): Promise<OfflineAllowance[]> {
    throw new UnimplementedBackendEndpointError(
      'listAllowances',
      'GET /wallet/v1/wallets/{wallet_id}/allowances'
    );
  }

  public async grantSimulatedAllowance(
    _walletId: string,
    _amount: DecimalString,
    _options?: {
      currency?: string;
      allowanceId?: string;
      expiresAt?: IsoTimestamp | null;
      issuerReference?: string;
    }
  ): Promise<OfflineAllowance> {
    throw new UnimplementedBackendEndpointError(
      'grantSimulatedAllowance',
      'POST /wallet/v1/wallets/{wallet_id}/allowances/simulated'
    );
  }

  public async createOutgoingTransaction(
    _request: CreateOutgoingTransactionRequest
  ): Promise<OutgoingTransactionResult> {
    throw new UnimplementedBackendEndpointError(
      'createOutgoingTransaction',
      'POST /wallet/v1/transactions/outgoing'
    );
  }

  public async prepareOutgoingEnvelope(
    _transactionId: string,
    _channel?: TransportChannel
  ): Promise<OutgoingTransportEnvelope> {
    throw new UnimplementedBackendEndpointError(
      'prepareOutgoingEnvelope',
      'GET /wallet/v1/transactions/{transaction_id}/envelope'
    );
  }

  public async recordDeliveryReceipt(_receipt: DeliveryReceipt): Promise<TransactionRecord> {
    throw new UnimplementedBackendEndpointError(
      'recordDeliveryReceipt',
      'POST /wallet/v1/transactions/{transaction_id}/delivery-receipt'
    );
  }

  public async processIncomingTransaction(
    _walletId: string,
    _payload: IncomingTransportPayload
  ): Promise<IncomingTransactionResult> {
    throw new UnimplementedBackendEndpointError(
      'processIncomingTransaction',
      'POST /wallet/v1/wallets/{wallet_id}/transactions/incoming'
    );
  }

  public async confirmIncomingTransaction(
    _walletId: string,
    _transactionId: string
  ): Promise<TransactionRecord> {
    throw new UnimplementedBackendEndpointError(
      'confirmIncomingTransaction',
      'POST /wallet/v1/wallets/{wallet_id}/transactions/{transaction_id}/confirm'
    );
  }

  public async rejectIncomingTransaction(
    _walletId: string,
    _transactionId: string,
    _reason?: string
  ): Promise<TransactionRecord> {
    throw new UnimplementedBackendEndpointError(
      'rejectIncomingTransaction',
      'POST /wallet/v1/wallets/{wallet_id}/transactions/{transaction_id}/reject'
    );
  }

  public async getTransactionHistory(
    _walletId: string,
    _filter?: TransactionHistoryFilter
  ): Promise<TransactionRecord[]> {
    throw new UnimplementedBackendEndpointError(
      'getTransactionHistory',
      'GET /wallet/v1/wallets/{wallet_id}/transactions'
    );
  }

  public async getPendingTransactions(_walletId: string): Promise<TransactionRecord[]> {
    throw new UnimplementedBackendEndpointError(
      'getPendingTransactions',
      'GET /wallet/v1/wallets/{wallet_id}/transactions/pending'
    );
  }

  public async getTransactionDetails(_transactionId: string): Promise<TransactionDetail> {
    throw new UnimplementedBackendEndpointError(
      'getTransactionDetails',
      'GET /wallet/v1/transactions/{transaction_id}'
    );
  }

  public async getQueueItems(_walletId: string): Promise<SyncQueueItem[]> {
    throw new UnimplementedBackendEndpointError(
      'getQueueItems',
      'GET /wallet/v1/wallets/{wallet_id}/sync/queue'
    );
  }

  public async getSyncStatus(_walletId: string): Promise<SyncStatusSummary> {
    throw new UnimplementedBackendEndpointError(
      'getSyncStatus',
      'GET /wallet/v1/wallets/{wallet_id}/sync/status'
    );
  }

  public async synchronize(_walletId: string): Promise<SyncBatchResponse | null> {
    throw new UnimplementedBackendEndpointError(
      'synchronize',
      'POST /wallet/v1/wallets/{wallet_id}/sync'
    );
  }

  public async recoverWallet(_walletId: string): Promise<RecoveryReport> {
    throw new UnimplementedBackendEndpointError(
      'recoverWallet',
      'POST /wallet/v1/wallets/{wallet_id}/recover'
    );
  }
}
