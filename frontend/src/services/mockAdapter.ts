import {
  AllowanceStatus,
  DeviceStatus,
  DoubleSpendVerdict,
  FraudAction,
  QueueStatus,
  QueueType,
  ReconciliationStatus,
  RiskLevel,
  SecurityErrorCode,
  TransactionDirection,
  TransactionStatus,
  TransportChannel,
  WalletStatus,
} from '../types';
import type {
  AllowanceAllocation,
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
  ReconciliationItem,
  RecoveryReport,
  RegisterDeviceRequest,
  SignedOfflineTransaction,
  SyncBatchResponse,
  SyncQueueItem,
  SyncStatusSummary,
  TransactionDetail,
  TransactionRecord,
  TransactionStatusHistoryEntry,
  VerificationResult,
  WalletState,
} from '../types';
import type { DecimalString, IsoTimestamp } from '../types/wallet';
import { addDecimals, compareDecimals, fromMinorUnits, subtractDecimals, toMinorUnits } from '../utils/money';
import { SecurityApiError, type OfflineCashService, type TransactionHistoryFilter } from './offlineCashService';

const STORAGE_KEY = 'offlinecash_frontend_mock_state_v1';

const TERMINAL_STATUSES = new Set<TransactionStatus>([
  TransactionStatus.SETTLED,
  TransactionStatus.REJECTED,
  TransactionStatus.EXPIRED,
]);

interface MockStoreSchema {
  wallets: Record<string, WalletState>;
  allowances: Record<string, OfflineAllowance[]>;
  transactions: Record<string, TransactionRecord>;
  history: Record<string, TransactionStatusHistoryEntry[]>;
  queue: Record<string, SyncQueueItem[]>;
  devices: Record<string, DeviceRecord>;
  challenges: Record<string, DeviceAttestationChallenge>;
  sequence: number;
}

export interface StorageLike {
  getItem(key: string): string | null;
  setItem(key: string, value: string): void;
  removeItem(key: string): void;
}

function createMemoryStorage(): StorageLike {
  const map = new Map<string, string>();
  return {
    getItem: (key) => map.get(key) ?? null,
    setItem: (key, value) => {
      map.set(key, value);
    },
    removeItem: (key) => {
      map.delete(key);
    },
  };
}

function resolveDefaultStorage(): StorageLike {
  if (typeof globalThis !== 'undefined' && 'localStorage' in globalThis && globalThis.localStorage) {
    return globalThis.localStorage;
  }
  return createMemoryStorage();
}

function nowIso(now?: Date): IsoTimestamp {
  return (now ?? new Date()).toISOString();
}

function isExpired(expiresAt: IsoTimestamp | null, at: Date): boolean {
  if (!expiresAt) return false;
  return new Date(expiresAt).getTime() <= at.getTime();
}

function pseudoHex64(seed: string): string {
  let h1 = 0x811c9dc5;
  let h2 = 0x9e3779b9;
  for (let i = 0; i < seed.length; i += 1) {
    const code = seed.charCodeAt(i);
    h1 = Math.imul(h1 ^ code, 0x01000193) >>> 0;
    h2 = Math.imul(h2 ^ (code + i), 0x85ebca6b) >>> 0;
  }
  return `${h1.toString(16).padStart(8, '0')}${h2.toString(16).padStart(8, '0')}`.repeat(4);
}

/**
 * Simulated, non-production OfflineCash adapter for frontend development.
 *
 * Security notice:
 * - Never stores private keys or signing secrets in localStorage.
 * - Uses localStorage strictly for non-sensitive prototype state.
 * - Does not represent real financial balances or cryptographic offline protection.
 */
export class MockOfflineCashAdapter implements OfflineCashService {
  public readonly mode = 'mock' as const;
  private readonly storage: StorageLike;
  private readonly nowProvider: () => Date;

  constructor(options?: { storage?: StorageLike; nowProvider?: () => Date; seedDemo?: boolean }) {
    this.storage = options?.storage ?? resolveDefaultStorage();
    this.nowProvider = options?.nowProvider ?? (() => new Date());

    if (!this.storage.getItem(STORAGE_KEY) && (options?.seedDemo ?? true)) {
      this.saveStore(this.buildInitialDemoStore());
    }
  }

  public resetDemoState(): void {
    this.storage.removeItem(STORAGE_KEY);
    this.saveStore(this.buildInitialDemoStore());
  }

