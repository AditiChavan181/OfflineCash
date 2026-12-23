import { useState } from 'react';
import {
  Bell,
  CheckCheck,
  RefreshCw,
  ShieldAlert,
  ShieldCheck,
  Wallet,
} from 'lucide-react';
import { EmptyState } from '../components/common/EmptyState';
import { useNotifications, type NotificationCategory } from '../state/NotificationContext';
import { useWallet } from '../state/WalletContext';
import { formatRelativeTime } from '../utils/format';

function getCategoryIcon(cat: NotificationCategory) {
  switch (cat) {
    case 'allowance':
      return Wallet;
    case 'sync':
      return RefreshCw;
    case 'security':
      return ShieldAlert;
    default:
      return ShieldCheck;
  }
}

export function NotificationsPage() {
  const { notifications, unreadCount, markAsRead, markAsUnread, markAllAsRead } = useNotifications();
  const { navigate, openTransactionDetail } = useWallet();
  const [filter, setFilter] = useState<'all' | 'unread'>('all');

  const visible =
    filter === 'unread' ? notifications.filter((n) => !n.read) : notifications;

  return (
    <div className="oc-stack" style={{ maxWidth: 820, width: '100%' }}>
      <section className="oc-card">
        <div className="oc-card-header" style={{ marginBottom: 14 }}>
          <div>
            <h2 className="oc-card-title">
              <span className="oc-card-icon-chip mint">
                <Bell size={15} />
              </span>
              Notifications
              {unreadCount > 0 && (
                <span className="oc-badge oc-badge-success">{unreadCount} unread</span>
              )}
            </h2>
            <p className="oc-card-subtitle">
              Real-time alerts derived from local vouchers, allowances, and sync status
            </p>
          </div>
          <button
            type="button"
            className="oc-btn oc-btn-outline oc-btn-sm"
            disabled={unreadCount === 0}
            onClick={markAllAsRead}
          >
            <CheckCheck size={14} />
            <span>Mark all read</span>
          </button>
        </div>

        <div className="oc-segmented" style={{ maxWidth: 300 }}>
          <button
            type="button"
            className={`oc-segmented-btn ${filter === 'all' ? 'active' : ''}`}
            onClick={() => setFilter('all')}
          >
            All ({notifications.length})
          </button>
          <button
            type="button"
            className={`oc-segmented-btn ${filter === 'unread' ? 'active' : ''}`}
            onClick={() => setFilter('unread')}
          >
            Unread ({unreadCount})
          </button>
        </div>
      </section>

      {visible.length === 0 ? (
        <section className="oc-card">
          <EmptyState
            icon={<Bell size={20} />}
            title={filter === 'unread' ? 'All caught up' : 'No notifications'}
            description={
              filter === 'unread'
                ? 'You have read every alert. Switch to All to review past payment updates.'
                : 'Alerts for incoming receipts, allowance limits, and synchronization will appear here.'
            }
          />
        </section>
      ) : (
        <div className="oc-tx-list">
          {visible.map((item) => {
            const Icon = getCategoryIcon(item.category);
            return (
              <div
                key={item.id}
                className={`oc-list-item-card ${item.read ? '' : 'unread'}`}
                style={{ alignItems: 'flex-start' }}
              >
                <div style={{ display: 'flex', gap: 12, flex: 1, minWidth: 0 }}>
                  <span
                    className={`oc-card-icon-chip ${
                      item.tone === 'sage'
                        ? 'mint'
                        : item.tone === 'sand'
                          ? 'amber'
                          : ''
                    }`}
                    style={
                      item.tone === 'danger'
                        ? {
                            background: 'var(--oc-danger-bg)',
                            color: 'var(--oc-danger)',
                            borderColor: 'var(--oc-danger-border)',
                          }
                        : undefined
                    }
                  >
                    <Icon size={15} />
                  </span>
                  <div style={{ minWidth: 0, flex: 1 }}>
                    <div
                      style={{
                        display: 'flex',
                        alignItems: 'center',
                        gap: 8,
                        flexWrap: 'wrap',
                      }}
                    >
                      <strong style={{ fontSize: '0.9rem', color: 'var(--oc-text)' }}>
                        {item.title}
                      </strong>
                      {!item.read && (
                        <span
                          style={{
                            width: 7,
                            height: 7,
                            borderRadius: '50%',
                            background: 'var(--oc-accent-strong)',
                          }}
                          aria-label="Unread"
                        />
                      )}
                    </div>
                    <p
                      style={{
                        margin: '4px 0 6px',
                        fontSize: '0.82rem',
                        color: 'var(--oc-text-secondary)',
                        lineHeight: 1.5,
                      }}
                    >
                      {item.body}
                    </p>
                    <div className="oc-row-wrap" style={{ gap: 8 }}>
                      <span style={{ fontSize: '0.73rem', color: 'var(--oc-text-muted)' }}>
                        {formatRelativeTime(item.timestamp)}
                      </span>
                      {item.actionLabel && (
                        <button
                          type="button"
                          className="oc-btn oc-btn-outline oc-btn-sm"
                          style={{ minHeight: 28, padding: '3px 10px', fontSize: '0.74rem' }}
                          onClick={() => {
                            markAsRead(item.id);
                            if (item.transactionId) {
                              openTransactionDetail(item.transactionId);
                            } else if (item.targetScreen) {
                              navigate(item.targetScreen);
                            }
                          }}
                        >
                          {item.actionLabel}
                        </button>
                      )}
                      <button
                        type="button"
                        className="oc-btn oc-btn-ghost oc-btn-sm"
                        style={{ minHeight: 28, padding: '3px 8px', fontSize: '0.74rem' }}
                        onClick={() => (item.read ? markAsUnread(item.id) : markAsRead(item.id))}
                      >
                        {item.read ? 'Mark unread' : 'Mark read'}
                      </button>
                    </div>
                  </div>
                </div>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
