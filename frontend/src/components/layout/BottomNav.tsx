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
      >
        <Home size={20} />
        <span>Home</span>
      </button>

      <button
        type="button"
        className={`oc-bottom-item ${activeScreen === 'history' ? 'active' : ''}`}
        onClick={() => navigate('history')}
        aria-label="History"
      >
        <Clock size={20} />
        <span>History</span>
      </button>

      <button
        type="button"
        className="oc-bottom-scan"
        onClick={() => navigate('scan')}
        aria-label="Scan QR"
        title="Scan QR"
      >
        <QrCode size={24} />
      </button>

      <button
        type="button"
        className={`oc-bottom-item ${activeScreen === 'wallet' ? 'active' : ''}`}
        onClick={() => navigate('wallet')}
        aria-label="Wallet"
      >
        <Wallet size={20} />
        <span>Wallet</span>
      </button>

      <button
        type="button"
        className={`oc-bottom-item ${activeScreen === 'profile' ? 'active' : ''}`}
        onClick={() => navigate('profile')}
        aria-label="Profile"
      >
        <User size={20} />
        <span>Profile</span>
      </button>
    </nav>
  );
}
