import { ArrowDownLeft, ArrowLeftRight, ArrowUpRight } from 'lucide-react';
import type { BackendWalletHistoryItem } from '../../types';
import { formatDateTime } from '../../utils/format';
import { formatCurrency, fromMinorUnits } from '../../utils/money';
import { StatusBadge } from '../common/StatusBadge';

export function BackendHistoryListItem({ item }: { item: BackendWalletHistoryItem }) {
  const isCredit = item.direction === 'CREDIT';
  const isDebit = item.direction === 'DEBIT';
  const Icon = isCredit ? ArrowDownLeft : isDebit ? ArrowUpRight : ArrowLeftRight;
  const directionLabel = isCredit ? 'Credit' : isDebit ? 'Debit' : 'Internal';
  const sign = isCredit ? '+' : isDebit ? '-' : '';

  return (
    <div className="oc-tx-row">
      <div className="oc-tx-left">
        <div className={`oc-tx-icon ${isCredit ? 'in' : isDebit ? 'out' : 'internal'}`}>
          <Icon size={18} />
        </div>
        <div className="oc-tx-main">
          <div className="oc-tx-peer">{item.tx_id}</div>
          <div className="oc-tx-meta">
            {directionLabel} · {item.tx_type} · {formatDateTime(item.created_at)}
            {item.counterparty_wallet_id ? ` · ${item.counterparty_wallet_id}` : ''}
          </div>
        </div>
      </div>

      <div className="oc-tx-right">
        <span className={`oc-tx-amt ${isCredit ? 'in' : ''}`}>
          {sign}
          {formatCurrency(fromMinorUnits(item.amount_minor), item.currency)}
        </span>
        <StatusBadge status={item.status} />
      </div>
    </div>
  );
}
