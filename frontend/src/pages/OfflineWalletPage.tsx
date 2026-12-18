import { useState } from 'react';
import { Clock, PlusCircle, ShieldCheck, Wallet } from 'lucide-react';
import { EmptyState } from '../components/common/EmptyState';
import { StatusBadge } from '../components/common/StatusBadge';
import { TransactionListItem } from '../components/transactions/TransactionListItem';
import { useWallet } from '../state/WalletContext';
import { AllowanceStatus, TransactionDirection } from '../types';
import { formatDateTime } from '../utils/format';
import { addDecimals, formatCurrency } from '../utils/money';

export function OfflineWalletPage() {
  const {
    wallet,
    allowances,
    pendingTransactions,
    isEffectivelyOnline,
    service,
    addSimulatedAllowance,
    openTransactionDetail,
    busyAction,
  } = useWallet();

  const [allowanceFeedback, setAllowanceFeedback] = useState<string | null>(null);

  if (!wallet) return null;

  const activeAllowances = allowances.filter((a) => a.status === AllowanceStatus.ACTIVE);
  let remainingAllowanceTotal = '0.00';
  for (const allowance of activeAllowances) {
    remainingAllowanceTotal = addDecimals(remainingAllowanceTotal, allowance.remaining_amount);
  }

  const provisionalIncoming = pendingTransactions.filter(
    (tx) => tx.direction === TransactionDirection.INCOMING
  );
  const pendingOutgoing = pendingTransactions.filter(
    (tx) => tx.direction === TransactionDirection.OUTGOING
  );

  const handleGrantSimulated = async () => {
    setAllowanceFeedback(null);
    const created = await addSimulatedAllowance('500.00');
    setAllowanceFeedback(
      `Added simulated allowance ${created.allowance_id} (${formatCurrency(created.authorised_amount, created.currency)}).`
    );
  };

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
      {/* Offline Status & Separated Balances */}
      <section className="oc-card">
        <div className="oc-card-header">
          <h2 className="oc-card-title">
            <Wallet size={18} color="var(--oc-purple-700)" />
            Offline Balance &amp; Allowance Breakdown
          </h2>
          <span
            className={`oc-pill ${isEffectivelyOnline ? 'oc-pill-online' : 'oc-pill-offline'}`}
          >
            {isEffectivelyOnline ? 'Online Ready' : 'Operating Offline'}
          </span>
        </div>

        <div className="oc-stat-grid">
          <div className="oc-stat-tile">
            <div className="oc-stat-label">Available Offline Balance</div>
            <div className="oc-stat-value">
              {formatCurrency(wallet.available_offline_balance, wallet.currency)}
            </div>
          </div>
          <div className="oc-stat-tile">
            <div className="oc-stat-label">Authorised Allowance (Total)</div>
            <div className="oc-stat-value">
              {formatCurrency(wallet.authorised_offline_allowance, wallet.currency)}
            </div>
          </div>
          <div className="oc-stat-tile">
            <div className="oc-stat-label">Remaining Active Allowance</div>
            <div className="oc-stat-value">
              {formatCurrency(remainingAllowanceTotal, wallet.currency)}
            </div>
          </div>
          <div className="oc-stat-tile">
            <div className="oc-stat-label">Pending Outgoing</div>
            <div className="oc-stat-value">
              {formatCurrency(wallet.total_outgoing_pending, wallet.currency)}
            </div>
          </div>
          <div className="oc-stat-tile">
            <div className="oc-stat-label">Provisional Incoming (Unspendable)</div>
            <div className="oc-stat-value">
              {formatCurrency(wallet.total_incoming_provisional, wallet.currency)}
            </div>
          </div>
          <div className="oc-stat-tile">
            <div className="oc-stat-label">Settled Net (In / Out)</div>
            <div style={{ fontWeight: 700, fontSize: '0.9rem' }}>
              +{formatCurrency(wallet.settled_incoming_total, wallet.currency)} / -
              {formatCurrency(wallet.settled_outgoing_total, wallet.currency)}
            </div>
          </div>
        </div>
      </section>

      {/* Authorised Allowances */}
      <section className="oc-card">
        <div className="oc-card-header">
          <h2 className="oc-card-title">
            <ShieldCheck size={18} color="var(--oc-purple-700)" />
            Offline Allowances ({allowances.length})
          </h2>
          {service.mode === 'mock' && (
            <button
              type="button"
              className="oc-btn oc-btn-secondary oc-btn-sm"
              disabled={busyAction !== null}
              onClick={() => void handleGrantSimulated()}
            >
              <PlusCircle size={15} />
              <span>+₹500 Simulated Allowance</span>
            </button>
          )}
        </div>

        {allowanceFeedback && (
          <div className="oc-banner oc-banner-success" style={{ marginBottom: 12 }}>
            {allowanceFeedback}
          </div>
        )}

        {allowances.length === 0 ? (
          <EmptyState
            icon={<ShieldCheck size={22} />}
            title="No offline allowances"
            description="Request an authorised offline allowance when online before spending offline."
          />
        ) : (
          <div className="oc-tx-list">
            {allowances.map((a) => (
              <div
                key={a.allowance_id}
                style={{
                  border: '1px solid var(--oc-border)',
                  borderRadius: 14,
                  padding: 14,
                  display: 'flex',
                  justifyContent: 'space-between',
                  alignItems: 'center',
                  gap: 12,
                  flexWrap: 'wrap',
                }}
              >
                <div>
                  <div className="oc-row-wrap" style={{ gap: 8 }}>
                    <strong>{a.allowance_id}</strong>
                    <StatusBadge status={a.status} />
                    {a.is_simulated && <span className="oc-badge oc-badge-purple">Simulated</span>}
                  </div>
                  <div style={{ fontSize: '0.78rem', color: 'var(--oc-text-muted)', marginTop: 4 }}>
                    Issued: {formatDateTime(a.issued_at)} · Expires:{' '}
                    {a.expires_at ? formatDateTime(a.expires_at) : 'No expiry'}
                  </div>
                </div>

                <div style={{ textAlign: 'right' }}>
                  <div style={{ fontWeight: 800, color: 'var(--oc-purple-900)' }}>
                    {formatCurrency(a.remaining_amount, a.currency)} left
                  </div>
                  <div style={{ fontSize: '0.76rem', color: 'var(--oc-text-muted)' }}>
                    of {formatCurrency(a.authorised_amount, a.currency)}
                  </div>
                </div>
              </div>
            ))}
          </div>
        )}
      </section>

      {/* Pending Outgoing & Provisional Incoming */}
      <div className="oc-two-col">
        <section className="oc-card">
          <div className="oc-card-header">
            <h2 className="oc-card-title">
              <Clock size={18} color="var(--oc-purple-700)" />
              Pending Outgoing ({pendingOutgoing.length})
            </h2>
          </div>
          {pendingOutgoing.length === 0 ? (
            <div style={{ fontSize: '0.85rem', color: 'var(--oc-text-muted)' }}>
              No pending outgoing offline transactions.
            </div>
          ) : (
            <div className="oc-tx-list">
              {pendingOutgoing.map((tx) => (
                <TransactionListItem
                  key={tx.transaction_id}
                  tx={tx}
                  onSelect={openTransactionDetail}
                />
              ))}
            </div>
          )}
        </section>

        <section className="oc-card">
          <div className="oc-card-header">
            <h2 className="oc-card-title">
              <Clock size={18} color="var(--oc-warning)" />
              Provisional Incoming ({provisionalIncoming.length})
            </h2>
          </div>
          {provisionalIncoming.length === 0 ? (
            <div style={{ fontSize: '0.85rem', color: 'var(--oc-text-muted)' }}>
              No provisional incoming receipts awaiting settlement.
            </div>
          ) : (
            <div className="oc-tx-list">
              {provisionalIncoming.map((tx) => (
                <TransactionListItem
                  key={tx.transaction_id}
                  tx={tx}
                  onSelect={openTransactionDetail}
                />
              ))}
            </div>
          )}
        </section>
      </div>
    </div>
  );
}