  private buildInitialDemoStore(): MockStoreSchema {
    const now = this.nowProvider();
    const createdAt = nowIso(now);
    const futureExpiry = new Date(now.getTime() + 7 * 24 * 60 * 60 * 1000).toISOString();
    const txExpiry = new Date(now.getTime() + 24 * 60 * 60 * 1000).toISOString();

    const walletId = 'WALLET_DEMO_USER';
    const deviceId = 'DEV_DEMO_PRIMARY';

    const store: MockStoreSchema = {
      wallets: {
        [walletId]: {
          wallet_id: walletId,
          owner_id: 'demo_user',
          device_id: deviceId,
          currency: 'INR',
          authorised_offline_allowance: '2000.00',
          available_offline_balance: '1750.00',
          total_offline_spending: '250.00',
          total_incoming_provisional: '150.00',
          total_outgoing_pending: '250.00',
          settled_incoming_total: '0.00',
          settled_outgoing_total: '0.00',
          status: WalletStatus.ACTIVE,
          last_sync_at: null,
          version: 1,
          created_at: createdAt,
          updated_at: createdAt,
        },
      },
      allowances: {
        [walletId]: [
          {
            allowance_id: 'SIM_ALLOW_001',
            wallet_id: walletId,
            currency: 'INR',
            authorised_amount: '2000.00',
            remaining_amount: '1750.00',
            status: AllowanceStatus.ACTIVE,
            issuer_reference: 'SIMULATED_BACKEND',
            security_proof: null,
            is_simulated: true,
            issued_at: createdAt,
            expires_at: futureExpiry,
            created_at: createdAt,
            updated_at: createdAt,
          },
        ],
      },
      transactions: {
        TXN_DEMO_OUT_001: {
          transaction_id: 'TXN_DEMO_OUT_001',
          idempotency_key: 'IDEMP_DEMO_OUT_001',
          wallet_id: walletId,
          direction: TransactionDirection.OUTGOING,
          sender_wallet_id: walletId,
          receiver_wallet_id: 'WALLET_CAFE_CORNER',
          amount: '250.00',
          currency: 'INR',
          description: 'Coffee & snacks (simulated)',
          status: TransactionStatus.DELIVERED,
          allowance_id: 'SIM_ALLOW_001',
          allowance_allocations: [{ allowance_id: 'SIM_ALLOW_001', amount: '250.00' }],
          transport_channel: TransportChannel.QR,
          payload_hash: pseudoHex64('TXN_DEMO_OUT_001'),
          signature: 'SIMULATED_SIG_OUT_001',
          signer_device_id: deviceId,
          signed_at: createdAt,
          expires_at: txExpiry,
          delivered_at: createdAt,
          synced_at: null,
          settled_at: null,
          failure_reason: null,
          backend_reference: null,
          metadata: { simulated: true },
          created_at: createdAt,
          updated_at: createdAt,
        },
        TXN_DEMO_IN_001: {
          transaction_id: 'TXN_DEMO_IN_001',
          idempotency_key: null,
          wallet_id: walletId,
          direction: TransactionDirection.INCOMING,
          sender_wallet_id: 'WALLET_RAHUL',
          receiver_wallet_id: walletId,
          amount: '150.00',
          currency: 'INR',
          description: 'Lunch split (provisional)',
          status: TransactionStatus.PROVISIONAL,
          allowance_id: null,
          allowance_allocations: [],
          transport_channel: TransportChannel.QR,
          payload_hash: pseudoHex64('TXN_DEMO_IN_001'),
          signature: 'SIMULATED_SIG_IN_001',
          signer_device_id: 'DEV_RAHUL',
          signed_at: createdAt,
          expires_at: txExpiry,
          delivered_at: createdAt,
          synced_at: null,
          settled_at: null,
          failure_reason: null,
          backend_reference: null,
          metadata: { simulated: true },
          created_at: createdAt,
          updated_at: createdAt,
        },
      },
      history: {
        TXN_DEMO_OUT_001: [
          {
            history_id: 1,
            transaction_id: 'TXN_DEMO_OUT_001',
            from_status: null,
            to_status: TransactionStatus.CREATED,
            reason: 'Simulated outgoing transaction initiated',
            actor: 'MOCK_ADAPTER',
            metadata: {},
            created_at: createdAt,
          },
          {
            history_id: 2,
            transaction_id: 'TXN_DEMO_OUT_001',
            from_status: TransactionStatus.CREATED,
            to_status: TransactionStatus.SIGNED,
            reason: 'Simulated signature applied',
            actor: 'MOCK_ADAPTER',
            metadata: {},
            created_at: createdAt,
          },
          {
            history_id: 3,
            transaction_id: 'TXN_DEMO_OUT_001',
            from_status: TransactionStatus.SIGNED,
            to_status: TransactionStatus.DELIVERED,
            reason: 'Delivered via QR',
            actor: 'MOCK_ADAPTER',
            metadata: {},
            created_at: createdAt,
          },
        ],
        TXN_DEMO_IN_001: [
          {
            history_id: 4,
            transaction_id: 'TXN_DEMO_IN_001',
            from_status: null,
            to_status: TransactionStatus.PROVISIONAL,
            reason: 'Incoming payload verified and stored as provisional (unspendable)',
            actor: 'MOCK_ADAPTER',
            metadata: {},
            created_at: createdAt,
          },
        ],
      },
      queue: {
        [walletId]: [
          {
            queue_id: 1,
            transaction_id: 'TXN_DEMO_OUT_001',
            wallet_id: walletId,
            queue_type: QueueType.SYNC,
            queue_status: QueueStatus.PENDING,
            priority: 100,
            retry_count: 0,
            max_retries: 10,
            next_retry_at: null,
            last_attempt_at: null,
            last_error: null,
            submission_batch_id: null,
            payload_snapshot_json: null,
            created_at: createdAt,
            updated_at: createdAt,
          },
        ],
      },
      devices: {
        [deviceId]: {
          device_id: deviceId,
          wallet_id: walletId,
          public_key_b64: 'SIMULATED_PUBLIC_KEY_B64_PLACEHOLDER_NOT_A_REAL_KEY',
          kid: 'kid_demo_01',
          fingerprint_hash: pseudoHex64(deviceId),
          status: DeviceStatus.ACTIVE,
          registered_at: createdAt,
          last_seen_at: createdAt,
          attestation_verified_at: createdAt,
          quarantine_reason: null,
          is_rooted_or_tampered: false,
        },
      },
      challenges: {},
      sequence: 10,
    };

    return store;
  }

  private loadStore(): MockStoreSchema {
    const raw = this.storage.getItem(STORAGE_KEY);
    if (!raw) {
      const initial = this.buildInitialDemoStore();
      this.saveStore(initial);
      return initial;
    }
    return JSON.parse(raw) as MockStoreSchema;
  }

