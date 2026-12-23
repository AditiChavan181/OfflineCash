import {
  createContext,
  useCallback,
  useContext,
  useMemo,
  useState,
  type ReactNode,
} from 'react';
import {
  AllowanceStatus,
  TransactionDirection,
  TransactionStatus,
} from '../types';
import { formatCurrency } from '../utils/money';
import { useWallet, type AppScreen } from './WalletContext';

export type NotificationCategory = 'transaction' | 'allowance' | 'sync' | 'security';
export type NotificationTone = 'neutral' | 'sage' | 'sand' | 'danger';

export interface AppNotification {
  id: string;
  title: string;
  body: string;
  category: NotificationCategory;
  tone: NotificationTone;
  timestamp: string;
  read: boolean;
  actionLabel?: string;
  targetScreen?: AppScreen;
  transactionId?: string;
}

const READ_IDS_KEY = 'offlinecash.notifications.read.v1';

function readStoredReadIds(): string[] {
  try {
    if (typeof localStorage === 'undefined') return [];
    const raw = localStorage.getItem(READ_IDS_KEY);
    if (!raw) return [];
    const parsed = JSON.parse(raw);
    return Array.isArray(parsed) ? parsed.filter((x): x is string => typeof x === 'string') : [];
  } catch {
    return [];
  }
}

function writeStoredReadIds(ids: Set<string>): void {
  try {
    if (typeof localStorage === 'undefined') return;
    localStorage.setItem(READ_IDS_KEY, JSON.stringify(Array.from(ids).slice(-200)));
  } catch {
    // Ignore storage errors
  }
}

interface NotificationContextValue {
  notifications: AppNotification[];
  unreadCount: number;
  markAsRead: (id: string) => void;
  markAllAsRead: () => void;
  markAsUnread: (id: string) => void;
}

const NotificationContext = createContext<NotificationContextValue | null>(null);

