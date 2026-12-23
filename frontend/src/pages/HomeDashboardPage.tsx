import { useState } from 'react';
import {
  ArrowDownLeft,
  ArrowUpRight,
  BarChart3,
  ChevronRight,
  Clock,
  Eye,
  EyeOff,
  Landmark,
  Plus,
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
import { TransactionDirection, TransactionStatus } from '../types';
import { formatRelativeTime, getGreeting } from '../utils/format';
import { formatCurrency, fromMinorUnits, toMinorUnits } from '../utils/money';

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

  const [hideBalances, setHideBalances] = useState(false);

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

  const mask = (formatted: string) => (hideBalances ? '₹••••••' : formatted);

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

  // Allowance utilization meter
  const authorisedMinor = Math.max(0, toMinorUnits(wallet.authorised_offline_allowance));
  const availableMinor = Math.max(0, toMinorUnits(wallet.available_offline_balance));
  const allowanceRemainingPct =
    authorisedMinor > 0 ? Math.min(100, Math.round((availableMinor / authorisedMinor) * 100)) : 0;

  // Quick flow overview totals from local history
  const totalInMinor = transactions
    .filter((tx) => tx.direction === TransactionDirection.INCOMING && tx.status !== TransactionStatus.REJECTED)
    .reduce((acc, tx) => acc + toMinorUnits(tx.amount), 0);
  const totalOutMinor = transactions
    .filter((tx) => tx.direction === TransactionDirection.OUTGOING && tx.status !== TransactionStatus.REJECTED)
    .reduce((acc, tx) => acc + toMinorUnits(tx.amount), 0);
  const flowBase = Math.max(totalInMinor, totalOutMinor, 1);

  return (
    <div className="oc-stack-lg">
      {/* Welcome Row */}
      <div className="oc-greeting-row">
        <div>
          <div className="oc-greeting-kicker">
            {getGreeting()}, {displayOwner}
          </div>
          <div className="oc-greeting-name">Your OfflineCash Overview</div>
          <div className="oc-greeting-id">{wallet.wallet_id}</div>
        </div>
        <div className="oc-row-wrap" style={{ gap: 8 }}>
          <button
            type="button"
            className="oc-btn oc-btn-outline oc-btn-sm"
            onClick={() => navigate('profile')}
          >
            <ShieldCheck size={14} color="var(--oc-success)" />
            <span>Device: {displayDeviceId}</span>
          </button>
        </div>
      </div>

      {/* Signature Hero Balance Card */}
      <section className="oc-hero-card" aria-label="Wallet balance overview">
        <div className="oc-hero-top-row">
          <span className="oc-hero-chip">
            <span className="oc-diag-dot ok" aria-hidden="true" />
            <span>{wallet.currency} · Offline Wallet</span>
          </span>
          <div className="oc-row-wrap" style={{ gap: 8 }}>
            <button
              type="button"
              className="oc-hero-eye-btn"
              onClick={() => setHideBalances((prev) => !prev)}
              aria-label={hideBalances ? 'Show balances' : 'Hide balances'}
              title={hideBalances ? 'Show balances' : 'Hide balances'}
            >
              {hideBalances ? <Eye size={14} /> : <EyeOff size={14} />}
            </button>
            <StatusBadge status={wallet.status} />
          </div>
        </div>

        <div className="oc-hero-balance-row">
          <div>
            <div className="oc-hero-label">Available Offline Balance</div>
            <div className="oc-hero-amount">
              {mask(formatCurrency(wallet.available_offline_balance, wallet.currency))}
            </div>
            <div className="oc-hero-caption">
              Spendable immediately via signed QR, SMS, or nearby Bluetooth voucher
            </div>
          </div>
          <div className="oc-hide-xs">
            <PaymentIllustration />
          </div>
        </div>

        {authorisedMinor > 0 && (
          <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
            <div
              style={{
                display: 'flex',
                justifyContent: 'space-between',
                fontSize: '0.73rem',
                color: 'var(--oc-hero-muted)',
              }}
            >
              <span>Offline allowance remaining</span>
              <span className="oc-num" style={{ fontWeight: 600, color: 'var(--oc-hero-text)' }}>
                {allowanceRemainingPct}%
              </span>
            </div>
            <div
              style={{
                width: '100%',
                height: 6,
                borderRadius: 999,
                background: 'rgba(241, 242, 238, 0.14)',
                overflow: 'hidden',
              }}
            >
              <div
                style={{
                  width: `${allowanceRemainingPct}%`,
                  height: '100%',
                  borderRadius: 999,
                  background: '#B8C9B5',
                  transition: 'width 0.45s cubic-bezier(0.22, 1, 0.36, 1)',
                }}
              />
            </div>
          </div>
        )}

        <div className="oc-hero-submetrics">
          <div className="oc-hero-submetric">
            <div className="oc-hero-submetric-label">Authorised Allowance</div>
            <div className="oc-hero-submetric-val">
              {mask(formatCurrency(wallet.authorised_offline_allowance, wallet.currency))}
            </div>
          </div>
          <div className="oc-hero-submetric">
            <div className="oc-hero-submetric-label">Pending Outgoing</div>
            <div className="oc-hero-submetric-val">
              {mask(formatCurrency(wallet.total_outgoing_pending, wallet.currency))}
            </div>
          </div>
          <div className="oc-hero-submetric">
            <div className="oc-hero-submetric-label">Provisional Incoming</div>
            <div className="oc-hero-submetric-val">
              {mask(formatCurrency(wallet.total_incoming_provisional, wallet.currency))}
            </div>
          </div>
        </div>
      </section>

      {/* Quick Actions */}
      <section aria-label="Quick payment actions">
        <div className="oc-section-label">Quick Actions</div>
        <div className="oc-quick-grid">
          <button type="button" className="oc-quick-btn" onClick={() => navigate('send')}>
            <span className="oc-quick-icon dark">
              <ArrowUpRight size={20} />
            </span>
            <span>Send Money</span>
          </button>

          <button type="button" className="oc-quick-btn" onClick={() => navigate('receive')}>
            <span className="oc-quick-icon sage">
              <ArrowDownLeft size={20} />
            </span>
            <span>Receive</span>
          </button>

          <button type="button" className="oc-quick-btn" onClick={() => navigate('scan')}>
            <span className="oc-quick-icon sand">
              <QrCode size={20} />
            </span>
            <span>Scan QR / SMS</span>
          </button>

          <button type="button" className="oc-quick-btn" onClick={() => navigate('wallet')}>
            <span className="oc-quick-icon sage">
              <Plus size={20} />
            </span>
            <span>Offline Wallet</span>
          </button>
        </div>
      </section>

      {/* Authoritative Backend Ledger Summary (HTTP Mode) */}
      {isHttpMode && (
        <section className="oc-card" aria-label="Authoritative backend balance">
          <div className="oc-card-header">
            <h2 className="oc-card-title">
              <span className="oc-card-icon-chip mint">
                <Landmark size={15} />
              </span>
              Authoritative Backend Ledger
            </h2>
            <span className="oc-badge oc-badge-success">Source of Truth</span>
          </div>
          <div className="oc-stat-grid">
            <div className="oc-stat-tile">
              <div className="oc-stat-label">Backend Available</div>
              <div className="oc-stat-value">
                {backendBalance
                  ? mask(
                      formatCurrency(
                        fromMinorUnits(backendBalance.available_minor),
                        backendBalance.currency
                      )
                    )
                  : 'Unavailable'}
              </div>
            </div>
            <div className="oc-stat-tile">
              <div className="oc-stat-label">Backend Reserved (Offline)</div>
              <div className="oc-stat-value">
                {backendBalance
                  ? mask(
                      formatCurrency(
                        fromMinorUnits(backendBalance.reserved_minor),
                        backendBalance.currency
                      )
                    )
                  : 'Unavailable'}
              </div>
            </div>
            <div className="oc-stat-tile">
              <div className="oc-stat-label">Main Wallet Balance</div>
              <div className="oc-stat-value">
                {backendBalance
                  ? mask(
                      formatCurrency(
                        fromMinorUnits(backendBalance.ledger_balance_minor),
                        backendBalance.currency
                      )
                    )
                  : 'Unavailable'}
              </div>
              <div className="oc-stat-label" style={{ marginTop: 4, marginBottom: 0 }}>
                {backendBalance
                  ? 'Authoritative funds, including offline reserves'
                  : 'Unable to retrieve authoritative backend balance'}
              </div>
            </div>
          </div>
        </section>
      )}

      {/* Main Split Grid */}
      <div className="oc-dashboard-grid">
        {/* Recent Transactions */}
        <section className="oc-card" aria-label="Recent transactions">
          <div className="oc-card-header">
            <h2 className="oc-card-title">
              <span className="oc-card-icon-chip">
                <Clock size={15} />
              </span>
              Recent Transactions
            </h2>
            <button
              type="button"
              className="oc-btn oc-btn-outline oc-btn-sm"
              onClick={() => navigate('history')}
            >
              <span>View All</span>
              <ChevronRight size={14} />
            </button>
          </div>

          {recentActivities.length === 0 ? (
            <EmptyState
              icon={<Clock size={20} />}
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

        {/* Right Column: Sync + Financial Overview */}
        <div className="oc-stack">
          <section className="oc-card" aria-label="Synchronization status">
            <div className="oc-card-header">
              <h2 className="oc-card-title">
                <span className="oc-card-icon-chip mint">
                  <RefreshCw size={15} />
                </span>
                Synchronization Status
              </h2>
              <StatusBadge status={syncBadgeStatus ?? 'Not synced yet'} />
            </div>

            <div className="oc-stat-grid" style={{ marginBottom: 14 }}>
              <div className="oc-stat-tile">
                <div className="oc-stat-label">Last Sync</div>
                <div style={{ fontWeight: 600, fontSize: '0.88rem', color: 'var(--oc-text)' }}>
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
              style={{ marginBottom: 14, gap: 6 }}
              aria-label="Service availability summary"
            >
              <span
                className={`oc-pill ${internetOnline && isEffectivelyOnline ? 'oc-pill-online' : 'oc-pill-offline'}`}
              >
                <span className="oc-dot" aria-hidden="true" />
                Internet: {isEffectivelyOnline ? 'Connected' : 'Offline'}
              </span>
              <span
                className={`oc-pill ${walletAgentAvailable ? 'oc-pill-online' : 'oc-pill-offline'}`}
              >
                <span className="oc-dot" aria-hidden="true" />
                Wallet Agent: {walletAgentAvailable ? 'Ready' : 'Unavailable'}
              </span>
              <span
                className={`oc-pill ${backendAvailable ? 'oc-pill-online' : 'oc-pill-offline'}`}
              >
                <span className="oc-dot" aria-hidden="true" />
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
                <RefreshCw size={15} />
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
                className="oc-btn oc-btn-outline"
                onClick={() => navigate('sync')}
              >
                Sync Centre
              </button>
            </div>
          </section>

          {/* Financial Overview Mini-Summary */}
          <section className="oc-card" aria-label="Financial overview">
            <div className="oc-card-header">
              <h2 className="oc-card-title">
                <span className="oc-card-icon-chip amber">
                  <BarChart3 size={15} />
                </span>
                Financial Overview
              </h2>
              <button
                type="button"
                className="oc-btn oc-btn-ghost oc-btn-sm"
                onClick={() => navigate('analytics')}
              >
                Details
                <ChevronRight size={14} />
              </button>
            </div>

            <div className="oc-stack" style={{ gap: 12 }}>
              <div>
                <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: '0.8rem', marginBottom: 5 }}>
                  <span className="oc-muted">Incoming (incl. provisional)</span>
                  <strong className="oc-num" style={{ color: 'var(--oc-success)' }}>
                    {mask(formatCurrency(fromMinorUnits(totalInMinor), wallet.currency))}
                  </strong>
                </div>
                <div className="oc-meter">
                  <div
                    className="oc-meter-fill"
                    style={{ width: `${Math.round((totalInMinor / flowBase) * 100)}%` }}
                  />
                </div>
              </div>

              <div>
                <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: '0.8rem', marginBottom: 5 }}>
                  <span className="oc-muted">Outgoing (incl. pending)</span>
                  <strong className="oc-num">
                    {mask(formatCurrency(fromMinorUnits(totalOutMinor), wallet.currency))}
                  </strong>
                </div>
                <div className="oc-meter">
                  <div
                    className="oc-meter-fill sand"
                    style={{ width: `${Math.round((totalOutMinor / flowBase) * 100)}%` }}
                  />
                </div>
              </div>
            </div>
          </section>
        </div>
      </div>
    </div>
  );
}