  private saveStore(store: MockStoreSchema): void {
    this.storage.setItem(STORAGE_KEY, JSON.stringify(store));
  }

  private nextSeq(store: MockStoreSchema): number {
    store.sequence += 1;
    return store.sequence;
  }

  private requireWallet(store: MockStoreSchema, walletId: string): WalletState {
    const wallet = store.wallets[walletId];
    if (!wallet) {
      throw new Error(`Wallet "${walletId}" does not exist.`);
    }
    return wallet;
  }

  private appendHistory(
    store: MockStoreSchema,
    transactionId: string,
    fromStatus: TransactionStatus | null,
    toStatus: TransactionStatus,
    reason: string | null,
    at: IsoTimestamp
  ): void {
    const existing = store.history[transactionId] ?? [];
    existing.push({
      history_id: this.nextSeq(store),
      transaction_id: transactionId,
      from_status: fromStatus,
      to_status: toStatus,
      reason,
      actor: 'MOCK_ADAPTER',
      metadata: {},
      created_at: at,
    });
    store.history[transactionId] = existing;
  }

  private expireAllowancesIfNeeded(store: MockStoreSchema, walletId: string, now: Date): string[] {
    const list = store.allowances[walletId] ?? [];
    const expiredIds: string[] = [];
    let releasedMinor = 0;

    for (const allowance of list) {
      if (allowance.status === AllowanceStatus.ACTIVE && isExpired(allowance.expires_at, now)) {
        allowance.status = AllowanceStatus.EXPIRED;
        allowance.updated_at = nowIso(now);
        releasedMinor += toMinorUnits(allowance.remaining_amount);
        expiredIds.push(allowance.allowance_id);
      }
    }

    if (releasedMinor > 0) {
      const wallet = store.wallets[walletId];
      if (wallet) {
        const currentMinor = toMinorUnits(wallet.available_offline_balance);
        wallet.available_offline_balance = fromMinorUnits(Math.max(0, currentMinor - releasedMinor));
        wallet.updated_at = nowIso(now);
      }
    }

    return expiredIds;
  }

  public async createWallet(request: CreateWalletRequest): Promise<WalletState> {
    const store = this.loadStore();
    const walletId = request.wallet_id.trim();
    if (!walletId) {
      throw new Error('Wallet ID cannot be blank.');
    }
    if (store.wallets[walletId]) {
      throw new Error(`Wallet "${walletId}" already exists.`);
    }

    const now = nowIso(this.nowProvider());
    const currency = (request.currency ?? 'INR').trim().toUpperCase();
    const wallet: WalletState = {
      wallet_id: walletId,
      owner_id: request.owner_id ?? null,
      device_id: request.device_id ?? null,
      currency,
      authorised_offline_allowance: '0.00',
      available_offline_balance: '0.00',
      total_offline_spending: '0.00',
      total_incoming_provisional: '0.00',
      total_outgoing_pending: '0.00',
      settled_incoming_total: '0.00',
      settled_outgoing_total: '0.00',
      status: WalletStatus.ACTIVE,
      last_sync_at: null,
      version: 1,
      created_at: now,
      updated_at: now,
    };

    store.wallets[walletId] = wallet;
    store.allowances[walletId] = [];
    store.queue[walletId] = [];
    this.saveStore(store);
    return wallet;
  }

  public async getWalletState(walletId: string): Promise<WalletState> {
    const store = this.loadStore();
    this.expireAllowancesIfNeeded(store, walletId, this.nowProvider());
    const wallet = this.requireWallet(store, walletId);
    this.saveStore(store);
    return wallet;
  }

  public async listAllowances(walletId: string): Promise<OfflineAllowance[]> {
    const store = this.loadStore();
    this.requireWallet(store, walletId);
    this.expireAllowancesIfNeeded(store, walletId, this.nowProvider());
    this.saveStore(store);
    return [...(store.allowances[walletId] ?? [])];
  }

  public async grantSimulatedAllowance(
    walletId: string,
    amount: DecimalString,
    options?: {
      currency?: string;
      allowanceId?: string;
      expiresAt?: IsoTimestamp | null;
      issuerReference?: string;
    }
  ): Promise<OfflineAllowance> {
    const store = this.loadStore();
    const wallet = this.requireWallet(store, walletId);
    const now = this.nowProvider();
    const ts = nowIso(now);
    const minor = toMinorUnits(amount);
    if (minor <= 0) {
      throw new Error('Allowance amount must be greater than zero.');
    }

    const canonicalAmount = fromMinorUnits(minor);
    const allowanceId = options?.allowanceId ?? `SIM_ALLOW_${this.nextSeq(store)}`;
    const existingList = store.allowances[walletId] ?? [];
    const existing = existingList.find((item) => item.allowance_id === allowanceId);
    if (existing) {
      return existing;
    }

    const expiredAtGrant = isExpired(options?.expiresAt ?? null, now);
    const allowance: OfflineAllowance = {
      allowance_id: allowanceId,
      wallet_id: walletId,
      currency: (options?.currency ?? wallet.currency).trim().toUpperCase(),
      authorised_amount: canonicalAmount,
      remaining_amount: canonicalAmount,
      status: expiredAtGrant ? AllowanceStatus.EXPIRED : AllowanceStatus.ACTIVE,
      issuer_reference: options?.issuerReference ?? 'SIMULATED_BACKEND',
      security_proof: null,
      is_simulated: true,
      issued_at: ts,
      expires_at: options?.expiresAt ?? new Date(now.getTime() + 7 * 86400 * 1000).toISOString(),
      created_at: ts,
      updated_at: ts,
    };

    existingList.push(allowance);
    store.allowances[walletId] = existingList;

    wallet.authorised_offline_allowance = addDecimals(
      wallet.authorised_offline_allowance,
      canonicalAmount
    );
    if (!expiredAtGrant) {
      wallet.available_offline_balance = addDecimals(wallet.available_offline_balance, canonicalAmount);
    }
    wallet.version += 1;
    wallet.updated_at = ts;

    this.saveStore(store);
    return allowance;
  }

