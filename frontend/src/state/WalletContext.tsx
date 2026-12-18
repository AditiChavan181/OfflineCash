import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from 'react';
import {
  HttpOfflineCashAdapter,
  MockOfflineCashAdapter,
  createOfflineCashService,
  type OfflineCashService,
} from '../services';
import {
  TransportChannel,
  type AuthUser,
  BackendWallet,
  BackendWalletBalance,
  BackendWalletHistoryItem,
  CreateOutgoingTransactionRequest,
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
  SyncBatchResponse,
  SyncQueueItem,
  SyncStatusSummary,
  TransactionDetail,
  TransactionRecord,
  WalletState,
} from '../types';
import type { DecimalString } from '../types/wallet';

export type AppScreen =
  | 'home'
  | 'send'
  | 'receive'
  | 'scan'
  | 'history'
  | 'wallet'
  | 'sync'
  | 'profile';

export interface SendPrefill {
  receiverWalletId?: string;
  amount?: string;
  description?: string;
}

export const DEFAULT_WALLET_ID = 'WALLET_DEMO_USER';

interface WalletContextValue {
  service: OfflineCashService;
  isHttpMode: boolean;
  isAuthenticated: boolean;
  authUser: AuthUser | null;
  walletId: string;
  activeScreen: AppScreen;
  navigate: (screen: AppScreen, options?: { sendPrefill?: SendPrefill | null }) => void;
  sendPrefill: SendPrefill | null;
  clearSendPrefill: () => void;

  browserOnline: boolean;
  simulatedOffline: boolean;
  setSimulatedOffline: (offline: boolean) => void;
  isEffectivelyOnline: boolean;

  wallet: WalletState | null;
  backendWallets: BackendWallet[];
  backendBalance: BackendWalletBalance | null;
  backendHistory: BackendWalletHistoryItem[];
  bankAccounts: LinkedBankAccount[];
  localDeviceBinding: LocalDeviceBinding | null;

  allowances: OfflineAllowance[];
  transactions: TransactionRecord[];
  pendingTransactions: TransactionRecord[];
  queueItems: SyncQueueItem[];
  syncStatus: SyncStatusSummary | null;
  lastRecoveryReport: RecoveryReport | null;
  lastSyncResponse: SyncBatchResponse | null;
  sessionDevice: DeviceRecord | null;

  loading: boolean;
  busyAction: string | null;
  error: string | null;
  clearError: () => void;

  selectedTxId: string | null;
  openTransactionDetail: (txId: string) => void;
  closeTransactionDetail: () => void;
  loadTransactionDetail: (txId: string) => Promise<TransactionDetail>;

  login: (email: string, password: string) => Promise<void>;
  register: (params: {
    email: string;
    full_name: string;
    password: string;
    phone?: string | null;
    role?: 'USER' | 'MERCHANT';
  }) => Promise<void>;
  logout: () => Promise<void>;

  refreshAll: () => Promise<void>;
  sendPayment: (req: CreateOutgoingTransactionRequest) => Promise<OutgoingTransactionResult>;
  prepareEnvelope: (
    txId: string,
    channel?: TransportChannel
  ) => Promise<OutgoingTransportEnvelope>;
  getSmsPayload: (txId: string) => Promise<string>;
  ingestIncomingPayload: (payload: IncomingTransportPayload) => Promise<IncomingTransactionResult>;
  confirmIncoming: (txId: string) => Promise<TransactionRecord>;
  rejectIncoming: (txId: string, reason?: string) => Promise<TransactionRecord>;
  addSimulatedAllowance: (amount: DecimalString) => Promise<OfflineAllowance>;
  reserveAuthorisedAllowance: (
    maxTotalMinor: number,
    maxTxMinor: number,
    ttlSeconds?: number
  ) => Promise<OfflineAllowance>;
  syncAllowances: () => Promise<OfflineAllowance[]>;
  provisionLocalDevice: (deviceId?: string) => Promise<DeviceRecord>;
  linkAndDepositBank: (params: {
    bank_name: string;
    account_number_last4: string;
    routing_code: string;
    amount_minor: number;
  }) => Promise<void>;
  depositToBankAccount: (linkedBankAccountId: string, amountMinor: number) => Promise<void>;
  sendOnlineTransfer: (recipientWalletId: string, amountMinor: number, note?: string) => Promise<void>;
  synchronizeNow: () => Promise<SyncBatchResponse | null>;
  recoverNow: () => Promise<RecoveryReport>;
  registerDevice: (req: RegisterDeviceRequest) => Promise<DeviceRecord>;
  attestDevice: (
    deviceId: string,
    fingerprintHash: string,
    isTampered?: boolean
  ) => Promise<DeviceRecord>;
  resetDemoState: () => Promise<void>;
}

