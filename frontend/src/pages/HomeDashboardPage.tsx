import {
  ArrowDownLeft,
  ArrowUpRight,
  ChevronRight,
  Clock,
  Landmark,
  QrCode,
  RefreshCw,
  ShieldCheck,
  Wallet,
} from 'lucide-react';
import { EmptyState, LoadingState } from '../components/common/EmptyState';
import { PaymentIllustration } from '../components/common/PaymentIllustration';
import { StatusBadge } from '../components/common/StatusBadge';
import { BackendHistoryListItem } from '../components/transactions/BackendHistoryListItem';
import { TransactionListItem } from '../components/transactions/TransactionListItem';
import { useWallet } from '../state/WalletContext';
import { TransactionStatus } from '../types';
import { formatRelativeTime, getGreeting } from '../utils/format';
import { formatCurrency, fromMinorUnits } from '../utils/money';

export function HomeDashboardPage() {
  const {
    wallet,
    isHttpMode,
    authUser,
    backendBalance,
    backendHistory,
    localDeviceBinding,
    transactions,
    syncStatus,
    loading,
    isEffectivelyOnline,
    internetOnline,
    walletAgentAvailable,
    backendAvailable,
    navigate,
    openTransactionDetail,
    synchronizeNow,
    busyAction,
  } = useWallet();

  if (loading && !wallet) {
    return <LoadingState message="Loading OfflineCash dashboard..." />;
  }

  if (!wallet) {
    return (
      <EmptyState
        icon={<Wallet size={24} />}
        title="Wallet unavailable"
        description="Unable to load local wallet state. Check Profile & Settings or ensure the Local Wallet Agent is running."
      />
    );
  }

  const localTransactionIds = new Set(transactions.map((tx) => tx.transaction_id));
  const recentActivities = [
    ...transactions.map((item) => ({
      source: 'local' as const,
      item,
      createdAt: item.created_at,
    })),
    ...backendHistory
      .filter((item) => !localTransactionIds.has(item.tx_id))
      .map((item) => ({ source: 'backend' as const, item, createdAt: item.created_at })),
  ]
    .sort((a, b) => Date.parse(b.createdAt) - Date.parse(a.createdAt))
    .slice(0, 5);
  const displayOwner = authUser?.full_name ?? wallet.owner_id ?? 'OfflineCash User';
  const displayDeviceId = localDeviceBinding?.device_id ?? wallet.device_id ?? 'Unbound';
  const pendingSyncCount =
    (syncStatus?.pending_sync_count ?? 0) + (syncStatus?.submitted_count ?? 0);
  const hasDisputedTransactions =
    (syncStatus?.disputed_count ?? 0) > 0 ||
    transactions.some((tx) => tx.status === TransactionStatus.DISPUTED);
  const hasFailedTransactions =
    (syncStatus?.failed_sync_count ?? 0) > 0 ||
    transactions.some(
      (tx) =>
        tx.status === TransactionStatus.REJECTED || tx.status === TransactionStatus.EXPIRED
    );
  const hasUnsettledTransactions =
    pendingSyncCount > 0 ||
    (syncStatus?.awaiting_validation_count ?? 0) > 0 ||
    (syncStatus?.incoming_provisional_count ?? 0) > 0 ||
    transactions.some(
      (tx) =>
        tx.status === TransactionStatus.CREATED ||
        tx.status === TransactionStatus.SIGNED ||
        tx.status === TransactionStatus.DELIVERED ||
        tx.status === TransactionStatus.PROVISIONAL ||
        tx.status === TransactionStatus.OFFLINE_ACCEPTED ||
        tx.status === TransactionStatus.SYNC_PENDING ||
        tx.status === TransactionStatus.VALIDATED ||
        tx.status === TransactionStatus.SETTLEMENT_PENDING
    );
  const hasAuthoritativeSettlement = transactions.some(
    (tx) =>
      tx.status === TransactionStatus.SETTLED &&
      tx.synced_at !== null &&
      tx.settled_at !== null
  );
  const syncBadgeStatus = hasDisputedTransactions
    ? TransactionStatus.DISPUTED
    : hasFailedTransactions
      ? TransactionStatus.REJECTED
      : (syncStatus?.awaiting_validation_count ?? 0) > 0 ||
          transactions.some(
            (tx) =>
              tx.status === TransactionStatus.VALIDATED ||
              tx.status === TransactionStatus.SETTLEMENT_PENDING
          )
        ? TransactionStatus.SETTLEMENT_PENDING
        : hasUnsettledTransactions
          ? TransactionStatus.SYNC_PENDING
          : hasAuthoritativeSettlement
            ? TransactionStatus.SETTLED
            : null;

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
      {/* Greeting Header */}
      <div className="oc-card-header" style={{ marginBottom: 0 }}>
        <div>
          <div style={{ fontSize: '0.82rem', color: 'var(--oc-text-muted)', fontWeight: 500 }}>
            {getGreeting()}, {displayOwner}
          </div>
          <div style={{ fontSize: '1.15rem', fontWeight: 700 }}>{wallet.wallet_id}</div>
        </div>
        <button
          type="button"
          className="oc-btn oc-btn-secondary oc-btn-sm"
          onClick={() => navigate('profile')}
        >
          <ShieldCheck size={15} />
          <span>Device: {displayDeviceId}</span>
        </button>
      </div>

      {/* Hero Wallet Balance Card */}
      <section className="oc-hero-card" aria-label="Wallet balance overview">
        <div className="oc-hero-balance-row">
          <div>
            <div style={{ fontSize: '0.8rem', opacity: 0.88, fontWeight: 500 }}>
              Available Offline Balance
            </div>
            <div className="oc-hero-amount">
              {formatCurrency(wallet.available_offline_balance, wallet.currency)}
            </div>
            <div style={{ fontSize: '0.78rem', opacity: 0.85 }}>
              Spendable immediately via QR / SMS offline voucher · Status:{' '}
              <strong>{wallet.status}</strong>
            </div>
          </div>
          <PaymentIllustration />
        </div>

        <div className="oc-hero-submetrics">
          <div className="oc-hero-submetric">
            <div className="oc-hero-submetric-label">Authorised Allowance</div>
            <div className="oc-hero-submetric-val">
              {formatCurrency(wallet.authorised_offline_allowance, wallet.currency)}
            </div>
          </div>
          <div className="oc-hero-submetric">
            <div className="oc-hero-submetric-label">Pending Outgoing</div>
            <div className="oc-hero-submetric-val">
              {formatCurrency(wallet.total_outgoing_pending, wallet.currency)}
            </div>
          </div>
          <div className="oc-hero-submetric">
            <div className="oc-hero-submetric-label">Provisional Incoming</div>
            <div className="oc-hero-submetric-val">
              {formatCurrency(wallet.total_incoming_provisional, wallet.currency)}
            </div>
          </div>
        </div>
      </section>

      {/* Authoritative Backend Ledger Summary (HTTP Mode) */}
      {isHttpMode && (
        <section className="oc-card" aria-label="Authoritative backend balance">
          <div className="oc-card-header">
            <h2 className="oc-card-title">
              <Landmark size={18} color="var(--oc-purple-700)" />
              Authoritative Backend Ledger
            </h2>
            <span className="oc-badge oc-badge-success">Source of Truth</span>
          </div>
          <div className="oc-stat-grid">
            <div className="oc-stat-tile">
              <div className="oc-stat-label">Backend Available</div>
              <div className="oc-stat-value">
                {backendBalance
                  ? formatCurrency(
                      fromMinorUnits(backendBalance.available_minor),
                      backendBalance.currency
                    )
                  : 'Unavailable'}
              </div>
            </div>
            <div className="oc-stat-tile">
              <div className="oc-stat-label">Backend Reserved (Offline)</div>
              <div className="oc-stat-value">
                {backendBalance
                  ? formatCurrency(
                      fromMinorUnits(backendBalance.reserved_minor),
                      backendBalance.currency
                    )
                  : 'Unavailable'}
              </div>
            </div>
            <div className="oc-stat-tile">
              <div className="oc-stat-label">Main Wallet Balance</div>
              <div className="oc-stat-value">
                {backendBalance
                  ? formatCurrency(
                      fromMinorUnits(backendBalance.ledger_balance_minor),
                      backendBalance.currency
                    )
                  : 'Unavailable'}
              </div>
              <div className="oc-stat-label">
                {backendBalance
                  ? 'Authoritative funds, including offline reserves'
                  : 'Unable to retrieve authoritative backend balance'}
              </div>
            </div>
          </div>
        </section>
      )}

      {/* PhonePe-inspired Quick Actions */}
      <section aria-label="Quick payment actions">
        <div className="oc-quick-grid">
          <button type="button" className="oc-quick-btn" onClick={() => navigate('scan')}>
            <span className="oc-quick-icon">
              <QrCode size={21} />
            </span>
            <span>Scan QR / SMS</span>
          </button>

          <button type="button" className="oc-quick-btn" onClick={() => navigate('send')}>
            <span className="oc-quick-icon">
              <ArrowUpRight size={21} />
            </span>
            <span>Send Money</span>
          </button>

          <button type="button" className="oc-quick-btn" onClick={() => navigate('receive')}>
            <span className="oc-quick-icon">
              <ArrowDownLeft size={21} />
            </span>
            <span>Receive</span>
          </button>

          <button type="button" className="oc-quick-btn" onClick={() => navigate('wallet')}>
            <span className="oc-quick-icon">
              <Wallet size={21} />
            </span>
            <span>Offline Wallet</span>
          </button>
        </div>
      </section>

      {/* Main Content Split on Desktop */}
      <div className="oc-dashboard-grid">
        {/* Recent Transactions */}
        <section className="oc-card" aria-label="Recent transactions">
          <div className="oc-card-header">
            <h2 className="oc-card-title">
              <Clock size={18} color="var(--oc-purple-700)" />
              Recent Transactions
            </h2>
            <button
              type="button"
              className="oc-btn oc-btn-outline oc-btn-sm"
              onClick={() => navigate('history')}
            >
              <span>View All</span>
              <ChevronRight size={15} />
            </button>
          </div>

          {recentActivities.length === 0 ? (
            <EmptyState
              icon={<Clock size={22} />}
              title="No transactions yet"
              description="Send an offline payment or scan an incoming voucher QR to see activity here."
            />
          ) : (
            <div className="oc-tx-list">
              {recentActivities.map((activity) =>
                activity.source === 'local' ? (
                  <TransactionListItem
                    key={activity.item.transaction_id}
                    tx={activity.item}
                    onSelect={openTransactionDetail}
                  />
                ) : (
                  <BackendHistoryListItem key={activity.item.tx_id} item={activity.item} />
                )
              )}
            </div>
          )}
        </section>

        {/* Synchronization Status Panel */}
        <section className="oc-card" aria-label="Synchronization status">
          <div className="oc-card-header">
            <h2 className="oc-card-title">
              <RefreshCw size={18} color="var(--oc-purple-700)" />
              Synchronization Status
            </h2>
            <StatusBadge status={syncBadgeStatus ?? 'Not synced yet'} />
          </div>

          <div className="oc-stat-grid" style={{ marginBottom: 14 }}>
            <div className="oc-stat-tile">
              <div className="oc-stat-label">Last Sync</div>
              <div style={{ fontWeight: 700, fontSize: '0.9rem' }}>
                {formatRelativeTime(syncStatus?.last_sync_at)}
              </div>
            </div>
            <div className="oc-stat-tile">
              <div className="oc-stat-label">Pending Sync</div>
              <div className="oc-stat-value">{pendingSyncCount}</div>
            </div>
            <div className="oc-stat-tile">
              <div className="oc-stat-label">Awaiting Settlement</div>
              <div className="oc-stat-value">{syncStatus?.awaiting_validation_count ?? 0}</div>
            </div>
            <div className="oc-stat-tile">
              <div className="oc-stat-label">Provisional Hold</div>
              <div className="oc-stat-value">{syncStatus?.incoming_provisional_count ?? 0}</div>
            </div>
            <div className="oc-stat-tile">
              <div className="oc-stat-label">Failed / Disputed</div>
              <div className="oc-stat-value">
                {(syncStatus?.failed_sync_count ?? 0) + (syncStatus?.disputed_count ?? 0)}
              </div>
            </div>
          </div>

          <div
            className="oc-row-wrap"
            style={{ marginBottom: 12, fontSize: '0.78rem', gap: 8 }}
            aria-label="Service availability summary"
          >
            <span className={`oc-pill ${internetOnline && isEffectivelyOnline ? 'oc-pill-online' : 'oc-pill-offline'}`}>
              Internet: {isEffectivelyOnline ? 'Connected' : 'Offline'}
            </span>
            <span className={`oc-pill ${walletAgentAvailable ? 'oc-pill-online' : 'oc-pill-offline'}`}>
              Wallet Agent: {walletAgentAvailable ? 'Ready' : 'Unavailable'}
            </span>
            <span className={`oc-pill ${backendAvailable ? 'oc-pill-online' : 'oc-pill-offline'}`}>
              Backend: {backendAvailable ? 'Reachable' : 'Unreachable'}
            </span>
          </div>

          <div className="oc-row-wrap">
            <button
              type="button"
              className="oc-btn oc-btn-primary"
              style={{ flex: 1 }}
              disabled={
                !isEffectivelyOnline ||
                !backendAvailable ||
                !walletAgentAvailable ||
                busyAction !== null
              }
              onClick={() => void synchronizeNow().catch(() => {})}
            >
              <RefreshCw size={16} />
              <span>
                {busyAction === 'sync'
                  ? 'Syncing...'
                  : !isEffectivelyOnline
                    ? 'Offline (Sync Paused)'
                    : !backendAvailable
                      ? 'Backend Unreachable'
                      : 'Sync Now'}
              </span>
            </button>
            <button
              type="button"
              className="oc-btn oc-btn-secondary"
              onClick={() => navigate('sync')}
            >
              Sync Centre
            </button>
          </div>
        </section>
      </div>
    </div>
  );
}
