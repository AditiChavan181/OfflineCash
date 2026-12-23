import { useState } from 'react';
import {
  Bluetooth,
  ChevronDown,
  HelpCircle,
  Lock,
  MessageSquare,
  Nfc,
  QrCode,
  RefreshCw,
  ShieldCheck,
  Wallet,
} from 'lucide-react';
import { useWallet } from '../state/WalletContext';

const FAQS = [
  {
    q: 'Why can’t I spend incoming offline payments right away?',
    a: 'Incoming offline vouchers are stored as PROVISIONAL or OFFLINE_ACCEPTED. Until your device reconnects and the central backend verifies signatures against replay/double-spend guards, those funds remain segregated and unspendable.',
  },
  {
    q: 'What is the difference between Main Wallet Balance and Available Offline Balance?',
    a: 'Main Wallet Balance is the authoritative total held on the backend ledger (including funds reserved for offline use). Available Offline Balance is the remaining portion of your signed offline allowance certificate ready to spend without internet.',
  },
  {
    q: 'Where are my private signing keys stored?',
    a: 'Ed25519 private signing keys are generated and encrypted strictly inside the local device wallet agent using PBKDF2-HMAC-SHA256 and AES-256-GCM. They are never saved in browser localStorage or sent to the backend.',
  },
  {
    q: 'What happens if I lose internet after paying someone via QR?',
    a: 'Your payment is already signed and reserved locally with a unique nonce and idempotency key. It stays safely queued on your device and reconciles automatically once external internet connectivity returns.',
  },
  {
    q: 'Why do Bluetooth and NFC show browser limitations?',
    a: 'Standard web browsers cannot host a Bluetooth GATT peripheral server or perform NFC card emulation. OfflineCash detects capability transparently and always provides QR Code and compact OC1 SMS fallbacks.',
  },
];

const TRANSPORTS = [
  {
    icon: QrCode,
    name: 'QR Code',
    status: 'Supported',
    tone: 'success' as const,
    note: 'Primary offline rail across desktop & mobile browsers.',
  },
  {
    icon: MessageSquare,
    name: 'Offline SMS (OC1)',
    status: 'Supported',
    tone: 'success' as const,
    note: 'Compact base64url signed voucher copyable into any SMS app.',
  },
  {
    icon: Bluetooth,
    name: 'Bluetooth (BLE)',
    status: 'Browser dependent',
    tone: 'warning' as const,
    note: 'Web Bluetooth Central where available; automatic QR fallback.',
  },
  {
    icon: Nfc,
    name: 'NFC Tap',
    status: 'Export only',
    tone: 'info' as const,
    note: 'Native app required for card emulation; JSON export supported.',
  },
];

