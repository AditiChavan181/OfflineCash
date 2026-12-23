import { useMemo, useState } from 'react';
import { Clock, Search, X } from 'lucide-react';
import { EmptyState } from '../components/common/EmptyState';
import { BackendHistoryListItem } from '../components/transactions/BackendHistoryListItem';
import { TransactionListItem } from '../components/transactions/TransactionListItem';
import { TransactionTable } from '../components/transactions/TransactionTable';
import { useWallet } from '../state/WalletContext';
import { TransactionDirection, TransactionStatus } from '../types';
import { formatStatusLabel } from '../utils/format';

const ALL_STATUSES = Object.values(TransactionStatus);

export function TransactionHistoryPage() {
  const { transactions, backendHistory, openTransactionDetail } = useWallet();
  const [search, setSearch] = useState('');
  const [directionFilter, setDirectionFilter] = useState<'ALL' | TransactionDirection>('ALL');
  const [statusFilter, setStatusFilter] = useState<'ALL' | TransactionStatus>('ALL');

  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase();
    return transactions.filter((tx) => {
      if (directionFilter !== 'ALL' && tx.direction !== directionFilter) return false;
      if (statusFilter !== 'ALL' && tx.status !== statusFilter) return false;
      if (!q) return true;
      return (
        tx.transaction_id.toLowerCase().includes(q) ||
        tx.sender_wallet_id.toLowerCase().includes(q) ||
        tx.receiver_wallet_id.toLowerCase().includes(q) ||
        (tx.description ?? '').toLowerCase().includes(q)
      );
    });
  }, [transactions, search, directionFilter, statusFilter]);

  const localTransactionIds = useMemo(
    () => new Set(transactions.map((tx) => tx.transaction_id)),
    [transactions]
  );

  const filteredBackendHistory = useMemo(() => {
    const q = search.trim().toLowerCase();
    return backendHistory.filter((tx) => {
      if (localTransactionIds.has(tx.tx_id)) return false;
      const direction =
        tx.direction === 'DEBIT'
          ? TransactionDirection.OUTGOING
          : tx.direction === 'CREDIT'
            ? TransactionDirection.INCOMING
            : null;
      if (directionFilter !== 'ALL' && direction !== directionFilter) return false;
      if (statusFilter !== 'ALL' && tx.status !== statusFilter) return false;
      if (!q) return true;
      return (
        tx.tx_id.toLowerCase().includes(q) ||
        tx.tx_type.toLowerCase().includes(q) ||
        (tx.counterparty_wallet_id ?? '').toLowerCase().includes(q) ||
        (tx.failure_reason ?? '').toLowerCase().includes(q)
      );
    });
  }, [backendHistory, directionFilter, localTransactionIds, search, statusFilter]);

  const totalFiltered = filtered.length + filteredBackendHistory.length;
  const hasActiveFilters = search.trim() !== '' || directionFilter !== 'ALL' || statusFilter !== 'ALL';

  const clearFilters = () => {
    setSearch('');
    setDirectionFilter('ALL');
    setStatusFilter('ALL');
  };

  return (
    <div className="oc-stack">
      <section className="oc-card">
        <div className="oc-card-header">
          <div>
            <h2 className="oc-card-title">
              <span className="oc-card-icon-chip">
                <Clock size={15} />
              </span>
              Transaction Ledger ({totalFiltered})
            </h2>
            <p className="oc-card-subtitle">Search local offline vouchers and settled backend history</p>
          </div>
          {hasActiveFilters && (
            <button type="button" className="oc-btn oc-btn-ghost oc-btn-sm" onClick={clearFilters}>
              <X size={14} />
              <span>Clear filters</span>
            </button>
          )}
        </div>

        <div className="oc-chip-row" style={{ marginBottom: 14 }}>
          <button
            type="button"
            className={`oc-filter-chip ${directionFilter === 'ALL' ? 'active' : ''}`}
            onClick={() => setDirectionFilter('ALL')}
          >
            All
          </button>
          <button
            type="button"
            className={`oc-filter-chip ${directionFilter === TransactionDirection.INCOMING ? 'active' : ''}`}
            onClick={() => setDirectionFilter(TransactionDirection.INCOMING)}
          >
            Incoming
          </button>
          <button
            type="button"
            className={`oc-filter-chip ${directionFilter === TransactionDirection.OUTGOING ? 'active' : ''}`}
            onClick={() => setDirectionFilter(TransactionDirection.OUTGOING)}
          >
            Outgoing
          </button>
          <button
            type="button"
            className={`oc-filter-chip ${statusFilter === TransactionStatus.SETTLED ? 'active' : ''}`}
            onClick={() =>
              setStatusFilter(
                statusFilter === TransactionStatus.SETTLED ? 'ALL' : TransactionStatus.SETTLED
              )
            }
          >
            Settled
          </button>
          <button
            type="button"
            className={`oc-filter-chip ${statusFilter === TransactionStatus.PROVISIONAL ? 'active' : ''}`}
            onClick={() =>
              setStatusFilter(
                statusFilter === TransactionStatus.PROVISIONAL
                  ? 'ALL'
                  : TransactionStatus.PROVISIONAL
              )
            }
          >
            Provisional
          </button>
        </div>

        <div
          style={{
            display: 'grid',
            gridTemplateColumns: 'repeat(auto-fit, minmax(180px, 1fr))',
            gap: 12,
          }}
        >
          <div className="oc-field">
            <label className="oc-label" htmlFor="tx-search">
              Search
            </label>
            <div style={{ position: 'relative' }}>
              <Search
                size={15}
                color="var(--oc-text-muted)"
                style={{ position: 'absolute', left: 13, top: 14, pointerEvents: 'none' }}
              />
              <input
                id="tx-search"
                className="oc-input"
                style={{ paddingLeft: 38 }}
                type="search"
                placeholder="Wallet ID, Tx ID, note..."
                value={search}
                onChange={(e) => setSearch(e.target.value)}
              />
            </div>
          </div>

          <div className="oc-field">
            <label className="oc-label" htmlFor="tx-direction">
              Direction
            </label>
            <select
              id="tx-direction"
              className="oc-select"
              value={directionFilter}
              onChange={(e) =>
                setDirectionFilter(e.target.value as 'ALL' | TransactionDirection)
              }
            >
              <option value="ALL">All Directions</option>
              <option value={TransactionDirection.OUTGOING}>Outgoing</option>
              <option value={TransactionDirection.INCOMING}>Incoming</option>
            </select>
          </div>

          <div className="oc-field">
            <label className="oc-label" htmlFor="tx-status">
              Status
            </label>
            <select
              id="tx-status"
              className="oc-select"
              value={statusFilter}
              onChange={(e) => setStatusFilter(e.target.value as 'ALL' | TransactionStatus)}
            >
              <option value="ALL">All Statuses</option>
              {ALL_STATUSES.map((status) => (
                <option key={status} value={status}>
                  {formatStatusLabel(status)}
                </option>
              ))}
            </select>
          </div>
        </div>
      </section>

      {totalFiltered === 0 ? (
        <EmptyState
          icon={<Search size={20} />}
          title="No matching transactions"
          description="Try clearing your search or status filter."
          action={
            hasActiveFilters ? (
              <button type="button" className="oc-btn oc-btn-outline oc-btn-sm" onClick={clearFilters}>
                Reset Filters
              </button>
            ) : undefined
          }
        />
      ) : (
        <>
          {filtered.length > 0 && (
            <>
              <div className="oc-mobile-only">
                <div className="oc-tx-list">
                  {filtered.map((tx) => (
                    <TransactionListItem
                      key={tx.transaction_id}
                      tx={tx}
                      onSelect={openTransactionDetail}
                    />
                  ))}
                </div>
              </div>

              <section className="oc-card oc-desktop-only">
                <TransactionTable transactions={filtered} onSelect={openTransactionDetail} />
              </section>
            </>
          )}

          {filteredBackendHistory.length > 0 && (
            <section className="oc-card" aria-label="Authoritative backend history">
              <div className="oc-card-header">
                <h2 className="oc-card-title">
                  Authoritative Backend History ({filteredBackendHistory.length})
                </h2>
              </div>
              <div className="oc-tx-list">
                {filteredBackendHistory.map((item) => (
                  <BackendHistoryListItem key={item.tx_id} item={item} />
                ))}
              </div>
            </section>
          )}
        </>
      )}
    </div>
  );
}