  public async createOutgoingTransaction(
    request: CreateOutgoingTransactionRequest
  ): Promise<OutgoingTransactionResult> {
    const store = this.loadStore();
    const now = this.nowProvider();
    const ts = nowIso(now);
    const wallet = this.requireWallet(store, request.sender_wallet_id);

    if (wallet.status !== WalletStatus.ACTIVE) {
      throw new Error(`Wallet "${wallet.wallet_id}" is ${wallet.status} and cannot spend offline.`);
    }

    if (request.sender_wallet_id.trim() === request.receiver_wallet_id.trim()) {
      throw new Error('Sender and receiver wallet IDs must be different.');
    }

    const currency = (request.currency ?? wallet.currency).trim().toUpperCase();
    if (currency !== wallet.currency) {
      throw new Error(`Currency mismatch: expected ${wallet.currency}, got ${currency}.`);
    }

    const amountMinor = toMinorUnits(request.amount);
    if (amountMinor <= 0) {
      throw new Error('Transaction amount must be positive.');
    }
    const canonicalAmount = fromMinorUnits(amountMinor);

    if (request.idempotency_key) {
      const duplicate = Object.values(store.transactions).find(
        (tx) => tx.idempotency_key === request.idempotency_key
      );
      if (duplicate) {
        return {
          transaction: duplicate,
          is_duplicate: true,
          ready_for_delivery: duplicate.status === TransactionStatus.SIGNED,
        };
      }
    }

    this.expireAllowancesIfNeeded(store, wallet.wallet_id, now);

    const activeAllowances = (store.allowances[wallet.wallet_id] ?? []).filter(
      (a) => a.status === AllowanceStatus.ACTIVE && !isExpired(a.expires_at, now)
    );
    const spendableMinor = activeAllowances.reduce(
      (acc, item) => acc + toMinorUnits(item.remaining_amount),
      0
    );

    if (spendableMinor < amountMinor) {
      throw new SecurityApiError(
        403,
        SecurityErrorCode.ALLOWANCE_VIOLATION,
        `Insufficient active offline allowance: need ${canonicalAmount}, available ${fromMinorUnits(spendableMinor)}.`
      );
    }

    let remainingToReserve = amountMinor;
    const allocations: AllowanceAllocation[] = [];
    for (const allowance of activeAllowances) {
      if (remainingToReserve <= 0) break;
      const avail = toMinorUnits(allowance.remaining_amount);
      if (avail <= 0) continue;
      const take = Math.min(avail, remainingToReserve);
      allowance.remaining_amount = fromMinorUnits(avail - take);
      if (avail - take === 0) {
        allowance.status = AllowanceStatus.EXHAUSTED;
      }
      allowance.updated_at = ts;
      allocations.push({ allowance_id: allowance.allowance_id, amount: fromMinorUnits(take) });
      remainingToReserve -= take;
    }

    const txId = `TXN-${this.nextSeq(store)}-${Date.now().toString(36).toUpperCase()}`;
    const expiresAt =
      request.expires_at ??
      new Date(now.getTime() + (request.ttl_seconds ?? 86400) * 1000).toISOString();
    const channel = request.transport_channel ?? TransportChannel.QR;
    const payloadHash = pseudoHex64(`${txId}:${wallet.wallet_id}:${request.receiver_wallet_id}:${canonicalAmount}:${ts}`);

    const tx: TransactionRecord = {
      transaction_id: txId,
      idempotency_key: request.idempotency_key ?? `IDEMP-${txId}`,
      wallet_id: wallet.wallet_id,
      direction: TransactionDirection.OUTGOING,
      sender_wallet_id: wallet.wallet_id,
      receiver_wallet_id: request.receiver_wallet_id.trim(),
      amount: canonicalAmount,
      currency,
      description: request.description ?? null,
      status: TransactionStatus.SIGNED,
      allowance_id: allocations[0]?.allowance_id ?? null,
      allowance_allocations: allocations,
      transport_channel: channel,
      payload_hash: payloadHash,
      signature: `SIMULATED_ED25519_SIG_${txId}`,
      signer_device_id: wallet.device_id ?? 'DEV_SIMULATED',
      signed_at: ts,
      expires_at: expiresAt,
      delivered_at: null,
      synced_at: null,
      settled_at: null,
      failure_reason: null,
      backend_reference: null,
      metadata: { ...(request.metadata ?? {}), simulated: true },
      created_at: ts,
      updated_at: ts,
    };

    store.transactions[txId] = tx;
    this.appendHistory(store, txId, null, TransactionStatus.CREATED, 'Allowance reserved', ts);
    this.appendHistory(
      store,
      txId,
      TransactionStatus.CREATED,
      TransactionStatus.SIGNED,
      'Simulated signature attached',
      ts
    );

    const queue = store.queue[wallet.wallet_id] ?? [];
    queue.push({
      queue_id: this.nextSeq(store),
      transaction_id: txId,
      wallet_id: wallet.wallet_id,
      queue_type: QueueType.SYNC,
      queue_status: QueueStatus.PENDING,
      priority: 100,
      retry_count: 0,
      max_retries: 10,
      next_retry_at: null,
      last_attempt_at: null,
      last_error: null,
      submission_batch_id: null,
      payload_snapshot_json: null,
      created_at: ts,
      updated_at: ts,
    });
    store.queue[wallet.wallet_id] = queue;

    wallet.available_offline_balance = subtractDecimals(
      wallet.available_offline_balance,
      canonicalAmount
    );
    wallet.total_offline_spending = addDecimals(wallet.total_offline_spending, canonicalAmount);
    wallet.total_outgoing_pending = addDecimals(wallet.total_outgoing_pending, canonicalAmount);
    wallet.version += 1;
    wallet.updated_at = ts;

    this.saveStore(store);
    return {
      transaction: tx,
      is_duplicate: false,
      ready_for_delivery: true,
    };
  }