export function NotificationProvider({ children }: { children: ReactNode }) {
  const { transactions, allowances, syncStatus, isEffectivelyOnline, wallet } = useWallet();
  const [readIds, setReadIds] = useState<Set<string>>(() => new Set(readStoredReadIds()));

  const notifications = useMemo<AppNotification[]>(() => {
    const items: Omit<AppNotification, 'read'>[] = [];

    if (!isEffectivelyOnline) {
      items.push({
        id: 'sys-offline-mode',
        title: 'Operating in Offline Mode',
        body: 'Payments signed now remain safely queued locally and will settle once internet connectivity returns.',
        category: 'sync',
        tone: 'sand',
        timestamp: new Date().toISOString(),
        actionLabel: 'Open Sync Centre',
        targetScreen: 'sync',
      });
    }

    if ((syncStatus?.failed_sync_count ?? 0) > 0 || (syncStatus?.disputed_count ?? 0) > 0) {
      const count = (syncStatus?.failed_sync_count ?? 0) + (syncStatus?.disputed_count ?? 0);
      items.push({
        id: `sync-flagged-${count}`,
        title: `${count} transaction${count === 1 ? '' : 's'} need attention`,
        body: 'Review rejected or disputed items in the Synchronization Centre.',
        category: 'sync',
        tone: 'danger',
        timestamp: syncStatus?.last_sync_at ?? new Date().toISOString(),
        actionLabel: 'Inspect Sync',
        targetScreen: 'sync',
      });
    }

    if ((syncStatus?.pending_sync_count ?? 0) > 0) {
      const count = syncStatus?.pending_sync_count ?? 0;
      items.push({
        id: `sync-pending-${count}`,
        title: `${count} offline payment${count === 1 ? '' : 's'} pending settlement`,
        body: 'Synchronize when online to commit signed vouchers to the authoritative ledger.',
        category: 'sync',
        tone: 'sand',
        timestamp: syncStatus?.last_sync_at ?? new Date().toISOString(),
        actionLabel: 'Go to Sync Centre',
        targetScreen: 'sync',
      });
    }

    for (const tx of transactions.slice(0, 12)) {
      const isIncoming = tx.direction === TransactionDirection.INCOMING;
      const amt = formatCurrency(tx.amount, tx.currency);
      const peer = isIncoming ? tx.sender_wallet_id : tx.receiver_wallet_id;

      if (tx.status === TransactionStatus.PROVISIONAL) {
        items.push({
          id: `tx-prov-${tx.transaction_id}`,
          title: `Provisional payment received · ${amt}`,
          body: `From ${peer}. Held separately and unspendable until online settlement.`,
          category: 'transaction',
          tone: 'sand',
          timestamp: tx.created_at,
          actionLabel: 'Review Receipt',
          targetScreen: 'receive',
          transactionId: tx.transaction_id,
        });
      } else if (tx.status === TransactionStatus.OFFLINE_ACCEPTED) {
        items.push({
          id: `tx-acc-${tx.transaction_id}`,
          title: `Incoming receipt accepted offline · ${amt}`,
          body: `Confirmed locally from ${peer}. Waiting for backend settlement.`,
          category: 'transaction',
          tone: 'sand',
          timestamp: tx.updated_at,
          actionLabel: 'View Details',
          transactionId: tx.transaction_id,
        });
      } else if (tx.status === TransactionStatus.SETTLED) {
        items.push({
          id: `tx-settled-${tx.transaction_id}`,
          title: `${isIncoming ? 'Settled incoming' : 'Settled payment'} · ${amt}`,
          body: `${isIncoming ? 'From' : 'To'} ${peer} · Finalized on ledger.`,
          category: 'transaction',
          tone: 'sage',
          timestamp: tx.settled_at ?? tx.updated_at,
          actionLabel: 'View Receipt',
          transactionId: tx.transaction_id,
        });
      } else if (
        tx.status === TransactionStatus.REJECTED ||
        tx.status === TransactionStatus.DISPUTED
      ) {
        items.push({
          id: `tx-flag-${tx.transaction_id}`,
          title: `Transaction ${tx.status.toLowerCase()} · ${amt}`,
          body: tx.failure_reason ?? `Check verification status with ${peer}.`,
          category: 'security',
          tone: 'danger',
          timestamp: tx.updated_at,
          actionLabel: 'Inspect',
          transactionId: tx.transaction_id,
        });
      } else if (tx.status === TransactionStatus.SIGNED || tx.status === TransactionStatus.DELIVERED) {
        items.push({
          id: `tx-out-${tx.transaction_id}`,
          title: `Voucher signed · ${amt}`,
          body: `Reserved for ${peer}. Awaiting backend sync for final settlement.`,
          category: 'transaction',
          tone: 'neutral',
          timestamp: tx.created_at,
          actionLabel: 'View Details',
          transactionId: tx.transaction_id,
        });
      }
    }

    for (const a of allowances.slice(0, 4)) {
      if (a.status === AllowanceStatus.ACTIVE) {
        items.push({
          id: `alw-active-${a.allowance_id}`,
          title: `Offline allowance active · ${formatCurrency(a.remaining_amount, a.currency)} left`,
          body: `Allocated ${formatCurrency(a.authorised_amount, a.currency)}${a.is_simulated ? ' (Simulated)' : ' · Signed certificate'}.`,
          category: 'allowance',
          tone: 'sage',
          timestamp: a.issued_at,
          actionLabel: 'Manage Wallet',
          targetScreen: 'wallet',
        });
      } else if (a.status === AllowanceStatus.EXPIRED || a.status === AllowanceStatus.REVOKED) {
        items.push({
          id: `alw-exp-${a.allowance_id}`,
          title: `Allowance ${a.status.toLowerCase()}`,
          body: `Allowance ${a.allowance_id} is no longer spendable offline.`,
          category: 'allowance',
          tone: 'danger',
          timestamp: a.updated_at,
          actionLabel: 'Open Wallet',
          targetScreen: 'wallet',
        });
      }
    }

    if (items.length === 0 && wallet) {
      items.push({
        id: `welcome-${wallet.wallet_id}`,
        title: 'OfflineCash wallet ready',
        body: 'Reserve an offline allowance or scan a voucher QR to begin making resilient payments.',
        category: 'security',
        tone: 'sage',
        timestamp: wallet.created_at,
        actionLabel: 'Open Offline Wallet',
        targetScreen: 'wallet',
      });
    }

    return items
      .sort((a, b) => Date.parse(b.timestamp) - Date.parse(a.timestamp))
      .map((item) => ({ ...item, read: readIds.has(item.id) }));
  }, [allowances, isEffectivelyOnline, readIds, syncStatus, transactions, wallet]);

  const unreadCount = useMemo(
    () => notifications.reduce((acc, n) => acc + (n.read ? 0 : 1), 0),
    [notifications]
  );

  const markAsRead = useCallback((id: string) => {
    setReadIds((prev) => {
      if (prev.has(id)) return prev;
      const next = new Set(prev);
      next.add(id);
      writeStoredReadIds(next);
      return next;
    });
  }, []);

  const markAsUnread = useCallback((id: string) => {
    setReadIds((prev) => {
      if (!prev.has(id)) return prev;
      const next = new Set(prev);
      next.delete(id);
      writeStoredReadIds(next);
      return next;
    });
  }, []);

  const markAllAsRead = useCallback(() => {
    setReadIds((prev) => {
      const next = new Set(prev);
      for (const n of notifications) next.add(n.id);
      writeStoredReadIds(next);
      return next;
    });
  }, [notifications]);

  const value = useMemo<NotificationContextValue>(
    () => ({ notifications, unreadCount, markAsRead, markAllAsRead, markAsUnread }),
    [notifications, unreadCount, markAsRead, markAllAsRead, markAsUnread]
  );

  return <NotificationContext.Provider value={value}>{children}</NotificationContext.Provider>;
}

export function useNotifications(): NotificationContextValue {
  const ctx = useContext(NotificationContext);
  if (!ctx) {
    throw new Error('useNotifications must be used inside a NotificationProvider');
  }
  return ctx;
}
