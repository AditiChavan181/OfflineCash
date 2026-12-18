import { useEffect, useState } from 'react';
import { X } from 'lucide-react';
import { useWallet } from '../../state/WalletContext';
import { TransactionDirection, TransactionStatus, type TransactionDetail } from '../../types';
import { formatDateTime, formatTransportLabel } from '../../utils/format';
import { formatCurrency } from '../../utils/money';
import { StatusBadge } from '../common/StatusBadge';

export function TransactionDetailModal() {
  const {
    selectedTxId,
    closeTransactionDetail,
    loadTransactionDetail,
    confirmIncoming,
    rejectIncoming,
    busyAction,
  } = useWallet();

  const [detail, setDetail] = useState<TransactionDetail | null>(null);
  const [loading, setLoading] = useState(false);
  const [loadError, setLoadError] = useState<string | null>(null);

  useEffect(() => {
    if (!selectedTxId) {
      setDetail(null);
      return;
    }
    let active = true;
    setLoading(true);
    setLoadError(null);
    loadTransactionDetail(selectedTxId)
      .then((res) => {
        if (active) setDetail(res);
      })
      .catch((err) => {
        if (active) setLoadError(err instanceof Error ? err.message : 'Unable to load details.');
      })
      .finally(() => {
        if (active) setLoading(false);
      });

    return () => {
      active = false;
    };
  }, [selectedTxId, loadTransactionDetail]);

  if (!selectedTxId) return null;

  const tx = detail?.transaction;
  const canActOnProvisional =
    tx?.direction === TransactionDirection.INCOMING &&
    tx.status === TransactionStatus.PROVISIONAL;

  return (
    <div
      className="oc-modal-backdrop"
      role="dialog"
      aria-modal="true"
      aria-label="Transaction Details"
      onClick={(e) => {
        if (e.target === e.currentTarget) closeTransactionDetail();
      }}
    >
      <div className="oc-modal">
        <div className="oc-card-header" style={{ marginBottom: 0 }}>
          <h2 className="oc-card-title">Transaction Details</h2>
          <button
            type="button"
            className="oc-btn oc-btn-outline oc-btn-sm"
            onClick={closeTransactionDetail}
            aria-label="Close transaction details"
          >
            <X size={16} />
          </button>
        </div>

        {loading && <div style={{ color: 'var(--oc-text-muted)' }}>Loading audit trail...</div>}
        {loadError && <div className="oc-banner oc-banner-danger">{loadError}</div>}

        {tx && detail && (
          <>
            <div
              style={{
                background: 'var(--oc-purple-50)',
                border: '1px solid var(--oc-border)',
                borderRadius: 14,
                padding: 16,
                display: 'flex',
                justifyContent: 'space-between',
                alignItems: 'center',
                gap: 12,
                flexWrap: 'wrap',
              }}
            >
              <div>
                <div style={{ fontSize: '0.78rem', color: 'var(--oc-text-muted)' }}>
                  {tx.direction === TransactionDirection.INCOMING ? 'Incoming from' : 'Outgoing to'}
                </div>
                <div style={{ fontWeight: 700, fontSize: '1rem' }}>
                  {tx.direction === TransactionDirection.INCOMING
                    ? tx.sender_wallet_id
                    : tx.receiver_wallet_id}
                </div>
                <div style={{ fontSize: '1.35rem', fontWeight: 800, color: 'var(--oc-purple-900)', marginTop: 4 }}>
                  {formatCurrency(tx.amount, tx.currency)}
                </div>
              </div>
              <StatusBadge status={tx.status} />
            </div>

            {tx.direction === TransactionDirection.INCOMING &&
              (tx.status === TransactionStatus.PROVISIONAL ||
                tx.status === TransactionStatus.OFFLINE_ACCEPTED) && (
                <div className="oc-banner oc-banner-warning">
                  Provisional incoming funds are held separately and are{' '}
                  <strong>not spendable offline</strong> until verified and settled during online
                  synchronization.
                </div>
              )}

            <div className="oc-stat-grid">
              <div className="oc-stat-tile">
                <div className="oc-stat-label">Transaction ID</div>
                <div className="oc-mono">{tx.transaction_id}</div>
              </div>
              <div className="oc-stat-tile">
                <div className="oc-stat-label">Transport Channel</div>
                <div style={{ fontWeight: 600, fontSize: '0.88rem' }}>
                  {formatTransportLabel(tx.transport_channel)}
                </div>
              </div>
              <div className="oc-stat-tile">
                <div className="oc-stat-label">Created At</div>
                <div style={{ fontWeight: 600, fontSize: '0.82rem' }}>
                  {formatDateTime(tx.created_at)}
                </div>
              </div>
              <div className="oc-stat-tile">
                <div className="oc-stat-label">Expires At</div>
                <div style={{ fontWeight: 600, fontSize: '0.82rem' }}>
                  {tx.expires_at ? formatDateTime(tx.expires_at) : 'No expiry'}
                </div>
              </div>
            </div>

            {tx.description && (
              <div style={{ fontSize: '0.88rem' }}>
                <strong>Note:</strong> {tx.description}
              </div>
            )}

            {tx.payload_hash && (
              <div>
                <div style={{ fontSize: '0.76rem', color: 'var(--oc-text-muted)', marginBottom: 4 }}>
                  Canonical Payload Hash (SHA-256)
                </div>
                <div className="oc-mono" style={{ background: 'var(--oc-bg)', padding: 10, borderRadius: 10 }}>
                  {tx.payload_hash}
                </div>
              </div>
            )}

            {canActOnProvisional && (
              <div className="oc-row-wrap">
                <button
                  type="button"
                  className="oc-btn oc-btn-primary"
                  disabled={busyAction !== null}
                  onClick={async () => {
                    await confirmIncoming(tx.transaction_id);
                    const updated = await loadTransactionDetail(tx.transaction_id);
                    setDetail(updated);
                  }}
                >
                  Confirm Locally (Offline Accepted)
                </button>
                <button
                  type="button"
                  className="oc-btn oc-btn-danger"
                  disabled={busyAction !== null}
                  onClick={async () => {
                    await rejectIncoming(tx.transaction_id, 'Rejected by receiver');
                    const updated = await loadTransactionDetail(tx.transaction_id);
                    setDetail(updated);
                  }}
                >
                  Reject
                </button>
              </div>
            )}

            <div>
              <h3 style={{ fontSize: '0.9rem', margin: '0 0 10px' }}>
                Status Audit History ({detail.status_history.length})
              </h3>
              <div className="oc-timeline">
                {detail.status_history.map((entry, idx) => (
                  <div key={entry.history_id ?? idx} className="oc-timeline-item">
                    <div className="oc-row-wrap" style={{ gap: 6 }}>
                      <StatusBadge status={entry.to_status} />
                      <span style={{ fontSize: '0.75rem', color: 'var(--oc-text-muted)' }}>
                        {formatDateTime(entry.created_at)}
                      </span>
                    </div>
                    {entry.reason && (
                      <div style={{ fontSize: '0.82rem', marginTop: 3 }}>{entry.reason}</div>
                    )}
                  </div>
                ))}
              </div>
            </div>
          </>
        )}
      </div>
    </div>
  );
}