  public async prepareOutgoingEnvelope(
    transactionId: string,
    channel?: TransportChannel
  ): Promise<OutgoingTransportEnvelope> {
    const store = this.loadStore();
    const tx = store.transactions[transactionId];
    if (!tx) {
      throw new Error(`Transaction "${transactionId}" not found.`);
    }
    if (tx.direction !== TransactionDirection.OUTGOING) {
      throw new Error(`Transaction "${transactionId}" is not an outgoing transaction.`);
    }
    if (isExpired(tx.expires_at, this.nowProvider())) {
      throw new Error(`Transaction "${transactionId}" has expired.`);
    }

    return {
      transaction_id: tx.transaction_id,
      sender_wallet_id: tx.sender_wallet_id,
      receiver_wallet_id: tx.receiver_wallet_id,
      amount: tx.amount,
      currency: tx.currency,
      description: tx.description,
      signature: tx.signature ?? '',
      signer_device_id: tx.signer_device_id,
      payload_hash: tx.payload_hash ?? pseudoHex64(tx.transaction_id),
      created_at: tx.created_at,
      signed_at: tx.signed_at ?? tx.created_at,
      expires_at: tx.expires_at,
      channel: channel ?? tx.transport_channel,
      metadata: tx.metadata,
    };
  }

  public async recordDeliveryReceipt(receipt: DeliveryReceipt): Promise<TransactionRecord> {
    const store = this.loadStore();
    const tx = store.transactions[receipt.transaction_id];
    if (!tx) {
      throw new Error(`Transaction "${receipt.transaction_id}" not found.`);
    }

    const ts = receipt.delivered_at ?? nowIso(this.nowProvider());
    if (receipt.delivered && tx.status === TransactionStatus.SIGNED) {
      const prev = tx.status;
      tx.status = TransactionStatus.DELIVERED;
      tx.delivered_at = ts;
      tx.transport_channel = receipt.channel;
      tx.updated_at = nowIso(this.nowProvider());
      this.appendHistory(
        store,
        tx.transaction_id,
        prev,
        TransactionStatus.DELIVERED,
        `Delivered over ${receipt.channel}`,
        tx.updated_at
      );
    } else if (!receipt.delivered) {
      tx.failure_reason = receipt.failure_reason ?? 'Delivery failed';
      tx.updated_at = nowIso(this.nowProvider());
    }

    this.saveStore(store);
    return tx;
  }

  public async processIncomingTransaction(
    walletId: string,
    payload: IncomingTransportPayload
  ): Promise<IncomingTransactionResult> {
    const store = this.loadStore();
    const wallet = this.requireWallet(store, walletId);
    const now = this.nowProvider();
    const ts = nowIso(now);

    if (payload.receiver_wallet_id.trim() !== walletId) {
      return {
        transaction: null,
        accepted: false,
        is_duplicate: false,
        status: TransactionStatus.REJECTED,
        reason: `Receiver wallet mismatch: expected ${walletId}, got ${payload.receiver_wallet_id}.`,
      };
    }

    const existing = store.transactions[payload.transaction_id];
    if (existing) {
      return {
        transaction: existing,
        accepted: existing.status !== TransactionStatus.REJECTED && existing.status !== TransactionStatus.EXPIRED,
        is_duplicate: true,
        status: existing.status,
        reason: 'Duplicate transaction ID detected; returning existing record.',
      };
    }

    if (payload.currency.trim().toUpperCase() !== wallet.currency) {
      return {
        transaction: null,
        accepted: false,
        is_duplicate: false,
        status: TransactionStatus.REJECTED,
        reason: `Currency mismatch: expected ${wallet.currency}, got ${payload.currency}.`,
      };
    }

    if (isExpired(payload.expires_at ?? null, now)) {
      return {
        transaction: null,
        accepted: false,
        is_duplicate: false,
        status: TransactionStatus.EXPIRED,
        reason: 'Incoming transaction has already expired.',
      };
    }

    if (!payload.signature.trim()) {
      return {
        transaction: null,
        accepted: false,
        is_duplicate: false,
        status: TransactionStatus.REJECTED,
        reason: 'Missing cryptographic signature.',
      };
    }

    const canonicalAmount = fromMinorUnits(toMinorUnits(payload.amount));
    const tx: TransactionRecord = {
      transaction_id: payload.transaction_id,
      idempotency_key: null,
      wallet_id: walletId,
      direction: TransactionDirection.INCOMING,
      sender_wallet_id: payload.sender_wallet_id.trim(),
      receiver_wallet_id: walletId,
      amount: canonicalAmount,
      currency: wallet.currency,
      description: payload.description ?? null,
      status: TransactionStatus.PROVISIONAL,
      allowance_id: null,
      allowance_allocations: [],
      transport_channel: payload.channel ?? TransportChannel.UNKNOWN,
      payload_hash: payload.payload_hash ?? pseudoHex64(payload.transaction_id),
      signature: payload.signature,
      signer_device_id: payload.signer_device_id ?? null,
      signed_at: payload.signed_at ?? payload.created_at,
      expires_at: payload.expires_at ?? null,
      delivered_at: ts,
      synced_at: null,
      settled_at: null,
      failure_reason: null,
      backend_reference: null,
      metadata: { ...(payload.metadata ?? {}), simulated: true },
      created_at: payload.created_at,
      updated_at: ts,
    };

    store.transactions[tx.transaction_id] = tx;
    this.appendHistory(
      store,
      tx.transaction_id,
      null,
      TransactionStatus.PROVISIONAL,
      'Incoming payload accepted as provisional (never spendable until settled)',
      ts
    );

    // Crucial invariant: incoming provisional funds increase total_incoming_provisional,
    // NEVER available_offline_balance.
    wallet.total_incoming_provisional = addDecimals(
      wallet.total_incoming_provisional,
      canonicalAmount
    );
    wallet.version += 1;
    wallet.updated_at = ts;

    const queue = store.queue[walletId] ?? [];
    queue.push({
      queue_id: this.nextSeq(store),
      transaction_id: tx.transaction_id,
      wallet_id: walletId,
      queue_type: QueueType.SYNC,
      queue_status: QueueStatus.PENDING,
      priority: 100,
      retry_count: 0,
      max_retries: 10,
      next_retry_at: null,
      last_attempt_at: null,
      last_error: null,
      submission_batch_id: null,
      payload_snapshot_json: null,
      created_at: ts,
      updated_at: ts,
    });
    store.queue[walletId] = queue;

    this.saveStore(store);
    return {
      transaction: tx,
      accepted: true,
      is_duplicate: false,
      status: TransactionStatus.PROVISIONAL,
      reason: null,
    };
  }