const WalletContext = createContext<WalletContextValue | null>(null);

export function WalletProvider({
  children,
  serviceOverride,
  walletId: initialWalletId = DEFAULT_WALLET_ID,
}: {
  children: ReactNode;
  serviceOverride?: OfflineCashService;
  walletId?: string;
}) {
  const service = useMemo(
    () => serviceOverride ?? createOfflineCashService(),
    [serviceOverride]
  );
  const httpAdapter = service instanceof HttpOfflineCashAdapter ? service : null;
  const isHttpMode = httpAdapter !== null;

  const [walletId, setWalletId] = useState<string>(initialWalletId);
  const [authUser, setAuthUser] = useState<AuthUser | null>(null);
  const [backendWallets, setBackendWallets] = useState<BackendWallet[]>([]);
  const [backendBalance, setBackendBalance] = useState<BackendWalletBalance | null>(null);
  const [backendHistory, setBackendHistory] = useState<BackendWalletHistoryItem[]>([]);
  const [bankAccounts, setBankAccounts] = useState<LinkedBankAccount[]>([]);
  const [localDeviceBinding, setLocalDeviceBinding] = useState<LocalDeviceBinding | null>(null);

  const [activeScreen, setActiveScreen] = useState<AppScreen>('home');
  const [sendPrefill, setSendPrefill] = useState<SendPrefill | null>(null);
  const [selectedTxId, setSelectedTxId] = useState<string | null>(null);

  const [browserOnline, setBrowserOnline] = useState<boolean>(() =>
    typeof navigator !== 'undefined' ? navigator.onLine : true
  );
  const [simulatedOffline, setSimulatedOffline] = useState<boolean>(false);

  const [wallet, setWallet] = useState<WalletState | null>(null);
  const [allowances, setAllowances] = useState<OfflineAllowance[]>([]);
  const [transactions, setTransactions] = useState<TransactionRecord[]>([]);
  const [pendingTransactions, setPendingTransactions] = useState<TransactionRecord[]>([]);
  const [queueItems, setQueueItems] = useState<SyncQueueItem[]>([]);
  const [syncStatus, setSyncStatus] = useState<SyncStatusSummary | null>(null);
  const [lastRecoveryReport, setLastRecoveryReport] = useState<RecoveryReport | null>(null);
  const [lastSyncResponse, setLastSyncResponse] = useState<SyncBatchResponse | null>(null);
  const [sessionDevice, setSessionDevice] = useState<DeviceRecord | null>(null);

  const [loading, setLoading] = useState<boolean>(true);
  const [busyAction, setBusyAction] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const onOnline = () => setBrowserOnline(true);
    const onOffline = () => setBrowserOnline(false);
    window.addEventListener('online', onOnline);
    window.addEventListener('offline', onOffline);
    return () => {
      window.removeEventListener('online', onOnline);
      window.removeEventListener('offline', onOffline);
    };
  }, []);

  const isEffectivelyOnline = browserOnline && !simulatedOffline;
  const isAuthenticated = !isHttpMode || authUser !== null;

  const refreshWalletData = useCallback(
    async (targetWalletId: string) => {
      const [w, a, txs, pending, queue, sync] = await Promise.all([
        service.getWalletState(targetWalletId),
        service.listAllowances(targetWalletId),
        service.getTransactionHistory(targetWalletId),
        service.getPendingTransactions(targetWalletId),
        service.getQueueItems(targetWalletId),
        service.getSyncStatus(targetWalletId),
      ]);
      setWallet(w);
      setAllowances(a);
      setTransactions(txs);
      setPendingTransactions(pending);
      setQueueItems(queue);
      setSyncStatus(sync);

      if (httpAdapter) {
        const localDev = await httpAdapter.getLocalDevice(targetWalletId).catch(() => null);
        setLocalDeviceBinding(localDev);

        if (isEffectivelyOnline && httpAdapter.hasSessionTokens()) {
          const [bal, hist, banks] = await Promise.all([
            httpAdapter.getBackendBalance(targetWalletId).catch(() => null),
            httpAdapter.getBackendHistory(targetWalletId).catch(() => []),
            httpAdapter.listBankAccounts().catch(() => []),
          ]);
          if (bal) setBackendBalance(bal);
          setBackendHistory(hist);
          setBankAccounts(banks);
        }
      }
    },
    [httpAdapter, isEffectivelyOnline, service]
  );

  const bootstrapHttpSession = useCallback(async () => {
    if (!httpAdapter) return;
    setLoading(true);
    setError(null);
    if (!httpAdapter.hasSessionTokens()) {
      setAuthUser(null);
      setLoading(false);
      return;
    }
    try {
      const me = await httpAdapter.getMe();
      setAuthUser(me);
      await httpAdapter.bindWalletAgentSession().catch(() => {});

      let walletsList = await httpAdapter.listBackendWallets();
      if (walletsList.length === 0) {
        const created = await httpAdapter.createBackendWallet('INR');
        walletsList = [created];
      }
      setBackendWallets(walletsList);

      const primary = walletsList[0]!;
      setWalletId(primary.id);

      // Ensure local WalletEngine has the matching wallet initialized
      await httpAdapter.createWallet({
        wallet_id: primary.id,
        currency: primary.currency,
        owner_id: me.full_name || me.email,
      });

      // Auto-provision an Ed25519 device key inside the local Wallet Agent if none exists
      const existingBinding = await httpAdapter.getLocalDevice(primary.id).catch(() => null);
      if (!existingBinding) {
        const provisioned = await httpAdapter.provisionLocalDevice(primary.id).catch(() => null);
        if (provisioned) {
          setSessionDevice(provisioned);
        }
      }

      await refreshWalletData(primary.id);
    } catch (err) {
      setAuthUser(null);
      setError(err instanceof Error ? err.message : 'Unable to restore session.');
    } finally {
      setLoading(false);
    }
  }, [httpAdapter, refreshWalletData]);

  const refreshAll = useCallback(async () => {
    if (isHttpMode && !authUser) {
      return;
    }
    setError(null);
    try {
      await refreshWalletData(walletId);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load wallet state.');
    } finally {
      setLoading(false);
    }
  }, [authUser, isHttpMode, refreshWalletData, walletId]);

  useEffect(() => {
    if (isHttpMode) {
      void bootstrapHttpSession();
    } else {
      void refreshAll();
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [isHttpMode]);

  const navigate = useCallback(
    (screen: AppScreen, options?: { sendPrefill?: SendPrefill | null }) => {
      if (options?.sendPrefill !== undefined) {
        setSendPrefill(options.sendPrefill);
      }
      setActiveScreen(screen);
      setError(null);
    },
    []
  );

  const runAction = useCallback(
    async <T,>(label: string, fn: () => Promise<T>): Promise<T> => {
      setBusyAction(label);
      setError(null);
      try {
        const result = await fn();
        await refreshAll();
        return result;
      } catch (err) {
        const msg = err instanceof Error ? err.message : 'Operation failed.';
        setError(msg);
        throw err;
      } finally {
        setBusyAction(null);
      }
    },
    [refreshAll]
  );

  const login = useCallback(
    async (email: string, password: string) => {
      if (!httpAdapter) return;
      setBusyAction('auth');
      setError(null);
      try {
        await httpAdapter.login(email, password);
        await bootstrapHttpSession();
      } finally {
        setBusyAction(null);
      }
    },
    [bootstrapHttpSession, httpAdapter]
  );

  const register = useCallback(
    async (params: {
      email: string;
      full_name: string;
      password: string;
      phone?: string | null;
      role?: 'USER' | 'MERCHANT';
    }) => {
      if (!httpAdapter) return;
      setBusyAction('auth');
      setError(null);
      try {
        await httpAdapter.register(params);
        await bootstrapHttpSession();
      } finally {
        setBusyAction(null);
      }
    },
    [bootstrapHttpSession, httpAdapter]
  );

  const logout = useCallback(async () => {
    if (!httpAdapter) return;
    setBusyAction('auth');
    try {
      await httpAdapter.logout();
      setAuthUser(null);
      setWallet(null);
      setBackendBalance(null);
      setBackendWallets([]);
      setBackendHistory([]);
      setBankAccounts([]);
      setAllowances([]);
      setTransactions([]);
      setPendingTransactions([]);
      setQueueItems([]);
      setSyncStatus(null);
      setLocalDeviceBinding(null);
      setSessionDevice(null);
      setActiveScreen('home');
    } finally {
      setBusyAction(null);
    }
  }, [httpAdapter]);

  const sendPayment = useCallback(
    (req: CreateOutgoingTransactionRequest) =>
      runAction('send', () => service.createOutgoingTransaction(req)),
    [runAction, service]
  );

  const prepareEnvelope = useCallback(
    (txId: string, channel?: TransportChannel) => service.prepareOutgoingEnvelope(txId, channel),
    [service]
  );

  const getSmsPayload = useCallback(
    async (txId: string) => {
      if (httpAdapter) {
        const res = await httpAdapter.getOutgoingSmsPayload(txId);
        return res.sms_payload;
      }
      const env = await service.prepareOutgoingEnvelope(txId, TransportChannel.SMS);
      const jsonBytes = new TextEncoder().encode(JSON.stringify(env));
      let binary = '';
      for (const b of jsonBytes) binary += String.fromCharCode(b);
      return `OC1:${btoa(binary).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '')}`;
    },
    [httpAdapter, service]
  );

  const ingestIncomingPayload = useCallback(
    (payload: IncomingTransportPayload) =>
      runAction('receive', () => service.processIncomingTransaction(walletId, payload)),
    [runAction, service, walletId]
  );

  const confirmIncoming = useCallback(
    (txId: string) =>
      runAction('confirm', () => service.confirmIncomingTransaction(walletId, txId)),
    [runAction, service, walletId]
  );

  const rejectIncoming = useCallback(
    (txId: string, reason?: string) =>
      runAction('reject', () => service.rejectIncomingTransaction(walletId, txId, reason)),
    [runAction, service, walletId]
  );

  const addSimulatedAllowance = useCallback(
    (amount: DecimalString) =>
      runAction('allowance', () => service.grantSimulatedAllowance(walletId, amount)),
    [runAction, service, walletId]
  );

  const reserveAuthorisedAllowance = useCallback(
    (maxTotalMinor: number, maxTxMinor: number, ttlSeconds = 86400) => {
      if (!httpAdapter) {
        throw new Error('Authorised backend allowance reservation requires HTTP mode.');
      }
      return runAction('reserveAllowance', () =>
        httpAdapter.reserveAuthorisedAllowance(walletId, maxTotalMinor, maxTxMinor, ttlSeconds)
      );
    },
    [httpAdapter, runAction, walletId]
  );

  const syncAllowances = useCallback(() => {
    if (!httpAdapter) {
      return Promise.resolve(allowances);
    }
    return runAction('syncAllowances', () => httpAdapter.syncAllowancesFromBackend(walletId));
  }, [allowances, httpAdapter, runAction, walletId]);

  const provisionLocalDevice = useCallback(
    (deviceId?: string) => {
      if (!httpAdapter) {
        throw new Error('Local device provisioning requires HTTP mode.');
      }
      return runAction('provisionDevice', async () => {
        const record = await httpAdapter.provisionLocalDevice(walletId, deviceId);
        setSessionDevice(record);
        return record;
      });
    },
    [httpAdapter, runAction, walletId]
  );

  const linkAndDepositBank = useCallback(
    async (params: {
      bank_name: string;
      account_number_last4: string;
      routing_code: string;
      amount_minor: number;
    }) => {
      if (!httpAdapter) return;
      await runAction('bankDeposit', async () => {
        const linked = await httpAdapter.linkBankAccount({
          wallet_id: walletId,
          external_account_ref: `ext-${walletId}-${Date.now()}`,
          account_number_last4: params.account_number_last4,
          bank_name: params.bank_name,
          routing_code: params.routing_code,
        });
        await httpAdapter.depositFromBank({
          linked_bank_account_id: linked.id,
          amount_minor: params.amount_minor,
          currency: wallet?.currency ?? 'INR',
          idempotency_key: `dep-${Date.now()}-${Math.random().toString(36).slice(2, 10)}`,
        });
      });
    },
    [httpAdapter, runAction, wallet?.currency, walletId]
  );

  const depositToBankAccount = useCallback(
    async (linkedBankAccountId: string, amountMinor: number) => {
      if (!httpAdapter) return;
      await runAction('bankDeposit', async () => {
        await httpAdapter.depositFromBank({
          linked_bank_account_id: linkedBankAccountId,
          amount_minor: amountMinor,
          currency: wallet?.currency ?? 'INR',
          idempotency_key: `dep-${Date.now()}-${Math.random().toString(36).slice(2, 10)}`,
        });
      });
    },
    [httpAdapter, runAction, wallet?.currency]
  );

  const sendOnlineTransfer = useCallback(
    async (recipientWalletId: string, amountMinor: number, note?: string) => {
      if (!httpAdapter) return;
      await runAction('onlineTransfer', async () => {
        await httpAdapter.onlineTransfer({
          sender_wallet_id: walletId,
          recipient_wallet_id: recipientWalletId,
          amount_minor: amountMinor,
          currency: wallet?.currency ?? 'INR',
          idempotency_key: `otx-${Date.now()}-${Math.random().toString(36).slice(2, 10)}`,
          note: note || null,
        });
      });
    },
    [httpAdapter, runAction, wallet?.currency, walletId]
  );

  const synchronizeNow = useCallback(async () => {
    if (!isEffectivelyOnline) {
      const msg = 'Device is currently offline. Connect to the internet before synchronizing.';
      setError(msg);
      throw new Error(msg);
    }
    return runAction('sync', async () => {
      if (httpAdapter) {
        await httpAdapter.bindWalletAgentSession().catch(() => {});
      }
      const response = await service.synchronize(walletId);
      setLastSyncResponse(response);
      return response;
    });
  }, [httpAdapter, isEffectivelyOnline, runAction, service, walletId]);

  const recoverNow = useCallback(
    () =>
      runAction('recover', async () => {
        const report = await service.recoverWallet(walletId);
        setLastRecoveryReport(report);
        return report;
      }),
    [runAction, service, walletId]
  );

  const registerDevice = useCallback(
    (req: RegisterDeviceRequest) =>
      runAction('registerDevice', async () => {
        const record = await service.registerDevice(req);
        setSessionDevice(record);
        return record;
      }),
    [runAction, service]
  );

  const attestDevice = useCallback(
    (deviceId: string, fingerprintHash: string, isTampered = false) =>
      runAction('attestDevice', async () => {
        const challenge = await service.requestAttestationChallenge(deviceId);
        const response: DeviceAttestationResponse = {
          challenge_id: challenge.challenge_id,
          device_id: deviceId,
          nonce_b64: challenge.nonce_b64,
          fingerprint_hash: fingerprintHash,
          device_clock: new Date().toISOString(),
          is_rooted_or_tampered: isTampered,
          signature_b64: `SIMULATED_ATTESTATION_${challenge.challenge_id}`.padEnd(64, '0'),
        };
        const record = await service.verifyAttestation(response);
        setSessionDevice(record);
        return record;
      }),
    [runAction, service]
  );

  const resetDemoState = useCallback(async () => {
    if (service instanceof MockOfflineCashAdapter) {
      setBusyAction('reset');
      setError(null);
      try {
        service.resetDemoState();
        setLastRecoveryReport(null);
        setLastSyncResponse(null);
        setSessionDevice(null);
        await refreshAll();
      } finally {
        setBusyAction(null);
      }
    }
  }, [refreshAll, service]);

  const value: WalletContextValue = {
    service,
    isHttpMode,
    isAuthenticated,
    authUser,
    walletId,
    activeScreen,
    navigate,
    sendPrefill,
    clearSendPrefill: () => setSendPrefill(null),
    browserOnline,
    simulatedOffline,
    setSimulatedOffline,
    isEffectivelyOnline,
    wallet,
    backendWallets,
    backendBalance,
    backendHistory,
    bankAccounts,
    localDeviceBinding,
    allowances,
    transactions,
    pendingTransactions,
    queueItems,
    syncStatus,
    lastRecoveryReport,
    lastSyncResponse,
    sessionDevice,
    loading,
    busyAction,
    error,
    clearError: () => setError(null),
    selectedTxId,
    openTransactionDetail: (txId) => setSelectedTxId(txId),
    closeTransactionDetail: () => setSelectedTxId(null),
    loadTransactionDetail: (txId) => service.getTransactionDetails(txId),
    login,
    register,
    logout,
    refreshAll,
    sendPayment,
    prepareEnvelope,
    getSmsPayload,
    ingestIncomingPayload,
    confirmIncoming,
    rejectIncoming,
    addSimulatedAllowance,
    reserveAuthorisedAllowance,
    syncAllowances,
    provisionLocalDevice,
    linkAndDepositBank,
    depositToBankAccount,
    sendOnlineTransfer,
    synchronizeNow,
    recoverNow,
    registerDevice,
    attestDevice,
    resetDemoState,
  };

  return <WalletContext.Provider value={value}>{children}</WalletContext.Provider>;
}

export function useWallet(): WalletContextValue {
  const ctx = useContext(WalletContext);
  if (!ctx) {
    throw new Error('useWallet must be used inside a WalletProvider');
  }
  return ctx;
}
