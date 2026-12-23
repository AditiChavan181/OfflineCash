import {
  ArrowRight,
  Lock,
  Moon,
  QrCode,
  RefreshCw,
  ShieldCheck,
  Smartphone,
  Sun,
  WifiOff,
} from 'lucide-react';
import { BrandLogo } from '../components/common/BrandLogo';
import { useTheme } from '../state/ThemeContext';

const FEATURES = [
  {
    icon: WifiOff,
    title: 'Spend Without Signal',
    description:
      'Reserve a bounded offline allowance while online and issue signed vouchers over QR, SMS, or Bluetooth when networks drop.',
  },
  {
    icon: ShieldCheck,
    title: 'Honest Provisional State',
    description:
      'Incoming offline funds stay visibly separated and unspendable until authoritative backend verification settles them.',
  },
  {
    icon: Lock,
    title: 'Device-Isolated Keys',
    description:
      'Ed25519 private signing keys live encrypted inside your local wallet agent — never stored in browser storage.',
  },
  {
    icon: RefreshCw,
    title: 'Automatic Reconciliation',
    description:
      'Once real internet connectivity returns, queued vouchers reconcile idempotently against the double-entry ledger.',
  },
];

const STEPS = [
  { num: '01', title: 'Reserve Allowance', body: 'Lock a daily or trip budget with a per-transaction cap while online.' },
  { num: '02', title: 'Pay Offline', body: 'Generate a cryptographically signed QR voucher or compact OC1 SMS payload.' },
  { num: '03', title: 'Settle on Reconnect', body: 'Transactions verify and finalize automatically when connectivity returns.' },
];

