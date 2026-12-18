import { AllowanceStatus, DeviceStatus, QueueStatus, TransactionStatus } from '../../types';
import { formatStatusLabel } from '../../utils/format';

type Tone = 'success' | 'warning' | 'danger' | 'info' | 'purple';

function getTone(status: string): Tone {
  switch (status) {
    case TransactionStatus.SETTLED:
    case TransactionStatus.VALIDATED:
    case AllowanceStatus.ACTIVE:
    case DeviceStatus.ACTIVE:
    case QueueStatus.COMPLETED:
      return 'success';
    case TransactionStatus.PROVISIONAL:
    case TransactionStatus.OFFLINE_ACCEPTED:
    case TransactionStatus.SYNC_PENDING:
    case TransactionStatus.SETTLEMENT_PENDING:
    case QueueStatus.PENDING:
    case QueueStatus.IN_PROGRESS:
    case QueueStatus.SUBMITTED:
      return 'warning';
    case TransactionStatus.REJECTED:
    case TransactionStatus.EXPIRED:
    case TransactionStatus.DISPUTED:
    case AllowanceStatus.EXPIRED:
    case AllowanceStatus.REVOKED:
    case DeviceStatus.QUARANTINED:
    case DeviceStatus.REVOKED:
    case QueueStatus.FAILED:
    case QueueStatus.DEAD_LETTER:
      return 'danger';
    case TransactionStatus.DELIVERED:
    case TransactionStatus.SIGNED:
      return 'info';
    default:
      return 'purple';
  }
}

export function StatusBadge({ status }: { status: string }) {
  const tone = getTone(status);
  return <span className={`oc-badge oc-badge-${tone}`}>{formatStatusLabel(status)}</span>;
}
