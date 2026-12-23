import { BrandLogo } from './components/common/BrandLogo';
import { LoadingState } from './components/common/EmptyState';
import { AppShell } from './components/layout/AppShell';
import { TransactionDetailModal } from './components/transactions/TransactionDetailModal';
import { AnalyticsPage } from './pages/AnalyticsPage';
import { AuthPage } from './pages/AuthPage';
import { HelpSupportPage } from './pages/HelpSupportPage';
import { HomeDashboardPage } from './pages/HomeDashboardPage';
import { NotificationsPage } from './pages/NotificationsPage';
import { OfflineWalletPage } from './pages/OfflineWalletPage';
import { ProfileSettingsPage } from './pages/ProfileSettingsPage';
import { QrScannerPage } from './pages/QrScannerPage';
import { ReceiveMoneyPage } from './pages/ReceiveMoneyPage';
import { SendMoneyPage } from './pages/SendMoneyPage';
import { SyncCentrePage } from './pages/SyncCentrePage';
import { TransactionHistoryPage } from './pages/TransactionHistoryPage';
import type { OfflineCashService } from './services';
import { NotificationProvider } from './state/NotificationContext';
import { ThemeProvider } from './state/ThemeContext';
import { WalletProvider, useWallet, type ConnectivityConfig } from './state/WalletContext';

function ScreenRouter() {
  const { activeScreen, error, clearError } = useWallet();

  return (
    <>
      {error && (
        <div className="oc-banner oc-banner-danger" role="alert">
          <div style={{ flex: 1 }}>{error}</div>
          <button
            type="button"
            className="oc-btn oc-btn-outline oc-btn-sm"
            onClick={clearError}
          >
            Dismiss
          </button>
        </div>
      )}

      {activeScreen === 'home' && <HomeDashboardPage />}
      {activeScreen === 'send' && <SendMoneyPage />}
      {activeScreen === 'receive' && <ReceiveMoneyPage />}
      {activeScreen === 'scan' && <QrScannerPage />}
      {activeScreen === 'history' && <TransactionHistoryPage />}
      {activeScreen === 'wallet' && <OfflineWalletPage />}
      {activeScreen === 'analytics' && <AnalyticsPage />}
      {activeScreen === 'sync' && <SyncCentrePage />}
      {activeScreen === 'notifications' && <NotificationsPage />}
      {activeScreen === 'profile' && <ProfileSettingsPage />}
      {activeScreen === 'support' && <HelpSupportPage />}

      <TransactionDetailModal />
    </>
  );
}

function AuthenticatedShell() {
  const { isHttpMode, isAuthenticated, loading } = useWallet();

  if (isHttpMode && loading) {
    return (
      <div className="oc-auth-shell">
        <div
          style={{
            display: 'flex',
            flexDirection: 'column',
            alignItems: 'center',
            gap: 18,
            width: '100%',
            maxWidth: 420,
          }}
        >
          <BrandLogo variant="horizontal" size={42} subtitle="Offline-First Banking" />
          <div style={{ width: '100%' }}>
            <LoadingState message="Restoring OfflineCash session..." />
          </div>
        </div>
      </div>
    );
  }

  if (isHttpMode && !isAuthenticated) {
    return <AuthPage />;
  }

  return (
    <AppShell>
      <ScreenRouter />
    </AppShell>
  );
}

export function App({
  serviceOverride,
  walletId,
  connectivityConfig,
}: {
  serviceOverride?: OfflineCashService;
  walletId?: string;
  connectivityConfig?: ConnectivityConfig;
}) {
  return (
    <ThemeProvider>
      <WalletProvider
        serviceOverride={serviceOverride}
        walletId={walletId}
        connectivityConfig={connectivityConfig}
      >
        <NotificationProvider>
          <AuthenticatedShell />
        </NotificationProvider>
      </WalletProvider>
    </ThemeProvider>
  );
}

export default App;
