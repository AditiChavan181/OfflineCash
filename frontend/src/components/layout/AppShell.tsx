import type { ReactNode } from 'react';
import { RefreshCw } from 'lucide-react';
import { useWallet, type AppScreen } from '../../state/WalletContext';
import { ConnectivityPill } from '../common/ConnectivityPill';
import { PrototypeBanner } from '../common/PrototypeBanner';
import { BottomNav } from './BottomNav';
import { SidebarNav } from './SidebarNav';

const SCREEN_TITLES: Record<AppScreen, { title: string; subtitle: string }> = {
  home: { title: 'Dashboard', subtitle: 'Overview of your offline spending & settlement status' },
  send: { title: 'Send Money', subtitle: 'Create a signed offline payment voucher' },
  receive: { title: 'Receive Money', subtitle: 'Share your wallet QR & confirm incoming funds' },
  scan: { title: 'Scan QR', subtitle: 'Scan or import an OfflineCash payment QR payload' },
  history: { title: 'Transaction History', subtitle: 'Filter, inspect, and audit offline vouchers' },
  wallet: { title: 'Offline Wallet', subtitle: 'Allowances, pending reserves & provisional receipts' },
  sync: { title: 'Synchronization Centre', subtitle: 'Reconcile offline queue with backend ledger' },
  profile: { title: 'Profile & Settings', subtitle: 'Wallet identity, device trust & app preferences' },
};

export function AppShell({ children }: { children: ReactNode }) {
  const { activeScreen, navigate, isEffectivelyOnline, service, wallet, syncStatus } = useWallet();
  const meta = SCREEN_TITLES[activeScreen];
  const initials = (wallet?.owner_id ?? 'OC').slice(0, 2).toUpperCase();
  const syncBadgeCount =
    (syncStatus?.pending_sync_count ?? 0) + (syncStatus?.failed_sync_count ?? 0);

  return (
    <div className="oc-app">
      <SidebarNav />

      <div className="oc-main-wrap">
        <header className="oc-topbar">
          <div className="oc-topbar-brand">
            <img src="/icons/icon-192.svg" alt="OfflineCash icon" />
            <div style={{ minWidth: 0 }}>
              <div className="oc-topbar-title">OfflineCash</div>
              <div className="oc-topbar-subtitle">{meta.title}</div>
            </div>
          </div>

          <div className="oc-topbar-desktop-title">
            <span style={{ fontWeight: 700, fontSize: '1.1rem' }}>{meta.title}</span>
            <span style={{ fontSize: '0.78rem', color: 'var(--oc-text-muted)' }}>
              {meta.subtitle}
            </span>
          </div>

          <div className="oc-topbar-actions">
            <span className="oc-mobile-only">
              <ConnectivityPill isOnline={isEffectivelyOnline} mode={service.mode} light />
            </span>
            <span className="oc-desktop-only">
              <ConnectivityPill isOnline={isEffectivelyOnline} mode={service.mode} />
            </span>

            <button
              type="button"
              className="oc-btn oc-btn-secondary oc-btn-sm oc-mobile-only"
              onClick={() => navigate('sync')}
              aria-label="Open Sync Centre"
              style={{
                background: 'rgba(255,255,255,0.16)',
                color: '#fff',
                borderColor: 'rgba(255,255,255,0.28)',
              }}
            >
              <RefreshCw size={14} />
              {syncBadgeCount > 0 && <span>{syncBadgeCount}</span>}
            </button>

            <button
              type="button"
              className="oc-avatar-btn"
              onClick={() => navigate('profile')}
              aria-label="Open Profile and Settings"
              title="Profile & Settings"
            >
              {initials}
            </button>
          </div>
        </header>

        <main className="oc-page-content">
          <PrototypeBanner mode={service.mode} />
          {children}
        </main>
      </div>

      <BottomNav />
    </div>
  );
}
