import { useState } from 'react';
import { Lock, LogOut, RotateCcw, ShieldCheck, Smartphone, User, WifiOff } from 'lucide-react';
import { StatusBadge } from '../components/common/StatusBadge';
import { useWallet } from '../state/WalletContext';
import { formatDateTime } from '../utils/format';

export function ProfileSettingsPage() {
  const {
    wallet,
    isHttpMode,
    authUser,
    logout,
    localDeviceBinding,
    provisionLocalDevice,
    service,
    simulatedOffline,
    setSimulatedOffline,
    browserOnline,
    internetOnline,
    walletAgentAvailable,
    backendAvailable,
    connectivityChecking,
    checkConnectivityNow,
    sessionDevice,
    registerDevice,
    attestDevice,
    resetDemoState,
    busyAction,
  } = useWallet();

  const [deviceFeedback, setDeviceFeedback] = useState<string | null>(null);
  const [deviceError, setDeviceError] = useState<string | null>(null);

  if (!wallet) return null;

  const handleRegisterAndAttest = async () => {
    setDeviceFeedback(null);
    setDeviceError(null);
    try {
      if (isHttpMode) {
        const attested = await provisionLocalDevice();
        setDeviceFeedback(
          `Device ${attested.device_id} provisioned in local EncryptedKeyStore and attested at ${formatDateTime(attested.attestation_verified_at)}.`
        );
        return;
      }
      const devId = `DEV_${Date.now().toString(36).toUpperCase()}`;
      const registered = await registerDevice({
        device_id: devId,
        wallet_id: wallet.wallet_id,
        public_key_b64: 'SIMULATED_PUBLIC_KEY_B64_NOT_A_REAL_SECRET_KEY',
        device_fingerprint: 'browser-pwa-demo-fingerprint',
        is_rooted_or_tampered: false,
      });
      const attested = await attestDevice(registered.device_id, registered.fingerprint_hash, false);
      setDeviceFeedback(
        `Device ${attested.device_id} registered and attested at ${formatDateTime(attested.attestation_verified_at)}.`
      );
    } catch (err) {
      setDeviceError(err instanceof Error ? err.message : 'Device registration/attestation failed.');
    }
  };

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
      <div className="oc-two-col">
        {/* User & Wallet Information */}
        <section className="oc-card">
          <div className="oc-card-header">
            <h2 className="oc-card-title">
              <User size={18} color="var(--oc-purple-700)" />
              Profile &amp; Wallet Information
            </h2>
            <StatusBadge status={wallet.status} />
          </div>

          <div className="oc-stat-grid">
            <div className="oc-stat-tile">
              <div className="oc-stat-label">Owner</div>
              <div style={{ fontWeight: 700 }}>
                {authUser ? `${authUser.full_name} (${authUser.email})` : wallet.owner_id ?? 'Not set'}
              </div>
            </div>
            <div className="oc-stat-tile">
              <div className="oc-stat-label">Wallet ID</div>
              <div className="oc-mono" style={{ fontWeight: 700 }}>
                {wallet.wallet_id}
              </div>
            </div>
            <div className="oc-stat-tile">
              <div className="oc-stat-label">Primary Currency</div>
              <div style={{ fontWeight: 700 }}>{wallet.currency}</div>
            </div>
            <div className="oc-stat-tile">
              <div className="oc-stat-label">Created</div>
              <div style={{ fontWeight: 600, fontSize: '0.82rem' }}>
                {formatDateTime(wallet.created_at)}
              </div>
            </div>
          </div>

          {isHttpMode && authUser && (
            <div style={{ marginTop: 14 }}>
              <button
                type="button"
                className="oc-btn oc-btn-outline oc-btn-sm"
                disabled={busyAction !== null}
                onClick={() => void logout()}
              >
                <LogOut size={15} />
                <span>Sign Out ({authUser.role})</span>
              </button>
            </div>
          )}
        </section>

        {/* Registered Device & Security Information */}
        <section className="oc-card">
          <div className="oc-card-header">
            <h2 className="oc-card-title">
              <Smartphone size={18} color="var(--oc-purple-700)" />
              Registered Device &amp; Trust
            </h2>
            {sessionDevice ? (
              <StatusBadge status={sessionDevice.status} />
            ) : localDeviceBinding ? (
              <StatusBadge status={localDeviceBinding.status} />
            ) : (
              <span className="oc-badge oc-badge-info">Bound: {wallet.device_id ?? 'None'}</span>
            )}
          </div>

          <div style={{ fontSize: '0.84rem', color: 'var(--oc-text-muted)', marginBottom: 12 }}>
            Wallet Device ID:{' '}
            <strong>{localDeviceBinding?.device_id ?? wallet.device_id ?? 'Unassigned'}</strong>
            {(sessionDevice || localDeviceBinding) && (
              <div style={{ marginTop: 6 }}>
                Key ID: <code>{sessionDevice?.kid ?? localDeviceBinding?.kid}</code>
              </div>
            )}
          </div>

          <div className="oc-banner oc-banner-info" style={{ marginBottom: 12 }}>
            <Lock size={16} style={{ flexShrink: 0, marginTop: 2 }} />
            <span>
              <strong>Security Boundary:</strong> Private signing keys are never stored in{' '}
              <code>localStorage</code> or sent to the backend. In HTTP mode, Ed25519 keys remain
              encrypted inside the Local Wallet Agent keystore.
            </span>
          </div>

          <button
            type="button"
            className="oc-btn oc-btn-secondary"
            disabled={busyAction !== null}
            onClick={() => void handleRegisterAndAttest()}
          >
            <ShieldCheck size={16} />
            <span>
              {isHttpMode
                ? 'Provision & Attest Local Device Key'
                : 'Test Device Registration & Attestation'}
            </span>
          </button>

          {deviceFeedback && (
            <div className="oc-banner oc-banner-success" style={{ marginTop: 12 }}>
              {deviceFeedback}
            </div>
          )}
          {deviceError && (
            <div className="oc-banner oc-banner-danger" role="alert" style={{ marginTop: 12 }}>
              {deviceError}
            </div>
          )}
        </section>
      </div>

      {/* Application Settings */}
      <section className="oc-card">
        <div className="oc-card-header">
          <h2 className="oc-card-title">Application Settings</h2>
        </div>

        <div style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
          <div
            style={{
              display: 'flex',
              justifyContent: 'space-between',
              alignItems: 'center',
              gap: 12,
              flexWrap: 'wrap',
              paddingBottom: 12,
              borderBottom: '1px solid var(--oc-border)',
            }}
          >
            <div>
              <div style={{ fontWeight: 600, display: 'flex', alignItems: 'center', gap: 6 }}>
                <WifiOff size={16} color="var(--oc-purple-700)" />
                Simulate Offline Mode
              </div>
              <div style={{ fontSize: '0.8rem', color: 'var(--oc-text-muted)' }}>
                Verified internet: <strong>{internetOnline ? 'online' : 'offline'}</strong> (browser
                signal: {browserOnline ? 'online' : 'offline'}), Wallet Agent:{' '}
                <strong>{walletAgentAvailable ? 'ready' : 'unavailable'}</strong>, Backend:{' '}
                <strong>{backendAvailable ? 'reachable' : 'unreachable'}</strong>.
              </div>
            </div>
            <div className="oc-row-wrap">
              <button
                type="button"
                className="oc-btn oc-btn-outline oc-btn-sm"
                disabled={connectivityChecking}
                onClick={() => void checkConnectivityNow()}
              >
                {connectivityChecking ? 'Checking...' : 'Verify Internet'}
              </button>
              <button
                type="button"
                role="switch"
                aria-checked={simulatedOffline}
                className={`oc-btn oc-btn-sm ${simulatedOffline ? 'oc-btn-primary' : 'oc-btn-outline'}`}
                onClick={() => setSimulatedOffline(!simulatedOffline)}
              >
                {simulatedOffline ? 'Offline Simulation ON' : 'Offline Simulation OFF'}
              </button>
            </div>
          </div>

          <div
            style={{
              display: 'flex',
              justifyContent: 'space-between',
              alignItems: 'center',
              gap: 12,
              flexWrap: 'wrap',
            }}
          >
            <div>
              <div style={{ fontWeight: 600 }}>Service Adapter Mode</div>
              <div style={{ fontSize: '0.8rem', color: 'var(--oc-text-muted)' }}>
                Configured via <code>VITE_API_MODE</code>: <strong>{service.mode}</strong>
              </div>
            </div>
            {service.mode === 'mock' && (
              <button
                type="button"
                className="oc-btn oc-btn-danger oc-btn-sm"
                disabled={busyAction !== null}
                onClick={() => void resetDemoState()}
              >
                <RotateCcw size={15} />
                <span>Reset Prototype Demo Data</span>
              </button>
            )}
          </div>
        </div>
      </section>
    </div>
  );
}
