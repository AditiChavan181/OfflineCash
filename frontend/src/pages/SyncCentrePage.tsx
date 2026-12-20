import { useState } from 'react';
import { CheckCircle2, RefreshCw, ShieldAlert, Wrench } from 'lucide-react';
import { EmptyState } from '../components/common/EmptyState';
import { StatusBadge } from '../components/common/StatusBadge';
import { useWallet } from '../state/WalletContext';
import { formatDateTime } from '../utils/format';

export function SyncCentrePage() {
  const {
    syncStatus,
    queueItems,
    transactions,
    lastSyncResponse,
    lastRecoveryReport,
    isEffectivelyOnline,
    internetOnline,
    walletAgentAvailable,
    backendAvailable,
    connectivityChecking,
    checkConnectivityNow,
    synchronizeNow,
    recoverNow,
    openTransactionDetail,
    busyAction,
  } = useWallet();

  const [syncMessage, setSyncMessage] = useState<string | null>(null);
  const flaggedTransactions = transactions.filter(
    (tx) => tx.status === 'REJECTED' || tx.status === 'DISPUTED'
  );
  const [syncError, setSyncError] = useState<string | null>(null);

  const handleSync = async () => {
    setSyncMessage(null);
    setSyncError(null);
    try {
      const response = await synchronizeNow();
      if (!response) {
        setSyncMessage('Nothing due for synchronization right now.');
      } else {
        setSyncMessage(
          `Batch ${response.batch_id} processed ${response.results.length} transaction(s).`
        );
      }
    } catch (err) {
      setSyncError(err instanceof Error ? err.message : 'Synchronization failed.');
    }
  };

  const handleRecover = async () => {
    setSyncMessage(null);
    setSyncError(null);
    try {
      const report = await recoverNow();
      setSyncMessage(
        report.consistency_ok
          ? 'Wallet consistency verified with zero discrepancies.'
          : `Recovery finished with ${report.consistency_warnings.length} warning(s).`
      );
    } catch (err) {
      setSyncError(err instanceof Error ? err.message : 'Wallet recovery failed.');
    }
  };

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
      <section className="oc-card">
        <div className="oc-card-header">
          <h2 className="oc-card-title">
            <RefreshCw size={18} color="var(--oc-purple-700)" />
            Synchronization Overview
          </h2>
          <span
            className={`oc-pill ${isEffectivelyOnline ? 'oc-pill-online' : 'oc-pill-offline'}`}
          >
            {isEffectivelyOnline ? 'Ready to Sync' : 'Offline — Queued Locally'}
          </span>
        </div>

        <div className="oc-stat-grid" style={{ marginBottom: 16 }}>
          <div className="oc-stat-tile">
            <div className="oc-stat-label">Last Sync Time</div>
            <div style={{ fontWeight: 700, fontSize: '0.88rem' }}>
              {syncStatus?.last_sync_at
                ? formatDateTime(syncStatus.last_sync_at)
                : 'Not synced yet'}
            </div>
          </div>
          <div className="oc-stat-tile">
            <div className="oc-stat-label">Pending Sync</div>
            <div className="oc-stat-value">
              {(syncStatus?.pending_sync_count ?? 0) + (syncStatus?.submitted_count ?? 0)}
            </div>
          </div>
          <div className="oc-stat-tile">
            <div className="oc-stat-label">Failed Sync</div>
            <div className="oc-stat-value">{syncStatus?.failed_sync_count ?? 0}</div>
          </div>
          <div className="oc-stat-tile">
            <div className="oc-stat-label">Disputed</div>
            <div className="oc-stat-value">{syncStatus?.disputed_count ?? 0}</div>
          </div>
          <div className="oc-stat-tile">
            <div className="oc-stat-label">Pending Delivery</div>
            <div className="oc-stat-value">{syncStatus?.pending_delivery_count ?? 0}</div>
          </div>
          <div className="oc-stat-tile">
            <div className="oc-stat-label">Provisional / Unsettled</div>
            <div className="oc-stat-value">{syncStatus?.incoming_provisional_count ?? 0}</div>
          </div>
          <div className="oc-stat-tile">
            <div className="oc-stat-label">Awaiting Settlement</div>
            <div className="oc-stat-value">{syncStatus?.awaiting_validation_count ?? 0}</div>
          </div>
        </div>

        <div
          className="oc-row-wrap"
          style={{ marginBottom: 14, gap: 8, fontSize: '0.78rem' }}
          aria-label="Connectivity diagnostics"
        >
          <span className={`oc-pill ${internetOnline && isEffectivelyOnline ? 'oc-pill-online' : 'oc-pill-offline'}`}>
            Internet: {isEffectivelyOnline ? 'Online' : 'Offline'}
          </span>
          <span className={`oc-pill ${walletAgentAvailable ? 'oc-pill-online' : 'oc-pill-offline'}`}>
            Local Wallet Agent: {walletAgentAvailable ? 'Available' : 'Unavailable'}
          </span>
          <span className={`oc-pill ${backendAvailable ? 'oc-pill-online' : 'oc-pill-offline'}`}>
            Central Backend: {backendAvailable ? 'Reachable' : 'Unreachable'}
          </span>
          <button
            type="button"
            className="oc-btn oc-btn-outline oc-btn-sm"
            disabled={connectivityChecking}
            onClick={() => void checkConnectivityNow()}
          >
            {connectivityChecking ? 'Checking...' : 'Check Connectivity'}
          </button>
        </div>

        <div className="oc-row-wrap">
          <button
            type="button"
            className="oc-btn oc-btn-primary"
            disabled={
            !isEffectivelyOnline ||
            !backendAvailable ||
            !walletAgentAvailable ||
            busyAction !== null
          }
            onClick={() => void handleSync()}
          >
            <RefreshCw size={16} />
            <span>{busyAction === 'sync' ? 'Synchronizing...' : 'Manual Sync Now'}</span>
          </button>

          <button
            type="button"
            className="oc-btn oc-btn-secondary"
            disabled={busyAction !== null}
            onClick={() => void handleRecover()}
          >
            <Wrench size={16} />
            <span>{busyAction === 'recover' ? 'Checking...' : 'Run Recovery & Consistency'}</span>
          </button>
        </div>

        {syncMessage && (
          <div className="oc-banner oc-banner-success" style={{ marginTop: 14 }}>
            <CheckCircle2 size={17} style={{ flexShrink: 0, marginTop: 2 }} />
            <span>{syncMessage}</span>
          </div>
        )}

        {syncError && (
          <div className="oc-banner oc-banner-danger" role="alert" style={{ marginTop: 14 }}>
            {syncError}
          </div>
        )}
      </section>

      {/* Recovery & Last Sync Results */}
      {(lastRecoveryReport || lastSyncResponse) && (
        <div className="oc-two-col">
          {lastSyncResponse && (
            <section className="oc-card">
              <div className="oc-card-header">
                <h2 className="oc-card-title">Last Sync Batch</h2>
                <span className="oc-badge oc-badge-success">{lastSyncResponse.batch_id}</span>
              </div>
              <div style={{ fontSize: '0.84rem', color: 'var(--oc-text-muted)', marginBottom: 8 }}>
                Processed at: {formatDateTime(lastSyncResponse.processed_at)}
              </div>
              <ul style={{ margin: 0, paddingLeft: 18, fontSize: '0.85rem' }}>
                {lastSyncResponse.results.map((r) => (
                  <li key={r.transaction_id} style={{ marginBottom: 4 }}>
                    <strong>{r.transaction_id}</strong> → {r.status}
                    {r.backend_reference ? ` (${r.backend_reference})` : ''}
                  </li>
                ))}
              </ul>
            </section>
          )}

          {lastRecoveryReport && (
            <section className="oc-card">
              <div className="oc-card-header">
                <h2 className="oc-card-title">Recovery Report</h2>
                <span
                  className={`oc-badge ${lastRecoveryReport.consistency_ok ? 'oc-badge-success' : 'oc-badge-danger'}`}
                >
                  {lastRecoveryReport.consistency_ok ? 'Consistent' : 'Warnings'}
                </span>
              </div>
              <div style={{ fontSize: '0.84rem', display: 'flex', flexDirection: 'column', gap: 6 }}>
                <div>Checked at: {formatDateTime(lastRecoveryReport.recovered_at)}</div>
                <div>Expired allowances: {lastRecoveryReport.expired_allowances.length}</div>
                <div>Expired transactions: {lastRecoveryReport.expired_transactions.length}</div>
                <div>
                  Reset interrupted items: {lastRecoveryReport.reset_interrupted_sync_items.length}
                </div>
                {lastRecoveryReport.consistency_warnings.length > 0 && (
                  <div className="oc-banner oc-banner-warning">
                    <ShieldAlert size={16} />
                    <span>{lastRecoveryReport.consistency_warnings.join('; ')}</span>
                  </div>
                )}
              </div>
            </section>
          )}
        </div>
      )}

      {/* Persistent Retry Queue */}
      {flaggedTransactions.length > 0 && (
        <section className="oc-card">
          <div className="oc-card-header">
            <h2 className="oc-card-title">
              <ShieldAlert size={18} color="var(--oc-danger)" />
              Rejected &amp; Disputed Transactions ({flaggedTransactions.length})
            </h2>
          </div>
          <div className="oc-tx-list">
            {flaggedTransactions.map((tx) => (
              <div
                key={tx.transaction_id}
                style={{
                  border: '1px solid var(--oc-border)',
                  borderRadius: 14,
                  padding: 13,
                  display: 'flex',
                  justifyContent: 'space-between',
                  alignItems: 'center',
                  gap: 12,
                  flexWrap: 'wrap',
                }}
              >
                <div>
                  <div className="oc-row-wrap" style={{ gap: 8 }}>
                    <strong>{tx.transaction_id}</strong>
                    <StatusBadge status={tx.status} />
                  </div>
                  <div style={{ fontSize: '0.8rem', color: 'var(--oc-text-muted)', marginTop: 4 }}>
                    {tx.failure_reason ?? 'Flagged during backend verification'}
                  </div>
                </div>
                <button
                  type="button"
                  className="oc-btn oc-btn-outline oc-btn-sm"
                  onClick={() => openTransactionDetail(tx.transaction_id)}
                >
                  Inspect
                </button>
              </div>
            ))}
          </div>
        </section>
      )}

      {/* Persistent Retry Queue */}
      <section className="oc-card">
        <div className="oc-card-header">
          <h2 className="oc-card-title">Synchronization &amp; Retry Queue ({queueItems.length})</h2>
        </div>

        {queueItems.length === 0 ? (
          <EmptyState
            icon={<RefreshCw size={22} />}
            title="Queue is empty"
            description="No pending delivery, sync, or validation tasks."
          />
        ) : (
          <div className="oc-tx-list">
            {queueItems.map((item, idx) => (
              <div
                key={item.queue_id ?? `${item.transaction_id}-${idx}`}
                style={{
                  border: '1px solid var(--oc-border)',
                  borderRadius: 14,
                  padding: 13,
                  display: 'flex',
                  justifyContent: 'space-between',
                  alignItems: 'center',
                  gap: 12,
                  flexWrap: 'wrap',
                }}
              >
                <div>
                  <div className="oc-row-wrap" style={{ gap: 8 }}>
                    <strong>{item.transaction_id}</strong>
                    <span className="oc-badge oc-badge-purple">{item.queue_type}</span>
                    <StatusBadge status={item.queue_status} />
                  </div>
                  <div style={{ fontSize: '0.76rem', color: 'var(--oc-text-muted)', marginTop: 4 }}>
                    Retries: {item.retry_count} / {item.max_retries}
                    {item.next_retry_at ? ` · Next retry: ${formatDateTime(item.next_retry_at)}` : ''}
                    {item.submission_batch_id ? ` · Batch: ${item.submission_batch_id}` : ''}
                  </div>
                  {item.last_error && (
                    <div className="oc-field-error" style={{ marginTop: 4 }}>
                      Last error: {item.last_error}
                    </div>
                  )}
                </div>
              </div>
            ))}
          </div>
        )}
      </section>
    </div>
  );
}