  public async confirmIncomingTransaction(
    walletId: string,
    transactionId: string
  ): Promise<TransactionRecord> {
    const store = this.loadStore();
    const wallet = this.requireWallet(store, walletId);
    const tx = store.transactions[transactionId];
    if (!tx || tx.wallet_id !== walletId) {
      throw new Error(`Incoming transaction "${transactionId}" not found for wallet "${walletId}".`);
    }
    if (tx.status !== TransactionStatus.PROVISIONAL) {
      throw new Error(`Cannot confirm transaction in status "${tx.status}".`);
    }

    const now = this.nowProvider();
    const ts = nowIso(now);
    if (isExpired(tx.expires_at, now)) {
      tx.status = TransactionStatus.EXPIRED;
      tx.updated_at = ts;
      wallet.total_incoming_provisional = subtractDecimals(
        wallet.total_incoming_provisional,
        tx.amount
      );
      this.appendHistory(
        store,
        transactionId,
        TransactionStatus.PROVISIONAL,
        TransactionStatus.EXPIRED,
        'Expired before offline confirmation',
        ts
      );
      this.saveStore(store);
      return tx;
    }

    tx.status = TransactionStatus.OFFLINE_ACCEPTED;
    tx.updated_at = ts;
    // Remains non-spendable until backend reconciliation settles it.
    this.appendHistory(
      store,
      transactionId,
      TransactionStatus.PROVISIONAL,
      TransactionStatus.OFFLINE_ACCEPTED,
      'Confirmed locally by receiver; awaiting online settlement',
      ts
    );

    this.saveStore(store);
    return tx;
  }

  public async rejectIncomingTransaction(
    walletId: string,
    transactionId: string,
    reason = 'Rejected locally by receiver'
  ): Promise<TransactionRecord> {
    const store = this.loadStore();
    const wallet = this.requireWallet(store, walletId);
    const tx = store.transactions[transactionId];
    if (!tx || tx.wallet_id !== walletId) {
      throw new Error(`Incoming transaction "${transactionId}" not found for wallet "${walletId}".`);
    }
    if (tx.status !== TransactionStatus.PROVISIONAL) {
      throw new Error(`Cannot reject transaction in status "${tx.status}".`);
    }

    const ts = nowIso(this.nowProvider());
    tx.status = TransactionStatus.REJECTED;
    tx.failure_reason = reason;
    tx.updated_at = ts;
    wallet.total_incoming_provisional = subtractDecimals(
      wallet.total_incoming_provisional,
      tx.amount
    );
    wallet.version += 1;
    wallet.updated_at = ts;

    this.appendHistory(
      store,
      transactionId,
      TransactionStatus.PROVISIONAL,
      TransactionStatus.REJECTED,
      reason,
      ts
    );

    this.saveStore(store);
    return tx;
  }

  public async getTransactionHistory(
    walletId: string,
    filter?: TransactionHistoryFilter
  ): Promise<TransactionRecord[]> {
    const store = this.loadStore();
    this.requireWallet(store, walletId);
    let items = Object.values(store.transactions).filter((tx) => tx.wallet_id === walletId);

    if (filter?.statuses && filter.statuses.length > 0) {
      const allowed = new Set(filter.statuses);
      items = items.filter((tx) => allowed.has(tx.status));
    }
    if (filter?.direction) {
      items = items.filter((tx) => tx.direction === filter.direction);
    }

    items.sort((a, b) => b.created_at.localeCompare(a.created_at));
    if (filter?.limit && filter.limit > 0) {
      items = items.slice(0, filter.limit);
    }
    return items;
  }

