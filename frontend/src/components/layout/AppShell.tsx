import { useEffect, useState, type ReactNode } from 'react';
import { Bell, HelpCircle, Moon, RefreshCw, Sun } from 'lucide-react';
import { useNotifications } from '../../state/NotificationContext';
import { useTheme } from '../../state/ThemeContext';
import { useWallet, type AppScreen } from '../../state/WalletContext';
import { BrandLogo } from '../common/BrandLogo';
import { ConnectivityPill } from '../common/ConnectivityPill';
import { PrototypeBanner } from '../common/PrototypeBanner';
import { BottomNav } from './BottomNav';
import { SidebarNav } from './SidebarNav';

const SCREEN_TITLES: Record<AppScreen, { title: string; subtitle: string }> = {
  home: { title: 'Dashboard', subtitle: 'Overview of your balances, reserves, and recent activity' },
  send: { title: 'Send Money', subtitle: 'Create and deliver a signed offline payment voucher' },
  receive: { title: 'Receive Money', subtitle: 'Share your receive QR and manage incoming receipts' },
  scan: { title: 'Scan QR', subtitle: 'Scan or validate OfflineCash QR, SMS, or Bluetooth payloads' },
  history: { title: 'Transaction History', subtitle: 'Search, filter, and inspect every ledger entry' },
  wallet: { title: 'Offline Wallet', subtitle: 'Allowances, reserved limits, and provisional funds' },
  analytics: { title: 'Analytics', subtitle: 'Spending cadence, payment channels, and settlement mix' },
  sync: { title: 'Synchronization Centre', subtitle: 'Reconcile queued offline vouchers with the ledger' },
  notifications: { title: 'Notifications', subtitle: 'Payment alerts, allowance status, and sync updates' },
  profile: { title: 'Profile & Settings', subtitle: 'Identity, appearance, device trust, and simulation controls' },
  support: { title: 'Help & Support', subtitle: 'Guides, offline safety principles, and transport limits' },
};

export function AppShell({ children }: { children: ReactNode }) {
  const { activeScreen, navigate, isEffectivelyOnline, service, wallet, authUser, syncStatus } =
    useWallet();
  const { resolvedTheme, cycleTheme } = useTheme();
  const { unreadCount } = useNotifications();
  const meta = SCREEN_TITLES[activeScreen];
  const [scrolled, setScrolled] = useState(false);

  useEffect(() => {
    const onScroll = () => setScrolled(window.scrollY > 8);
    window.addEventListener('scroll', onScroll, { passive: true });
    return () => window.removeEventListener('scroll', onScroll);
  }, []);

  useEffect(() => {
    if (typeof window !== 'undefined' && typeof window.scrollTo === 'function') {
      window.scrollTo(0, 0);
    }
  }, [activeScreen]);

  const displayName = authUser?.full_name ?? wallet?.owner_id ?? 'OC';
  const initials = displayName
    .split(/\s+/)
    .map((p) => p[0] ?? '')
    .join('')
    .slice(0, 2)
    .toUpperCase() || 'OC';
  const syncBadgeCount =
    (syncStatus?.pending_sync_count ?? 0) + (syncStatus?.failed_sync_count ?? 0);

  return (
    <div className="oc-app">
      <SidebarNav />

      <div className="oc-main-wrap">
        <header
          className="oc-topbar"
          style={{
            boxShadow: scrolled ? 'var(--oc-shadow-xs)' : 'none',
          }}
        >
          <div className="oc-topbar-brand">
            <BrandLogo variant="horizontal" size={32} subtitle={meta.title} />
          </div>

          <div className="oc-topbar-desktop-title">
            <span className="oc-topbar-page-title">{meta.title}</span>
            <span className="oc-topbar-page-subtitle">{meta.subtitle}</span>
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
              className="oc-topbar-icon-btn"
              onClick={cycleTheme}
              aria-label={`Switch to ${resolvedTheme === 'dark' ? 'light' : 'dark'} theme`}
              title={`Theme: ${resolvedTheme === 'dark' ? 'Dark' : 'Light'}`}
            >
              {resolvedTheme === 'dark' ? <Sun size={16} /> : <Moon size={16} />}
            </button>

            <button
              type="button"
              className="oc-topbar-icon-btn"
              onClick={() => navigate('notifications')}
              aria-label="Open Notifications"
              title="Notifications"
            >
              <Bell size={16} />
              {unreadCount > 0 && (
                <span className="oc-topbar-badge-dot">{unreadCount > 9 ? '9+' : unreadCount}</span>
              )}
            </button>

            <button
              type="button"
              className="oc-topbar-icon-btn oc-mobile-only oc-hide-sm"
              onClick={() => navigate('sync')}
              aria-label="Open Sync Centre"
              title="Sync Centre"
            >
              <RefreshCw size={15} />
              {syncBadgeCount > 0 && (
                <span className="oc-topbar-badge-dot">{syncBadgeCount}</span>
              )}
            </button>

            <button
              type="button"
              className="oc-topbar-icon-btn oc-desktop-only"
              onClick={() => navigate('support')}
              aria-label="Open Help and Support"
              title="Help & Support"
            >
              <HelpCircle size={16} />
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

        <main className="oc-page-content" key={activeScreen}>
          <PrototypeBanner mode={service.mode} />
          {children}
        </main>
      </div>

      <BottomNav />
    </div>
  );
}