export function HelpSupportPage() {
  const { navigate, isEffectivelyOnline, walletAgentAvailable, backendAvailable } = useWallet();
  const [openIndex, setOpenIndex] = useState<number>(0);

  return (
    <div className="oc-stack" style={{ maxWidth: 920 }}>
      {/* Quick Help Cards */}
      <div className="oc-three-col">
        <button
          type="button"
          className="oc-card"
          style={{ textAlign: 'left', display: 'flex', flexDirection: 'column', gap: 10 }}
          onClick={() => navigate('wallet')}
        >
          <span className="oc-card-icon-chip mint">
            <Wallet size={15} />
          </span>
          <strong style={{ fontSize: '0.94rem' }}>Manage Allowances</strong>
          <span style={{ fontSize: '0.8rem', color: 'var(--oc-text-muted)', lineHeight: 1.45 }}>
            Reserve offline funds, set per-transaction limits, and check remaining allowance.
          </span>
        </button>

        <button
          type="button"
          className="oc-card"
          style={{ textAlign: 'left', display: 'flex', flexDirection: 'column', gap: 10 }}
          onClick={() => navigate('sync')}
        >
          <span className="oc-card-icon-chip amber">
            <RefreshCw size={15} />
          </span>
          <strong style={{ fontSize: '0.94rem' }}>Diagnostics &amp; Sync</strong>
          <span style={{ fontSize: '0.8rem', color: 'var(--oc-text-muted)', lineHeight: 1.45 }}>
            Inspect retry queues, run consistency checks, or trigger manual reconciliation.
          </span>
        </button>

        <button
          type="button"
          className="oc-card"
          style={{ textAlign: 'left', display: 'flex', flexDirection: 'column', gap: 10 }}
          onClick={() => navigate('profile')}
        >
          <span className="oc-card-icon-chip">
            <Lock size={15} />
          </span>
          <strong style={{ fontSize: '0.94rem' }}>Security &amp; Devices</strong>
          <span style={{ fontSize: '0.8rem', color: 'var(--oc-text-muted)', lineHeight: 1.45 }}>
            Verify device attestation, toggle appearance, or test offline simulation mode.
          </span>
        </button>
      </div>

      {/* Live System Status Strip */}
      <section className="oc-card oc-card-soft">
        <div
          style={{
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'space-between',
            gap: 12,
            flexWrap: 'wrap',
          }}
        >
          <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
            <ShieldCheck size={18} color="var(--oc-accent-strong)" />
            <div>
              <strong style={{ fontSize: '0.9rem' }}>Current Environment Status</strong>
              <div style={{ fontSize: '0.78rem', color: 'var(--oc-text-muted)' }}>
                Internet: {isEffectivelyOnline ? 'Online' : 'Offline'} · Wallet Agent:{' '}
                {walletAgentAvailable ? 'Ready' : 'Unavailable'} · Backend:{' '}
                {backendAvailable ? 'Reachable' : 'Unreachable'}
              </div>
            </div>
          </div>
          <button
            type="button"
            className="oc-btn oc-btn-outline oc-btn-sm"
            onClick={() => navigate('sync')}
          >
            Open Sync Centre
          </button>
        </div>
      </section>

      {/* Transport Compatibility */}
      <section className="oc-card">
        <div className="oc-card-header">
          <h2 className="oc-card-title">Offline Transport Compatibility</h2>
        </div>
        <div className="oc-two-col" style={{ gap: 12 }}>
          {TRANSPORTS.map(({ icon: Icon, name, status, tone, note }) => (
            <div key={name} className="oc-subcard" style={{ display: 'flex', gap: 12 }}>
              <span className="oc-card-icon-chip">
                <Icon size={15} />
              </span>
              <div style={{ minWidth: 0, flex: 1 }}>
                <div className="oc-row-wrap" style={{ justifyContent: 'space-between', gap: 6 }}>
                  <strong style={{ fontSize: '0.88rem' }}>{name}</strong>
                  <span className={`oc-badge oc-badge-${tone}`}>{status}</span>
                </div>
                <p style={{ margin: '4px 0 0', fontSize: '0.79rem', color: 'var(--oc-text-muted)', lineHeight: 1.45 }}>
                  {note}
                </p>
              </div>
            </div>
          ))}
        </div>
      </section>

      {/* FAQ Accordion */}
      <section className="oc-card">
        <div className="oc-card-header">
          <h2 className="oc-card-title">
            <span className="oc-card-icon-chip mint">
              <HelpCircle size={15} />
            </span>
            Frequently Asked Questions
          </h2>
        </div>
        <div className="oc-stack" style={{ gap: 8 }}>
          {FAQS.map((item, idx) => {
            const isOpen = openIndex === idx;
            return (
              <div key={item.q} className="oc-accordion-item" data-open={isOpen}>
                <button
                  type="button"
                  className="oc-accordion-trigger"
                  aria-expanded={isOpen}
                  onClick={() => setOpenIndex(isOpen ? -1 : idx)}
                >
                  <span>{item.q}</span>
                  <ChevronDown
                    size={16}
                    style={{
                      flexShrink: 0,
                      transform: isOpen ? 'rotate(180deg)' : 'rotate(0deg)',
                      transition: 'transform 0.2s ease',
                    }}
                  />
                </button>
                {isOpen && <div className="oc-accordion-body">{item.a}</div>}
              </div>
            );
          })}
        </div>
      </section>
    </div>
  );
}