  public async getPendingTransactions(walletId: string): Promise<TransactionRecord[]> {
    const history = await this.getTransactionHistory(walletId);
    return history.filter((tx) => !TERMINAL_STATUSES.has(tx.status));
  }

  public async getTransactionDetails(transactionId: string): Promise<TransactionDetail> {
    const store = this.loadStore();
    const tx = store.transactions[transactionId];
    if (!tx) {
      throw new Error(`Transaction "${transactionId}" not found.`);
    }
    return {
      transaction: tx,
      status_history: [...(store.history[transactionId] ?? [])],
    };
  }

  public async getQueueItems(walletId: string): Promise<SyncQueueItem[]> {
    const store = this.loadStore();
    this.requireWallet(store, walletId);
    return [...(store.queue[walletId] ?? [])];
  }

  public async getSyncStatus(walletId: string): Promise<SyncStatusSummary> {
    const store = this.loadStore();
    const wallet = this.requireWallet(store, walletId);
    const txs = Object.values(store.transactions).filter((tx) => tx.wallet_id === walletId);
    const queue = store.queue[walletId] ?? [];

    return {
      wallet_id: walletId,
      last_sync_at: wallet.last_sync_at,
      pending_delivery_count: txs.filter((tx) => tx.status === TransactionStatus.SIGNED).length,
      pending_sync_count: queue.filter(
        (q) => q.queue_type === QueueType.SYNC && q.queue_status === QueueStatus.PENDING
      ).length,
      submitted_count: queue.filter((q) => q.queue_status === QueueStatus.SUBMITTED).length,
      failed_sync_count: queue.filter((q) => q.queue_status === QueueStatus.FAILED).length,
      awaiting_validation_count: txs.filter(
        (tx) =>
          tx.status === TransactionStatus.SYNC_PENDING ||
          tx.status === TransactionStatus.VALIDATED ||
          tx.status === TransactionStatus.SETTLEMENT_PENDING
      ).length,
      incoming_provisional_count: txs.filter(
        (tx) =>
          tx.direction === TransactionDirection.INCOMING &&
          (tx.status === TransactionStatus.PROVISIONAL ||
            tx.status === TransactionStatus.OFFLINE_ACCEPTED)
      ).length,
      disputed_count: txs.filter((tx) => tx.status === TransactionStatus.DISPUTED).length,
    };
  }

  public async synchronize(walletId: string): Promise<SyncBatchResponse | null> {
    const store = this.loadStore();
    const wallet = this.requireWallet(store, walletId);
    const ts = nowIso(this.nowProvider());

    const eligible = Object.values(store.transactions).filter(
      (tx) =>
        tx.wallet_id === walletId &&
        (tx.status === TransactionStatus.SIGNED ||
          tx.status === TransactionStatus.DELIVERED ||
          tx.status === TransactionStatus.OFFLINE_ACCEPTED)
    );

    if (eligible.length === 0) {
      return null;
    }

    const batchId = `SIM_BATCH_${this.nextSeq(store)}`;
    const results: ReconciliationItem[] = [];

    for (const tx of eligible) {
      const prev = tx.status;
      tx.status = TransactionStatus.SETTLED;
      tx.synced_at = ts;
      tx.settled_at = ts;
      tx.backend_reference = `SIM_BANK_REF_${this.nextSeq(store)}`;
      tx.updated_at = ts;

      this.appendHistory(
        store,
        tx.transaction_id,
        prev,
        TransactionStatus.SETTLED,
        'Simulated backend synchronization & settlement completed',
        ts
      );

      if (tx.direction === TransactionDirection.OUTGOING) {
        wallet.total_outgoing_pending = subtractDecimals(wallet.total_outgoing_pending, tx.amount);
        wallet.settled_outgoing_total = addDecimals(wallet.settled_outgoing_total, tx.amount);
      } else {
        wallet.total_incoming_provisional = subtractDecimals(
          wallet.total_incoming_provisional,
          tx.amount
        );
        wallet.settled_incoming_total = addDecimals(wallet.settled_incoming_total, tx.amount);
      }

      results.push({
        transaction_id: tx.transaction_id,
        status: ReconciliationStatus.SETTLED,
        backend_reference: tx.backend_reference,
        reason: null,
        release_allowance: false,
        settled_at: ts,
      });
    }

    const queue = store.queue[walletId] ?? [];
    for (const item of queue) {
      if (eligible.some((tx) => tx.transaction_id === item.transaction_id)) {
        item.queue_status = QueueStatus.COMPLETED;
        item.submission_batch_id = batchId;
        item.last_attempt_at = ts;
        item.updated_at = ts;
      }
    }

    wallet.last_sync_at = ts;
    wallet.version += 1;
    wallet.updated_at = ts;

    this.saveStore(store);
    return {
      batch_id: batchId,
      wallet_id: walletId,
      processed_at: ts,
      results,
      new_allowances: [],
    };
  }

