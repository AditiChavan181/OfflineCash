import { useState, type FormEvent } from 'react';
import {
  ArrowLeft,
  Lock,
  LogIn,
  Moon,
  ShieldCheck,
  Sun,
  UserPlus,
  WifiOff,
} from 'lucide-react';
import { BrandLogo } from '../components/common/BrandLogo';
import { useTheme } from '../state/ThemeContext';
import { useWallet } from '../state/WalletContext';
import { LandingPage } from './LandingPage';

export function AuthPage() {
  const { login, register, busyAction } = useWallet();
  const { resolvedTheme, cycleTheme } = useTheme();
  const [showLanding, setShowLanding] = useState(false);
  const [mode, setMode] = useState<'login' | 'register'>('login');
  const [email, setEmail] = useState('');
  const [fullName, setFullName] = useState('');
  const [phone, setPhone] = useState('');
  const [password, setPassword] = useState('');
  const [role, setRole] = useState<'USER' | 'MERCHANT'>('USER');
  const [error, setError] = useState<string | null>(null);

  if (showLanding) {
    return (
      <LandingPage
        onSignIn={() => {
          setMode('login');
          setShowLanding(false);
        }}
        onGetStarted={() => {
          setMode('register');
          setShowLanding(false);
        }}
      />
    );
  }

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    setError(null);
    try {
      if (mode === 'login') {
        await login(email.trim(), password);
      } else {
        await register({
          email: email.trim(),
          full_name: fullName.trim(),
          password,
          phone: phone.trim() || null,
          role,
        });
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Authentication failed.');
    }
  };

  return (
    <div className="oc-auth-shell">
      <div className="oc-auth-frame">
        {/* Left Editorial Brand Showcase */}
        <section className="oc-auth-visual" aria-label="OfflineCash highlights">
          <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 12 }}>
            <BrandLogo variant="horizontal" size={36} subtitle="Offline-First Banking" />
            <button
              type="button"
              className="oc-btn oc-btn-outline oc-btn-sm"
              onClick={() => setShowLanding(true)}
            >
              Overview
            </button>
          </div>

          <div>
            <span
              style={{
                fontSize: '0.7rem',
                fontWeight: 700,
                letterSpacing: '0.1em',
                textTransform: 'uppercase',
                color: 'var(--oc-accent-strong)',
              }}
            >
              Payments, without pause
            </span>
            <h1 className="oc-auth-headline">
              Your money.
              <br />
              <span>On your terms.</span>
            </h1>
            <p className="oc-auth-sub">
              Make payments nearby when connectivity fades, keep funds cleanly separated, and sync
              securely once you are back online.
            </p>
          </div>

          {/* Architectural Offline Wallet Preview Card */}
          <div className="oc-hero-card" style={{ padding: 20, gap: 14 }}>
            <div className="oc-hero-top-row">
              <span className="oc-hero-chip">
                <WifiOff size={12} />
                <span>Offline Wallet</span>
              </span>
              <span className="oc-badge oc-badge-success">
                <ShieldCheck size={11} />
                Ed25519
              </span>
            </div>
            <div>
              <div className="oc-hero-label">Reference Balance</div>
              <div
                className="oc-num"
                style={{
                  fontFamily: 'var(--oc-font-display)',
                  fontSize: '1.75rem',
                  fontWeight: 700,
                  color: '#ffffff',
                  letterSpacing: '-0.03em',
                  marginTop: 2,
                }}
              >
                ₹6,000.00
              </div>
            </div>
            <div className="oc-hero-submetrics">
              <div className="oc-hero-submetric" style={{ padding: '10px 12px' }}>
                <div className="oc-hero-submetric-label">Reserved Offline</div>
                <div className="oc-hero-submetric-val" style={{ fontSize: '0.96rem' }}>
                  ₹2,000.00
                </div>
              </div>
              <div className="oc-hero-submetric" style={{ padding: '10px 12px' }}>
                <div className="oc-hero-submetric-label">Transport</div>
                <div className="oc-hero-submetric-val" style={{ fontSize: '0.96rem' }}>
                  QR · SMS
                </div>
              </div>
            </div>
          </div>
        </section>

        {/* Right Authentication Form Panel */}
        <section className="oc-auth-panel">
          <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 12 }}>
            <div>
              <div
                style={{
                  fontSize: '0.7rem',
                  fontWeight: 700,
                  letterSpacing: '0.09em',
                  textTransform: 'uppercase',
                  color: 'var(--oc-text-subtle)',
                  marginBottom: 4,
                }}
              >
                Your Wallet
              </div>
              <h2
                style={{
                  margin: 0,
                  fontSize: '1.65rem',
                  fontWeight: 700,
                  letterSpacing: '-0.03em',
                }}
              >
                {mode === 'login' ? 'Welcome back' : 'Create your account'}
              </h2>
              <p style={{ margin: '4px 0 0', fontSize: '0.84rem', color: 'var(--oc-text-muted)' }}>
                {mode === 'login'
                  ? 'Sign in to pick up right where you left off.'
                  : 'Set up your resilient OfflineCash digital wallet.'}
              </p>
            </div>
            <button
              type="button"
              className="oc-topbar-icon-btn"
              onClick={cycleTheme}
              aria-label={`Switch to ${resolvedTheme === 'dark' ? 'light' : 'dark'} theme`}
              title="Toggle theme"
            >
              {resolvedTheme === 'dark' ? <Sun size={15} /> : <Moon size={15} />}
            </button>
          </div>

          <div className="oc-segmented" role="tablist" aria-label="Authentication mode">
            <button
              type="button"
              className={`oc-segmented-btn ${mode === 'login' ? 'active' : ''}`}
              onClick={() => {
                setMode('login');
                setError(null);
              }}
            >
              <LogIn size={15} />
              <span>Sign In</span>
            </button>
            <button
              type="button"
              className={`oc-segmented-btn ${mode === 'register' ? 'active' : ''}`}
              onClick={() => {
                setMode('register');
                setError(null);
              }}
            >
              <UserPlus size={15} />
              <span>Create Account</span>
            </button>
          </div>

          <form className="oc-form" onSubmit={(e) => void handleSubmit(e)}>
            {mode === 'register' && (
              <>
                <div className="oc-field">
                  <label className="oc-label" htmlFor="auth-fullname">
                    Full Name
                  </label>
                  <input
                    id="auth-fullname"
                    className="oc-input"
                    type="text"
                    minLength={2}
                    placeholder="Aditi Sharma"
                    value={fullName}
                    onChange={(e) => setFullName(e.target.value)}
                    required
                  />
                </div>

                <div className="oc-two-col" style={{ gap: 12 }}>
                  <div className="oc-field">
                    <label className="oc-label" htmlFor="auth-phone">
                      Phone (Optional)
                    </label>
                    <input
                      id="auth-phone"
                      className="oc-input"
                      type="tel"
                      placeholder="+919876543210"
                      value={phone}
                      onChange={(e) => setPhone(e.target.value)}
                    />
                  </div>

                  <div className="oc-field">
                    <label className="oc-label" htmlFor="auth-role">
                      Account Type
                    </label>
                    <select
                      id="auth-role"
                      className="oc-select"
                      value={role}
                      onChange={(e) => setRole(e.target.value as 'USER' | 'MERCHANT')}
                    >
                      <option value="USER">Personal User</option>
                      <option value="MERCHANT">Merchant</option>
                    </select>
                  </div>
                </div>
              </>
            )}

            <div className="oc-field">
              <label className="oc-label" htmlFor="auth-email">
                Email Address
              </label>
              <input
                id="auth-email"
                className="oc-input"
                type="email"
                placeholder="you@example.com"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                required
              />
            </div>

            <div className="oc-field">
              <label className="oc-label" htmlFor="auth-password">
                Password (min 8 chars)
              </label>
              <input
                id="auth-password"
                className="oc-input"
                type="password"
                minLength={mode === 'register' ? 8 : 1}
                placeholder="••••••••"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                required
              />
            </div>

            {error && (
              <div className="oc-banner oc-banner-danger" role="alert">
                {error}
              </div>
            )}

            <button
              type="submit"
              className="oc-btn oc-btn-primary"
              style={{ width: '100%', marginTop: 2 }}
              disabled={busyAction === 'auth'}
            >
              {busyAction === 'auth'
                ? 'Authenticating...'
                : mode === 'login'
                  ? 'Sign In to OfflineCash'
                  : 'Register & Create Wallet'}
            </button>
          </form>

          <div className="oc-banner oc-banner-info" style={{ fontSize: '0.78rem' }}>
            <Lock size={15} style={{ flexShrink: 0, marginTop: 2 }} />
            <span>
              Private signing keys are generated and encrypted strictly inside the local device
              wallet agent—never stored in browser storage or sent to the backend.
            </span>
          </div>

          <button
            type="button"
            className="oc-btn oc-btn-ghost oc-btn-sm"
            style={{ alignSelf: 'flex-start' }}
            onClick={() => setShowLanding(true)}
          >
            <ArrowLeft size={14} />
            <span>Learn how OfflineCash works</span>
          </button>
        </section>
      </div>
    </div>
  );
}
