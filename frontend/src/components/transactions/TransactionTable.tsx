import { ArrowDownLeft, ArrowUpRight } from 'lucide-react';
import { TransactionDirection, type TransactionRecord } from '../../types';
import { formatDateTime, formatTransportLabel } from '../../utils/format';
import { formatCurrency } from '../../utils/money';
import { StatusBadge } from '../common/StatusBadge';

export function TransactionTable({
  transactions,
  onSelect,
}: {
  transactions: TransactionRecord[];
  onSelect: (txId: string) => void;
}) {
  return (
    <div className="oc-table-wrap">
      <table className="oc-table">
        <thead>
          <tr>
            <th>Counterparty</th>
            <th>Direction</th>
            <th>Channel</th>
            <th>Date</th>
            <th>Amount</th>
            <th>Status</th>
          </tr>
        </thead>
        <tbody>
          {transactions.map((tx) => {
            const isIncoming = tx.direction === TransactionDirection.INCOMING;
            const peer = isIncoming ? tx.sender_wallet_id : tx.receiver_wallet_id;

            return (
              <tr
                key={tx.transaction_id}
                onClick={() => onSelect(tx.transaction_id)}
                tabIndex={0}
                onKeyDown={(e) => {
                  if (e.key === 'Enter' || e.key === ' ') {
                    e.preventDefault();
                    onSelect(tx.transaction_id);
                  }
                }}
              >
                <td>
                  <div style={{ fontWeight: 600 }}>{peer}</div>
                  <div style={{ fontSize: '0.74rem', color: 'var(--oc-text-muted)' }}>
                    {tx.description ?? tx.transaction_id}
                  </div>
                </td>
                <td>
                  <span style={{ display: 'inline-flex', alignItems: 'center', gap: 5 }}>
                    {isIncoming ? (
                      <ArrowDownLeft size={15} color="var(--oc-success)" />
                    ) : (
                      <ArrowUpRight size={15} color="var(--oc-purple-700)" />
                    )}
                    {isIncoming ? 'Incoming' : 'Outgoing'}
                  </span>
                </td>
                <td>{formatTransportLabel(tx.transport_channel)}</td>
                <td style={{ whiteSpace: 'nowrap', color: 'var(--oc-text-muted)' }}>
                  {formatDateTime(tx.created_at)}
                </td>
                <td
                  style={{
                    fontWeight: 700,
                    color: isIncoming ? 'var(--oc-success)' : 'var(--oc-text)',
                    whiteSpace: 'nowrap',
                  }}
                >
                  {isIncoming ? '+' : '-'}
                  {formatCurrency(tx.amount, tx.currency)}
                </td>
                <td>
                  <StatusBadge status={tx.status} />
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