export function LandingPage({
  onGetStarted,
  onSignIn,
}: {
  onGetStarted: () => void;
  onSignIn: () => void;
}) {
  const { resolvedTheme, cycleTheme } = useTheme();

  return (
    <div className="oc-landing-shell">
      <header className="oc-landing-nav">
        <div
          className="oc-landing-inner"
          style={{ height: 68, display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 12 }}
        >
          <BrandLogo variant="horizontal" size={34} subtitle="Offline-First Banking" />
          <div className="oc-row-wrap" style={{ gap: 8 }}>
            <button
              type="button"
              className="oc-topbar-icon-btn"
              onClick={cycleTheme}
              aria-label={`Switch to ${resolvedTheme === 'dark' ? 'light' : 'dark'} theme`}
            >
              {resolvedTheme === 'dark' ? <Sun size={15} /> : <Moon size={15} />}
            </button>
            <button type="button" className="oc-btn oc-btn-outline oc-btn-sm" onClick={onSignIn}>
              Sign In
            </button>
            <button type="button" className="oc-btn oc-btn-primary oc-btn-sm" onClick={onGetStarted}>
              Create Wallet
            </button>
          </div>
        </div>
      </header>

      <main className="oc-landing-inner" style={{ paddingTop: 52, paddingBottom: 72 }}>
        {/* Hero */}
        <section
          style={{
            display: 'grid',
            gridTemplateColumns: 'repeat(auto-fit, minmax(min(320px, 100%), 1fr))',
            gap: 40,
            alignItems: 'center',
            marginBottom: 64,
          }}
        >
          <div>
            <span className="oc-pill oc-pill-online" style={{ marginBottom: 16 }}>
              <span className="oc-dot" aria-hidden="true" />
              Resilient Digital Payments
            </span>
            <h1
              style={{
                fontSize: 'clamp(2.25rem, 4.8vw, 3.35rem)',
                fontWeight: 700,
                lineHeight: 1.06,
                letterSpacing: '-0.04em',
                margin: '0 0 16px',
              }}
            >
              Your money, calmly ready —{' '}
              <span style={{ color: 'var(--oc-accent-strong)' }}>even offline.</span>
            </h1>
            <p
              style={{
                fontSize: '1.02rem',
                lineHeight: 1.65,
                color: 'var(--oc-text-secondary)',
                maxWidth: 480,
                margin: '0 0 28px',
              }}
            >
              OfflineCash pairs clean personal banking with cryptographically signed offline
              allowances, QR &amp; SMS vouchers, and automatic double-entry reconciliation.
            </p>
            <div className="oc-row-wrap" style={{ gap: 12 }}>
              <button type="button" className="oc-btn oc-btn-primary" onClick={onGetStarted}>
                <span>Get Started</span>
                <ArrowRight size={16} />
              </button>
              <button type="button" className="oc-btn oc-btn-outline" onClick={onSignIn}>
                Sign In to Wallet
              </button>
            </div>
          </div>

          {/* Reference Balance Preview Card */}
          <div className="oc-hero-card" style={{ padding: 28 }}>
            <div className="oc-hero-top-row">
              <span className="oc-hero-chip">
                <Smartphone size={13} />
                <span>OfflineCash Reference Preview</span>
              </span>
              <span className="oc-pill oc-pill-offline">
                <WifiOff size={12} />
                <span>Offline Ready</span>
              </span>
            </div>
            <div>
              <div className="oc-hero-label">Main Wallet Balance</div>
              <div className="oc-hero-amount">₹6,000.00</div>
              <div className="oc-hero-caption">
                Clear separation between ledger funds, offline reserves, and provisional receipts.
              </div>
            </div>
            <div className="oc-hero-submetrics">
              <div className="oc-hero-submetric">
                <div className="oc-hero-submetric-label">Offline Reserve</div>
                <div className="oc-hero-submetric-val">₹2,000.00</div>
              </div>
              <div className="oc-hero-submetric">
                <div className="oc-hero-submetric-label">Per-Tx Limit</div>
                <div className="oc-hero-submetric-val">₹500.00</div>
              </div>
            </div>
            <div
              style={{
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'space-between',
                gap: 10,
                paddingTop: 14,
                borderTop: '1px solid var(--oc-hero-tile-border)',
                fontSize: '0.78rem',
                color: 'var(--oc-hero-muted)',
              }}
            >
              <span style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}>
                <QrCode size={14} />
                QR · OC1 SMS · Bluetooth
              </span>
              <span>Simulated preview</span>
            </div>
          </div>
        </section>

        {/* Capabilities */}
        <section style={{ marginBottom: 60 }}>
          <div style={{ marginBottom: 24 }}>
            <div className="oc-section-label" style={{ margin: '0 0 6px' }}>
              Built for Trust
            </div>
            <h2 style={{ margin: 0, fontSize: 'clamp(1.45rem, 3vw, 1.9rem)', fontWeight: 700 }}>
              Quietly engineered for real-world connectivity
            </h2>
          </div>
          <div
            style={{
              display: 'grid',
              gridTemplateColumns: 'repeat(auto-fit, minmax(min(240px, 100%), 1fr))',
              gap: 14,
            }}
          >
            {FEATURES.map(({ icon: Icon, title, description }) => (
              <div key={title} className="oc-card oc-stack" style={{ gap: 10 }}>
                <span className="oc-card-icon-chip mint" style={{ width: 38, height: 38, borderRadius: 12 }}>
                  <Icon size={18} />
                </span>
                <h3 style={{ margin: 0, fontSize: '1rem', fontWeight: 700 }}>{title}</h3>
                <p style={{ margin: 0, fontSize: '0.84rem', lineHeight: 1.58, color: 'var(--oc-text-secondary)' }}>
                  {description}
                </p>
              </div>
            ))}
          </div>
        </section>

        {/* How it works */}
        <section className="oc-card oc-card-soft" style={{ padding: 28 }}>
          <h2 style={{ margin: '0 0 20px', fontSize: '1.25rem', fontWeight: 700 }}>
            How OfflineCash works
          </h2>
          <div className="oc-three-col">
            {STEPS.map((step) => (
              <div key={step.num} className="oc-stack" style={{ gap: 6 }}>
                <span
                  className="oc-num"
                  style={{
                    fontFamily: 'var(--oc-font-display)',
                    fontSize: '0.8rem',
                    fontWeight: 700,
                    color: 'var(--oc-accent-strong)',
                  }}
                >
                  {step.num}
                </span>
                <strong style={{ fontSize: '0.96rem' }}>{step.title}</strong>
                <span style={{ fontSize: '0.84rem', color: 'var(--oc-text-secondary)', lineHeight: 1.55 }}>
                  {step.body}
                </span>
              </div>
            ))}
          </div>
        </section>
      </main>
    </div>
  );
}
