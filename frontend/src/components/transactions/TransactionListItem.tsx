import { ArrowDownLeft, ArrowUpRight } from 'lucide-react';
import { TransactionDirection, type TransactionRecord } from '../../types';
import { formatDateTime, formatTransportLabel } from '../../utils/format';
import { formatCurrency } from '../../utils/money';
import { StatusBadge } from '../common/StatusBadge';

export function TransactionListItem({
  tx,
  onSelect,
}: {
  tx: TransactionRecord;
  onSelect: (txId: string) => void;
}) {
  const isIncoming = tx.direction === TransactionDirection.INCOMING;
  const peer = isIncoming ? tx.sender_wallet_id : tx.receiver_wallet_id;

  return (
    <button type="button" className="oc-tx-row" onClick={() => onSelect(tx.transaction_id)}>
      <div className="oc-tx-left">
        <div className={`oc-tx-icon ${isIncoming ? 'in' : 'out'}`}>
          {isIncoming ? <ArrowDownLeft size={18} /> : <ArrowUpRight size={18} />}
        </div>
        <div className="oc-tx-main">
          <div className="oc-tx-peer">
            {isIncoming ? `From ${peer}` : `To ${peer}`}
          </div>
          <div className="oc-tx-meta">
            {formatDateTime(tx.created_at)} · {formatTransportLabel(tx.transport_channel)}
          </div>
        </div>
      </div>

      <div className="oc-tx-right">
        <span className={`oc-tx-amt ${isIncoming ? 'in' : ''}`}>
          {isIncoming ? '+' : '-'}
          {formatCurrency(tx.amount, tx.currency)}
        </span>
        <StatusBadge status={tx.status} />
      </div>
    </button>
  );
}
