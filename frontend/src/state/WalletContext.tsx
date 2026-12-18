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
  MockOfflineCashAdapter,
  createOfflineCashService,
  type OfflineCashService,
} from '../services';
import type {
  CreateOutgoingTransactionRequest,
  DeviceAttestationResponse,
  DeviceRecord,
  IncomingTransactionResult,
  IncomingTransportPayload,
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
  TransportChannel,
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

  refreshAll: () => Promise<void>;
  sendPayment: (req: CreateOutgoingTransactionRequest) => Promise<OutgoingTransactionResult>;
  prepareEnvelope: (
    txId: string,
    channel?: TransportChannel
  ) => Promise<OutgoingTransportEnvelope>;
  ingestIncomingPayload: (payload: IncomingTransportPayload) => Promise<IncomingTransactionResult>;
  confirmIncoming: (txId: string) => Promise<TransactionRecord>;
  rejectIncoming: (txId: string, reason?: string) => Promise<TransactionRecord>;
  addSimulatedAllowance: (amount: DecimalString) => Promise<OfflineAllowance>;
  synchronizeNow: () => Promise<SyncBatchResponse | null>;
  recoverNow: () => Promise<RecoveryReport>;
  registerDevice: (req: RegisterDeviceRequest) => Promise<DeviceRecord>;
  attestDevice: (deviceId: string, fingerprintHash: string, isTampered?: boolean) => Promise<DeviceRecord>;
  resetDemoState: () => Promise<void>;
}

const WalletContext = createContext<WalletContextValue | null>(null);

export function WalletProvider({
  children,
  serviceOverride,
  walletId = DEFAULT_WALLET_ID,
}: {
  children: ReactNode;
  serviceOverride?: OfflineCashService;
  walletId?: string;
}) {
  const service = useMemo(
    () => serviceOverride ?? createOfflineCashService(),
    [serviceOverride]
  );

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

  const refreshAll = useCallback(async () => {
    setError(null);
    try {
      const [w, a, txs, pending, queue, sync] = await Promise.all([
        service.getWalletState(walletId),
        service.listAllowances(walletId),
        service.getTransactionHistory(walletId),
        service.getPendingTransactions(walletId),
        service.getQueueItems(walletId),
        service.getSyncStatus(walletId),
      ]);
      setWallet(w);
      setAllowances(a);
      setTransactions(txs);
      setPendingTransactions(pending);
      setQueueItems(queue);
      setSyncStatus(sync);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load wallet state.');
    } finally {
      setLoading(false);
    }
  }, [service, walletId]);

  useEffect(() => {
    void refreshAll();
  }, [refreshAll]);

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

  const sendPayment = useCallback(
    (req: CreateOutgoingTransactionRequest) =>
      runAction('send', () => service.createOutgoingTransaction(req)),
    [runAction, service]
  );

  const prepareEnvelope = useCallback(
    (txId: string, channel?: TransportChannel) =>
      service.prepareOutgoingEnvelope(txId, channel),
    [service]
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

  const synchronizeNow = useCallback(async () => {
    if (!isEffectivelyOnline) {
      const msg = 'Device is currently offline. Connect to the internet before synchronizing.';
      setError(msg);
      throw new Error(msg);
    }
    return runAction('sync', async () => {
      const response = await service.synchronize(walletId);
      setLastSyncResponse(response);
      return response;
    });
  }, [isEffectivelyOnline, runAction, service, walletId]);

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
    refreshAll,
    sendPayment,
    prepareEnvelope,
    ingestIncomingPayload,
    confirmIncoming,
    rejectIncoming,
    addSimulatedAllowance,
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
