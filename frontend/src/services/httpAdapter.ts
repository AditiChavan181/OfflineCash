import type {
  AuthUser,
  BackendWallet,
  BackendWalletBalance,
  BackendWalletHistoryItem,
  CreateOutgoingTransactionRequest,
  CreateWalletRequest,
  DeliveryReceipt,
  DeviceAttestationChallenge,
  DeviceAttestationResponse,
  DeviceRecord,
  IncomingTransactionResult,
  IncomingTransportPayload,
  LinkedBankAccount,
  LocalDeviceBinding,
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
  TokenResponse,
  TransactionDetail,
  TransactionRecord,
  TransportChannel,
  VerificationResult,
  WalletState,
} from '../types';
import type { DecimalString, IsoTimestamp } from '../types/wallet';
import {
  SecurityApiError,
  type OfflineCashService,
  type TransactionHistoryFilter,
} from './offlineCashService';
import { fetchWithTimeout, probeServiceHealth } from '../utils/connectivity';

const TOKEN_STORAGE_KEY = 'offlinecash.session.tokens.v1';

interface StoredTokens {
  access_token: string;
  refresh_token: string;
}

function readStoredTokens(): StoredTokens | null {
  try {
    if (typeof sessionStorage === 'undefined') return null;
    const raw = sessionStorage.getItem(TOKEN_STORAGE_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as Partial<StoredTokens>;
    if (typeof parsed.access_token === 'string' && typeof parsed.refresh_token === 'string') {
      return { access_token: parsed.access_token, refresh_token: parsed.refresh_token };
    }
    return null;
  } catch {
    return null;
  }
}

function writeStoredTokens(tokens: StoredTokens | null): void {
  try {
    if (typeof sessionStorage === 'undefined') return;
    if (!tokens) {
      sessionStorage.removeItem(TOKEN_STORAGE_KEY);
    } else {
      sessionStorage.setItem(TOKEN_STORAGE_KEY, JSON.stringify(tokens));
    }
  } catch {
    // Ignore storage errors in restricted environments
  }
}

/**
 * Full-stack HTTP adapter connecting the React frontend with:
 * - Backend authoritative API (/api/v1/*) for auth, wallets, banking, online P2P, and authoritative history
 * - Local Device Wallet Agent (/wallet/v1/*) for WalletEngine, local SQLite state, encrypted device keys, QR/SMS, and sync
 */
export class HttpOfflineCashAdapter implements OfflineCashService {
  public readonly mode = 'http' as const;
  private readonly apiBaseUrl: string;
  private readonly walletBaseUrl: string;
  private tokens: StoredTokens | null;

  constructor(
    apiBaseUrl = 'http://127.0.0.1:8000',
    walletBaseUrl = 'http://127.0.0.1:8001'
  ) {
    this.apiBaseUrl = apiBaseUrl.replace(/\/+$/, '');
    this.walletBaseUrl = walletBaseUrl.replace(/\/+$/, '');
    this.tokens = readStoredTokens();
  }

  public hasSessionTokens(): boolean {
    return Boolean(this.tokens?.access_token);
  }

  public async checkBackendHealth(timeoutMs?: number, signal?: AbortSignal): Promise<boolean> {
    return probeServiceHealth(`${this.apiBaseUrl}/health`, { timeoutMs, signal });
  }

  public async checkWalletAgentHealth(timeoutMs?: number, signal?: AbortSignal): Promise<boolean> {
    return probeServiceHealth(`${this.walletBaseUrl}/wallet/v1/health`, { timeoutMs, signal });
  }

  private setTokens(tokens: StoredTokens | null): void {
    this.tokens = tokens;
    writeStoredTokens(tokens);
  }

  private async parseError(response: Response): Promise<SecurityApiError> {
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
    return new SecurityApiError(response.status, errorCode, detail);
  }

  private async requestBackend<TResponse>(
    path: string,
    init?: RequestInit & { signedHeaders?: Partial<SignedApiHeaders>; skipAuthRefresh?: boolean }
  ): Promise<TResponse> {
    const doFetch = async (token?: string) => {
      const headers = new Headers(init?.headers);
      headers.set('Accept', 'application/json');
      if (init?.body && !headers.has('Content-Type')) {
        headers.set('Content-Type', 'application/json');
      }
      if (token) {
        headers.set('Authorization', `Bearer ${token}`);
      }
      if (init?.signedHeaders) {
        for (const [key, value] of Object.entries(init.signedHeaders)) {
          if (value !== undefined) {
            headers.set(key, value);
          }
        }
      }
      return fetchWithTimeout(`${this.apiBaseUrl}${path}`, {
        ...init,
        headers,
        cache: 'no-store',
        timeoutMs: 10_000,
      });
    };

    let response: Response;
    try {
      response = await doFetch(this.tokens?.access_token);
      if (response.status === 401 && !init?.skipAuthRefresh && this.tokens?.refresh_token) {
        const refreshed = await this.tryRefreshSession();
        if (refreshed) {
          response = await doFetch(this.tokens?.access_token);
        }
      }
    } catch {
      throw new SecurityApiError(
        503,
        'BACKEND_UNREACHABLE',
        `Central Backend (${this.apiBaseUrl}) is not reachable or timed out.`
      );
    }

    if (!response.ok) {
      throw await this.parseError(response);
    }

    if (response.status === 204) {
      return undefined as TResponse;
    }
    return (await response.json()) as TResponse;
  }

  private async requestWalletAgent<TResponse>(
    path: string,
    init?: RequestInit
  ): Promise<TResponse> {
    const headers = new Headers(init?.headers);
    headers.set('Accept', 'application/json');
    if (init?.body && !headers.has('Content-Type')) {
      headers.set('Content-Type', 'application/json');
    }

    let response: Response;
    try {
      response = await fetchWithTimeout(`${this.walletBaseUrl}${path}`, {
        ...init,
        headers,
        cache: 'no-store',
        timeoutMs: 10_000,
      });
    } catch {
      throw new SecurityApiError(
        503,
        'WALLET_AGENT_UNREACHABLE',
        `Local Wallet Agent (${this.walletBaseUrl}) is not reachable. Start it to enable offline wallet signing and SQLite persistence.`
      );
    }

    if (!response.ok) {
      throw await this.parseError(response);
    }
    if (response.status === 204) {
      return undefined as TResponse;
    }
    return (await response.json()) as TResponse;
  }

  private async tryRefreshSession(): Promise<boolean> {
    if (!this.tokens?.refresh_token) return false;
    try {
      const resp = await fetchWithTimeout(`${this.apiBaseUrl}/api/v1/auth/refresh`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', Accept: 'application/json' },
        body: JSON.stringify({ refresh_token: this.tokens.refresh_token }),
        cache: 'no-store',
        timeoutMs: 8_000,
      });
      if (!resp.ok) {
        this.setTokens(null);
        return false;
      }
      const data = (await resp.json()) as TokenResponse;
      this.setTokens({ access_token: data.access_token, refresh_token: data.refresh_token });
      await this.bindWalletAgentSession().catch(() => {});
      return true;
    } catch {
      return false;
    }
  }

  public async bindWalletAgentSession(): Promise<void> {
    if (!this.tokens?.access_token) return;
    await this.requestWalletAgent('/wallet/v1/session', {
      method: 'POST',
      body: JSON.stringify({
        access_token: this.tokens.access_token,
        refresh_token: this.tokens.refresh_token,
        backend_url: this.apiBaseUrl,
      }),
    });
  }

  // --- Backend Authentication & Session (/api/v1/auth/*) ---

  public async register(params: {
    email: string;
    full_name: string;
    password: string;
    phone?: string | null;
    role?: 'USER' | 'MERCHANT';
  }): Promise<TokenResponse> {
    const res = await this.requestBackend<TokenResponse>('/api/v1/auth/register', {
      method: 'POST',
      skipAuthRefresh: true,
      body: JSON.stringify({
        email: params.email,
        full_name: params.full_name,
        password: params.password,
        phone: params.phone || null,
        role: params.role ?? 'USER',
      }),
    });
    this.setTokens({ access_token: res.access_token, refresh_token: res.refresh_token });
    await this.bindWalletAgentSession().catch(() => {});
    return res;
  }

  public async login(email: string, password: string): Promise<TokenResponse> {
    const res = await this.requestBackend<TokenResponse>('/api/v1/auth/login', {
      method: 'POST',
      skipAuthRefresh: true,
      body: JSON.stringify({ email, password }),
    });
    this.setTokens({ access_token: res.access_token, refresh_token: res.refresh_token });
    await this.bindWalletAgentSession().catch(() => {});
    return res;
  }

  public async logout(): Promise<void> {
    const refresh = this.tokens?.refresh_token;
    if (refresh) {
      await this.requestBackend('/api/v1/auth/logout', {
        method: 'POST',
        skipAuthRefresh: true,
        body: JSON.stringify({ refresh_token: refresh }),
      }).catch(() => {});
    }
    this.setTokens(null);
    await this.requestWalletAgent('/wallet/v1/session/clear', { method: 'POST' }).catch(() => {});
  }

  public getMe(): Promise<AuthUser> {
    return this.requestBackend<AuthUser>('/api/v1/auth/me');
  }

  // --- Backend Authoritative Wallets, Banking & Online Transfers (/api/v1/*) ---

  public listBackendWallets(): Promise<BackendWallet[]> {
    return this.requestBackend<BackendWallet[]>('/api/v1/wallets');
  }

  public createBackendWallet(currency = 'INR'): Promise<BackendWallet> {
    return this.requestBackend<BackendWallet>('/api/v1/wallets', {
      method: 'POST',
      body: JSON.stringify({ currency }),
    });
  }

  public getBackendBalance(walletId: string): Promise<BackendWalletBalance> {
    return this.requestBackend<BackendWalletBalance>(
      `/api/v1/wallets/${encodeURIComponent(walletId)}/balance`
    );
  }

  public getBackendHistory(walletId: string, limit = 100): Promise<BackendWalletHistoryItem[]> {
    return this.requestBackend<BackendWalletHistoryItem[]>(
      `/api/v1/wallets/${encodeURIComponent(walletId)}/history?limit=${limit}`
    );
  }

  public listBankAccounts(): Promise<LinkedBankAccount[]> {
    return this.requestBackend<LinkedBankAccount[]>('/api/v1/bank/accounts');
  }

  public linkBankAccount(params: {
    wallet_id: string;
    external_account_ref: string;
    account_number_last4: string;
    bank_name: string;
    routing_code: string;
  }): Promise<LinkedBankAccount> {
    return this.requestBackend<LinkedBankAccount>('/api/v1/bank/accounts/link', {
      method: 'POST',
      body: JSON.stringify(params),
    });
  }

  public depositFromBank(params: {
    linked_bank_account_id: string;
    amount_minor: number;
    currency: string;
    idempotency_key: string;
  }): Promise<unknown> {
    return this.requestBackend('/api/v1/bank/deposit', {
      method: 'POST',
      body: JSON.stringify(params),
    });
  }

  public onlineTransfer(params: {
    sender_wallet_id: string;
    recipient_wallet_id: string;
    amount_minor: number;
    currency: string;
    idempotency_key: string;
    note?: string | null;
  }): Promise<unknown> {
    return this.requestBackend('/api/v1/transactions/online', {
      method: 'POST',
      body: JSON.stringify(params),
    });
  }

  public listWalletDevices(walletId: string): Promise<DeviceRecord[]> {
    return this.requestBackend<DeviceRecord[]>(
      `/api/v1/devices?wallet_id=${encodeURIComponent(walletId)}`
    );
  }

  // --- Local Wallet Agent Device & Allowance Operations (/wallet/v1/*) ---

  public provisionLocalDevice(walletId: string, deviceId?: string): Promise<DeviceRecord> {
    return this.requestWalletAgent<DeviceRecord>('/wallet/v1/devices/provision', {
      method: 'POST',
      body: JSON.stringify({
        wallet_id: walletId,
        ...(deviceId ? { device_id: deviceId } : {}),
      }),
    });
  }

  public getLocalDevice(walletId: string): Promise<LocalDeviceBinding> {
    return this.requestWalletAgent<LocalDeviceBinding>(
      `/wallet/v1/wallets/${encodeURIComponent(walletId)}/device`
    );
  }

  public reserveAuthorisedAllowance(
    walletId: string,
    maxTotalMinor: number,
    maxTxMinor: number,
    ttlSeconds = 86400,
    idempotencyKey?: string
  ): Promise<OfflineAllowance> {
    return this.requestWalletAgent<OfflineAllowance>(
      `/wallet/v1/wallets/${encodeURIComponent(walletId)}/allowances/reserve`,
      {
        method: 'POST',
        body: JSON.stringify({
          max_total_minor: maxTotalMinor,
          max_tx_minor: maxTxMinor,
          ttl_seconds: ttlSeconds,
          ...(idempotencyKey ? { idempotency_key: idempotencyKey } : {}),
        }),
      }
    );
  }

  public syncAllowancesFromBackend(walletId: string): Promise<OfflineAllowance[]> {
    return this.requestWalletAgent<OfflineAllowance[]>(
      `/wallet/v1/wallets/${encodeURIComponent(walletId)}/allowances/sync`,
      { method: 'POST' }
    );
  }

  public getOutgoingSmsPayload(
    transactionId: string
  ): Promise<{ transaction_id: string; sms_payload: string }> {
    return this.requestWalletAgent<{ transaction_id: string; sms_payload: string }>(
      `/wallet/v1/transactions/${encodeURIComponent(transactionId)}/sms`
    );
  }

  public parseSmsPayload(smsText: string): Promise<IncomingTransportPayload> {
    return this.requestWalletAgent<IncomingTransportPayload>('/wallet/v1/communication/sms/parse', {
      method: 'POST',
      body: JSON.stringify({ sms_text: smsText }),
    });
  }

  public getOutgoingBluetoothPayload(transactionId: string): Promise<{
    transaction_id: string;
    bluetooth_payload: string;
    envelope: OutgoingTransportEnvelope;
  }> {
    return this.requestWalletAgent<{
      transaction_id: string;
      bluetooth_payload: string;
      envelope: OutgoingTransportEnvelope;
    }>(`/wallet/v1/transactions/${encodeURIComponent(transactionId)}/bluetooth`);
  }

  public parseBluetoothPayload(bluetoothPayload: string): Promise<IncomingTransportPayload> {
    return this.requestWalletAgent<IncomingTransportPayload>(
      '/wallet/v1/communication/bluetooth/parse',
      {
        method: 'POST',
        body: JSON.stringify({ bluetooth_payload: bluetoothPayload }),
      }
    );
  }

  // --- OfflineCashService Contract (/wallet/v1/* + /api/v1/devices/*) ---

  public createWallet(request: CreateWalletRequest): Promise<WalletState> {
    return this.requestWalletAgent<WalletState>('/wallet/v1/wallets', {
      method: 'POST',
      body: JSON.stringify(request),
    });
  }

  public getWalletState(walletId: string): Promise<WalletState> {
    return this.requestWalletAgent<WalletState>(
      `/wallet/v1/wallets/${encodeURIComponent(walletId)}`
    );
  }

  public listAllowances(walletId: string): Promise<OfflineAllowance[]> {
    return this.requestWalletAgent<OfflineAllowance[]>(
      `/wallet/v1/wallets/${encodeURIComponent(walletId)}/allowances`
    );
  }

  public grantSimulatedAllowance(
    walletId: string,
    amount: DecimalString,
    options?: {
      currency?: string;
      allowanceId?: string;
      expiresAt?: IsoTimestamp | null;
      issuerReference?: string;
    }
  ): Promise<OfflineAllowance> {
    return this.requestWalletAgent<OfflineAllowance>(
      `/wallet/v1/wallets/${encodeURIComponent(walletId)}/allowances/simulated`,
      {
        method: 'POST',
        body: JSON.stringify({
          amount,
          currency: options?.currency ?? 'INR',
        }),
      }
    );
  }

  public createOutgoingTransaction(
    request: CreateOutgoingTransactionRequest
  ): Promise<OutgoingTransactionResult> {
    return this.requestWalletAgent<OutgoingTransactionResult>('/wallet/v1/transactions/outgoing', {
      method: 'POST',
      body: JSON.stringify(request),
    });
  }

  public prepareOutgoingEnvelope(
    transactionId: string,
    channel?: TransportChannel
  ): Promise<OutgoingTransportEnvelope> {
    const q = channel ? `?channel=${encodeURIComponent(channel)}` : '';
    return this.requestWalletAgent<OutgoingTransportEnvelope>(
      `/wallet/v1/transactions/${encodeURIComponent(transactionId)}/envelope${q}`
    );
  }

  public recordDeliveryReceipt(receipt: DeliveryReceipt): Promise<TransactionRecord> {
    return this.requestWalletAgent<TransactionRecord>(
      `/wallet/v1/transactions/${encodeURIComponent(receipt.transaction_id)}/delivery-receipt`,
      {
        method: 'POST',
        body: JSON.stringify(receipt),
      }
    );
  }

  public processIncomingTransaction(
    walletId: string,
    payload: IncomingTransportPayload
  ): Promise<IncomingTransactionResult> {
    return this.requestWalletAgent<IncomingTransactionResult>(
      `/wallet/v1/wallets/${encodeURIComponent(walletId)}/transactions/incoming`,
      {
        method: 'POST',
        body: JSON.stringify(payload),
      }
    );
  }

  public confirmIncomingTransaction(
    walletId: string,
    transactionId: string
  ): Promise<TransactionRecord> {
    return this.requestWalletAgent<TransactionRecord>(
      `/wallet/v1/wallets/${encodeURIComponent(walletId)}/transactions/${encodeURIComponent(transactionId)}/confirm`,
      { method: 'POST' }
    );
  }

  public rejectIncomingTransaction(
    walletId: string,
    transactionId: string,
    reason?: string
  ): Promise<TransactionRecord> {
    return this.requestWalletAgent<TransactionRecord>(
      `/wallet/v1/wallets/${encodeURIComponent(walletId)}/transactions/${encodeURIComponent(transactionId)}/reject`,
      {
        method: 'POST',
        body: JSON.stringify({ reason: reason ?? 'Rejected locally by receiver' }),
      }
    );
  }

  public getTransactionHistory(
    walletId: string,
    filter?: TransactionHistoryFilter
  ): Promise<TransactionRecord[]> {
    const params = new URLSearchParams();
    if (filter?.statuses?.length) {
      params.set('statuses', filter.statuses.join(','));
    }
    if (filter?.direction) {
      params.set('direction', filter.direction);
    }
    if (filter?.limit) {
      params.set('limit', String(filter.limit));
    }
    const qs = params.toString() ? `?${params.toString()}` : '';
    return this.requestWalletAgent<TransactionRecord[]>(
      `/wallet/v1/wallets/${encodeURIComponent(walletId)}/transactions${qs}`
    );
  }

  public getPendingTransactions(walletId: string): Promise<TransactionRecord[]> {
    return this.requestWalletAgent<TransactionRecord[]>(
      `/wallet/v1/wallets/${encodeURIComponent(walletId)}/transactions/pending`
    );
  }

  public getTransactionDetails(transactionId: string): Promise<TransactionDetail> {
    return this.requestWalletAgent<TransactionDetail>(
      `/wallet/v1/transactions/${encodeURIComponent(transactionId)}`
    );
  }

  public getQueueItems(walletId: string): Promise<SyncQueueItem[]> {
    return this.requestWalletAgent<SyncQueueItem[]>(
      `/wallet/v1/wallets/${encodeURIComponent(walletId)}/sync/queue`
    );
  }

  public getSyncStatus(walletId: string): Promise<SyncStatusSummary> {
    return this.requestWalletAgent<SyncStatusSummary>(
      `/wallet/v1/wallets/${encodeURIComponent(walletId)}/sync/status`
    );
  }

  public synchronize(walletId: string): Promise<SyncBatchResponse | null> {
    return this.requestWalletAgent<SyncBatchResponse | null>(
      `/wallet/v1/wallets/${encodeURIComponent(walletId)}/sync`,
      { method: 'POST' }
    );
  }

  public recoverWallet(walletId: string): Promise<RecoveryReport> {
    return this.requestWalletAgent<RecoveryReport>(
      `/wallet/v1/wallets/${encodeURIComponent(walletId)}/recover`,
      { method: 'POST' }
    );
  }

  public registerDevice(request: RegisterDeviceRequest): Promise<DeviceRecord> {
    return this.requestBackend<DeviceRecord>('/api/v1/devices/register', {
      method: 'POST',
      body: JSON.stringify(request),
    });
  }

  public requestAttestationChallenge(deviceId: string): Promise<DeviceAttestationChallenge> {
    return this.requestBackend<DeviceAttestationChallenge>(
      `/api/v1/devices/${encodeURIComponent(deviceId)}/attestation/challenge`,
      { method: 'POST' }
    );
  }

  public verifyAttestation(response: DeviceAttestationResponse): Promise<DeviceRecord> {
    return this.requestBackend<DeviceRecord>('/api/v1/devices/attestation/verify', {
      method: 'POST',
      body: JSON.stringify(response),
    });
  }

  public verifySignedTransaction(
    signedTx: SignedOfflineTransaction,
    headers?: Partial<SignedApiHeaders>
  ): Promise<VerificationResult> {
    return this.requestBackend<VerificationResult>('/api/v1/transactions/offline/sync', {
      method: 'POST',
      body: JSON.stringify({
        batch_id: `verify-${Date.now()}`,
        wallet_id: signedTx.payload.wallet_id,
        idempotency_key: `verify-${signedTx.payload.tx_id}`,
        transactions: [signedTx],
      }),
      signedHeaders: headers,
    });
  }
}
