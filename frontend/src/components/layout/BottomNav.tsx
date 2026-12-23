import { Clock, Home, QrCode, User, Wallet } from 'lucide-react';
import { useWallet } from '../../state/WalletContext';

export function BottomNav() {
  const { activeScreen, navigate } = useWallet();

  return (
    <nav className="oc-bottom-nav" aria-label="Mobile bottom navigation">
      <button
        type="button"
        className={`oc-bottom-item ${activeScreen === 'home' ? 'active' : ''}`}
        onClick={() => navigate('home')}
        aria-label="Home"
        aria-current={activeScreen === 'home' ? 'page' : undefined}
      >
        <Home size={19} />
        <span>Home</span>
      </button>

      <button
        type="button"
        className={`oc-bottom-item ${activeScreen === 'history' || activeScreen === 'analytics' ? 'active' : ''}`}
        onClick={() => navigate('history')}
        aria-label="History"
        aria-current={activeScreen === 'history' ? 'page' : undefined}
      >
        <Clock size={19} />
        <span>History</span>
      </button>

      <button
        type="button"
        className="oc-bottom-scan"
        onClick={() => navigate('scan')}
        aria-label="Scan QR"
        title="Scan QR"
      >
        <QrCode size={22} />
      </button>

      <button
        type="button"
        className={`oc-bottom-item ${activeScreen === 'wallet' ? 'active' : ''}`}
        onClick={() => navigate('wallet')}
        aria-label="Wallet"
        aria-current={activeScreen === 'wallet' ? 'page' : undefined}
      >
        <Wallet size={19} />
        <span>Wallet</span>
      </button>

      <button
        type="button"
        className={`oc-bottom-item ${activeScreen === 'profile' || activeScreen === 'support' ? 'active' : ''}`}
        onClick={() => navigate('profile')}
        aria-label="Profile"
        aria-current={activeScreen === 'profile' ? 'page' : undefined}
      >
        <User size={19} />
        <span>Profile</span>
      </button>
    </nav>
  );
}
