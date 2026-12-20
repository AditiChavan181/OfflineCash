import {
  ArrowDownLeft,
  ArrowUpRight,
  Clock,
  Home,
  QrCode,
  RefreshCw,
  User,
  Wallet,
} from 'lucide-react';
import type { AppScreen } from '../../state/WalletContext';
import { useWallet } from '../../state/WalletContext';

const NAV_ITEMS: Array<{ id: AppScreen; label: string; icon: typeof Home }> = [
  { id: 'home', label: 'Home', icon: Home },
  { id: 'send', label: 'Send Money', icon: ArrowUpRight },
  { id: 'receive', label: 'Receive Money', icon: ArrowDownLeft },
  { id: 'scan', label: 'Scan QR', icon: QrCode },
  { id: 'history', label: 'History', icon: Clock },
  { id: 'wallet', label: 'Offline Wallet', icon: Wallet },
  { id: 'sync', label: 'Sync Centre', icon: RefreshCw },
  { id: 'profile', label: 'Profile & Settings', icon: User },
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
  const pendingCount =
    (syncStatus?.pending_sync_count ?? 0) + (syncStatus?.incoming_provisional_count ?? 0);

  return (
    <aside className="oc-sidebar" aria-label="Primary sidebar navigation">
      <div className="oc-sidebar-logo">
        <img src="/icons/icon-192.svg" alt="OfflineCash logo" />
        <div>
          <div style={{ fontWeight: 700, fontSize: '1.05rem', letterSpacing: '-0.02em' }}>
            OfflineCash
          </div>
          <div style={{ fontSize: '0.72rem', opacity: 0.78 }}>Offline-First Payments</div>
        </div>
      </div>

      <nav className="oc-sidebar-nav">
        {NAV_ITEMS.map(({ id, label, icon: Icon }) => {
          const active = activeScreen === id;
          return (
            <button
              key={id}
              type="button"
              className={`oc-nav-btn ${active ? 'active' : ''}`}
              onClick={() => navigate(id)}
              aria-current={active ? 'page' : undefined}
            >
              <Icon size={18} />
              <span style={{ flex: 1 }}>{label}</span>
              {id === 'sync' && pendingCount > 0 && (
                <span
                  style={{
                    background: 'rgba(255,255,255,0.22)',
                    padding: '2px 7px',
                    borderRadius: 999,
                    fontSize: '0.72rem',
                    fontWeight: 700,
                  }}
                >
                  {pendingCount}
                </span>
              )}
            </button>
          );
        })}
      </nav>

      <div className="oc-sidebar-footer">
        <div>
          Internet: <strong>{isEffectivelyOnline ? 'Online' : 'Offline Mode'}</strong>
        </div>
        <div>
          Wallet Agent: <strong>{walletAgentAvailable ? 'Ready' : 'Offline'}</strong>
        </div>
        <div>
          Central Backend: <strong>{backendAvailable ? 'Reachable' : 'Unreachable'}</strong>
        </div>
        <div>
          Adapter: <strong>{service.mode === 'mock' ? 'Simulated Mock' : 'FastAPI HTTP'}</strong>
        </div>
      </div>
    </aside>
  );
}