  public async recoverWallet(walletId: string): Promise<RecoveryReport> {
    const store = this.loadStore();
    const wallet = this.requireWallet(store, walletId);
    const now = this.nowProvider();
    const ts = nowIso(now);

    const expiredAllowances = this.expireAllowancesIfNeeded(store, walletId, now);
    const expiredTransactions: string[] = [];

    for (const tx of Object.values(store.transactions)) {
      if (
        tx.wallet_id === walletId &&
        tx.status === TransactionStatus.PROVISIONAL &&
        isExpired(tx.expires_at, now)
      ) {
        tx.status = TransactionStatus.EXPIRED;
        tx.updated_at = ts;
        wallet.total_incoming_provisional = subtractDecimals(
          wallet.total_incoming_provisional,
          tx.amount
        );
        expiredTransactions.push(tx.transaction_id);
        this.appendHistory(
          store,
          tx.transaction_id,
          TransactionStatus.PROVISIONAL,
          TransactionStatus.EXPIRED,
          'Expired during wallet recovery',
          ts
        );
      }
    }

    const resetItems: string[] = [];
    for (const q of store.queue[walletId] ?? []) {
      if (q.queue_status === QueueStatus.IN_PROGRESS) {
        q.queue_status = QueueStatus.PENDING;
        q.updated_at = ts;
        resetItems.push(q.transaction_id);
      }
    }

    const consistencyWarnings: string[] = [];
    if (compareDecimals(wallet.available_offline_balance, '0.00') < 0) {
      consistencyWarnings.push('Negative available_offline_balance detected.');
    }

    this.saveStore(store);
    return {
      wallet_id: walletId,
      rolled_back_unsigned_transactions: [],
      reset_interrupted_sync_items: resetItems,
      expired_allowances: expiredAllowances,
      expired_transactions: expiredTransactions,
      consistency_ok: consistencyWarnings.length === 0,
      consistency_warnings: consistencyWarnings,
      recovered_at: ts,
    };
  }

  public async registerDevice(request: RegisterDeviceRequest): Promise<DeviceRecord> {
    const store = this.loadStore();
    if (store.devices[request.device_id]) {
      throw new SecurityApiError(
        403,
        SecurityErrorCode.DEVICE_SECURITY_ERROR,
        `Device "${request.device_id}" is already registered.`
      );
    }

    const ts = nowIso(this.nowProvider());
    const record: DeviceRecord = {
      device_id: request.device_id,
      wallet_id: request.wallet_id,
      public_key_b64: request.public_key_b64,
      kid: `kid_${request.device_id}`,
      fingerprint_hash: pseudoHex64(request.device_fingerprint),
      status: request.is_rooted_or_tampered ? DeviceStatus.QUARANTINED : DeviceStatus.ACTIVE,
      registered_at: ts,
      last_seen_at: ts,
      attestation_verified_at: null,
      quarantine_reason: request.is_rooted_or_tampered ? 'Device reported as rooted/tampered' : null,
      is_rooted_or_tampered: request.is_rooted_or_tampered ?? false,
    };

    store.devices[request.device_id] = record;
    this.saveStore(store);
    return record;
  }

  public async requestAttestationChallenge(deviceId: string): Promise<DeviceAttestationChallenge> {
    const store = this.loadStore();
    const device = store.devices[deviceId];
    if (!device) {
      throw new SecurityApiError(
        403,
        SecurityErrorCode.DEVICE_SECURITY_ERROR,
        `Unknown device "${deviceId}".`
      );
    }

    const now = this.nowProvider();
    const challenge: DeviceAttestationChallenge = {
      challenge_id: `CHAL_${this.nextSeq(store)}`,
      device_id: deviceId,
      nonce_b64: `SIMULATED_NONCE_${this.nextSeq(store)}`,
      issued_at: nowIso(now),
      expires_at: new Date(now.getTime() + 120 * 1000).toISOString(),
    };
    store.challenges[challenge.challenge_id] = challenge;
    this.saveStore(store);
    return challenge;
  }

  public async verifyAttestation(response: DeviceAttestationResponse): Promise<DeviceRecord> {
    const store = this.loadStore();
    const device = store.devices[response.device_id];
    const challenge = store.challenges[response.challenge_id];
    if (!device || !challenge) {
      throw new SecurityApiError(
        403,
        SecurityErrorCode.DEVICE_SECURITY_ERROR,
        'Attestation device or challenge not found.'
      );
    }
    if (response.is_rooted_or_tampered) {
      device.status = DeviceStatus.QUARANTINED;
      device.is_rooted_or_tampered = true;
      device.quarantine_reason = 'Attestation reported tampered device';
      this.saveStore(store);
      throw new SecurityApiError(
        403,
        SecurityErrorCode.DEVICE_SECURITY_ERROR,
        'Device quarantined due to integrity failure.'
      );
    }

    const ts = nowIso(this.nowProvider());
    device.attestation_verified_at = ts;
    device.last_seen_at = ts;
    delete store.challenges[response.challenge_id];
    this.saveStore(store);
    return device;
  }

  public async verifySignedTransaction(
    signedTx: SignedOfflineTransaction
  ): Promise<VerificationResult> {
    const remainingMinor = Math.max(
      0,
      signedTx.allowance.payload.max_total_minor - signedTx.payload.amount_minor
    );
    return {
      accepted: true,
      tx_id: signedTx.payload.tx_id,
      tx_hash: pseudoHex64(signedTx.payload.tx_id),
      remaining_allowance_minor: remainingMinor,
      double_spend: {
        verdict: DoubleSpendVerdict.CLEAR,
        reason: 'Simulated pre-sync check passed',
        conflicting_tx_ids: [],
        cumulative_spent_minor: signedTx.payload.amount_minor,
        allowance_limit_minor: signedTx.allowance.payload.max_total_minor,
      },
      fraud: {
        score: 0,
        risk_level: RiskLevel.LOW,
        action: FraudAction.ALLOW,
        triggered_rules: [],
        details: {},
      },
      audit_entry_hash: pseudoHex64(`audit:${signedTx.payload.tx_id}`),
    };
  }
}
