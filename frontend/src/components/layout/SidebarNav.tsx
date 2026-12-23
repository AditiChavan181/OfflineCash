import {
  ArrowDownLeft,
  ArrowUpRight,
  BarChart3,
  Bell,
  Clock,
  HelpCircle,
  Home,
  QrCode,
  RefreshCw,
  User,
  Wallet,
} from 'lucide-react';
import { useNotifications } from '../../state/NotificationContext';
import type { AppScreen } from '../../state/WalletContext';
import { useWallet } from '../../state/WalletContext';
import { BrandLogo } from '../common/BrandLogo';

interface NavGroup {
  label: string;
  items: Array<{ id: AppScreen; label: string; icon: typeof Home }>;
}

const NAV_GROUPS: NavGroup[] = [
  {
    label: 'Workspace',
    items: [
      { id: 'home', label: 'Home', icon: Home },
      { id: 'send', label: 'Send Money', icon: ArrowUpRight },
      { id: 'receive', label: 'Receive Money', icon: ArrowDownLeft },
      { id: 'scan', label: 'Scan QR', icon: QrCode },
      { id: 'wallet', label: 'Offline Wallet', icon: Wallet },
    ],
  },
  {
    label: 'Insights',
    items: [
      { id: 'history', label: 'History', icon: Clock },
      { id: 'analytics', label: 'Analytics', icon: BarChart3 },
      { id: 'sync', label: 'Sync Centre', icon: RefreshCw },
    ],
  },
  {
    label: 'Account',
    items: [
      { id: 'notifications', label: 'Notifications', icon: Bell },
      { id: 'profile', label: 'Profile & Settings', icon: User },
      { id: 'support', label: 'Help & Support', icon: HelpCircle },
    ],
  },
];

export function SidebarNav() {
  const {
    activeScreen,
    navigate,
    service,
    isEffectivelyOnline,
    walletAgentAvailable,
    backendAvailable,
    syncStatus,
  } = useWallet();
  const { unreadCount } = useNotifications();
  const pendingCount =
    (syncStatus?.pending_sync_count ?? 0) + (syncStatus?.incoming_provisional_count ?? 0);

  return (
    <aside className="oc-sidebar" aria-label="Primary sidebar navigation">
      <div className="oc-sidebar-logo">
        <BrandLogo variant="horizontal" size={36} subtitle="Offline-First Banking" />
      </div>

      <nav className="oc-sidebar-nav">
        {NAV_GROUPS.map((group) => (
          <div key={group.label} style={{ display: 'flex', flexDirection: 'column', gap: 1, marginBottom: 4 }}>
            <div className="oc-sidebar-section-label">{group.label}</div>
            {group.items.map(({ id, label, icon: Icon }) => {
              const active = activeScreen === id;
              return (
                <button
                  key={id}
                  type="button"
                  className={`oc-nav-btn ${active ? 'active' : ''}`}
                  onClick={() => navigate(id)}
                  aria-current={active ? 'page' : undefined}
                >
                  <span className="oc-nav-icon-wrap">
                    <Icon size={15} />
                  </span>
                  <span style={{ flex: 1 }}>{label}</span>
                  {id === 'sync' && pendingCount > 0 && (
                    <span className="oc-nav-count">{pendingCount}</span>
                  )}
                  {id === 'notifications' && unreadCount > 0 && (
                    <span className="oc-nav-count sage">{unreadCount}</span>
                  )}
                </button>
              );
            })}
          </div>
        ))}
      </nav>

      <div className="oc-sidebar-footer">
        <div className="oc-sidebar-diag-row">
          <span className="oc-sidebar-diag-label">
            <span className={`oc-diag-dot ${isEffectivelyOnline ? 'ok' : 'off'}`} />
            Internet
          </span>
          <strong>{isEffectivelyOnline ? 'Online' : 'Offline Mode'}</strong>
        </div>
        <div className="oc-sidebar-diag-row">
          <span className="oc-sidebar-diag-label">
            <span className={`oc-diag-dot ${walletAgentAvailable ? 'ok' : 'off'}`} />
            Wallet Agent
          </span>
          <strong>{walletAgentAvailable ? 'Ready' : 'Offline'}</strong>
        </div>
        <div className="oc-sidebar-diag-row">
          <span className="oc-sidebar-diag-label">
            <span className={`oc-diag-dot ${backendAvailable ? 'ok' : 'off'}`} />
            Backend
          </span>
          <strong>{backendAvailable ? 'Reachable' : 'Unreachable'}</strong>
        </div>
        <div
          className="oc-sidebar-diag-row"
          style={{ paddingTop: 6, marginTop: 2, borderTop: '1px solid var(--oc-divider)' }}
        >
          <span className="oc-sidebar-diag-label">Adapter</span>
          <strong>{service.mode === 'mock' ? 'Simulated' : 'FastAPI HTTP'}</strong>
        </div>
      </div>
    </aside>
  );
}
