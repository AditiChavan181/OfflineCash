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
import { TransactionListItem } from '../components/transactions/TransactionListItem';
import { useWallet } from '../state/WalletContext';
import { formatRelativeTime, getGreeting } from '../utils/format';
import { formatCurrency, fromMinorUnits } from '../utils/money';

export function HomeDashboardPage() {
  const {
    wallet,
    isHttpMode,
    authUser,
    backendBalance,
    localDeviceBinding,
    transactions,
    syncStatus,
    loading,
    isEffectivelyOnline,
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

  const recentTransactions = transactions.slice(0, 5);
  const displayOwner = authUser?.full_name ?? wallet.owner_id ?? 'OfflineCash User';
  const displayDeviceId = localDeviceBinding?.device_id ?? wallet.device_id ?? 'Unbound';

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
      {isHttpMode && backendBalance && (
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
                {formatCurrency(
                  fromMinorUnits(backendBalance.available_minor),
                  backendBalance.currency
                )}
              </div>
            </div>
            <div className="oc-stat-tile">
              <div className="oc-stat-label">Backend Reserved (Offline)</div>
              <div className="oc-stat-value">
                {formatCurrency(
                  fromMinorUnits(backendBalance.reserved_minor),
                  backendBalance.currency
                )}
              </div>
            </div>
            <div className="oc-stat-tile">
              <div className="oc-stat-label">Total Ledger Balance</div>
              <div className="oc-stat-value">
                {formatCurrency(
                  fromMinorUnits(backendBalance.ledger_balance_minor),
                  backendBalance.currency
                )}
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

          {recentTransactions.length === 0 ? (
            <EmptyState
              icon={<Clock size={22} />}
              title="No transactions yet"
              description="Send an offline payment or scan an incoming voucher QR to see activity here."
            />
          ) : (
            <div className="oc-tx-list">
              {recentTransactions.map((tx) => (
                <TransactionListItem
                  key={tx.transaction_id}
                  tx={tx}
                  onSelect={openTransactionDetail}
                />
              ))}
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
            <StatusBadge
              status={
                (syncStatus?.failed_sync_count ?? 0) > 0 || (syncStatus?.disputed_count ?? 0) > 0
                  ? 'DISPUTED'
                  : (syncStatus?.pending_sync_count ?? 0) > 0
                    ? 'SYNC_PENDING'
                    : 'SETTLED'
              }
            />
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
              <div className="oc-stat-value">{syncStatus?.pending_sync_count ?? 0}</div>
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

          <div className="oc-row-wrap">
            <button
              type="button"
              className="oc-btn oc-btn-primary"
              style={{ flex: 1 }}
              disabled={!isEffectivelyOnline || busyAction !== null}
              onClick={() => void synchronizeNow().catch(() => {})}
            >
              <RefreshCw size={16} />
              <span>
                {busyAction === 'sync'
                  ? 'Syncing...'
                  : isEffectivelyOnline
                    ? 'Sync Now'
                    : 'Offline (Sync Paused)'}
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
