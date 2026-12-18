import { useState, type FormEvent } from 'react';
import { Lock, LogIn, UserPlus } from 'lucide-react';
import { useWallet } from '../state/WalletContext';

export function AuthPage() {
  const { login, register, busyAction } = useWallet();
  const [mode, setMode] = useState<'login' | 'register'>('login');
  const [email, setEmail] = useState('');
  const [fullName, setFullName] = useState('');
  const [phone, setPhone] = useState('');
  const [password, setPassword] = useState('');
  const [role, setRole] = useState<'USER' | 'MERCHANT'>('USER');
  const [error, setError] = useState<string | null>(null);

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
    <div
      style={{
        minHeight: '100vh',
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'center',
        padding: 20,
        background: 'var(--oc-bg)',
      }}
    >
      <div className="oc-card" style={{ maxWidth: 440, width: '100%' }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: 12, marginBottom: 18 }}>
          <img
            src="/icons/icon-192.svg"
            alt="OfflineCash"
            style={{ width: 42, height: 42, borderRadius: 12 }}
          />
          <div>
            <h1 style={{ margin: 0, fontSize: '1.25rem', fontWeight: 800, color: 'var(--oc-purple-900)' }}>
              OfflineCash
            </h1>
            <div style={{ fontSize: '0.82rem', color: 'var(--oc-text-muted)' }}>
              Offline-first Digital Payment System
            </div>
          </div>
        </div>

        <div className="oc-row-wrap" style={{ marginBottom: 16 }}>
          <button
            type="button"
            className={`oc-btn oc-btn-sm ${mode === 'login' ? 'oc-btn-primary' : 'oc-btn-outline'}`}
            style={{ flex: 1 }}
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
            className={`oc-btn oc-btn-sm ${mode === 'register' ? 'oc-btn-primary' : 'oc-btn-outline'}`}
            style={{ flex: 1 }}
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
            disabled={busyAction === 'auth'}
          >
            {busyAction === 'auth'
              ? 'Authenticating...'
              : mode === 'login'
                ? 'Sign In to OfflineCash'
                : 'Register & Create Wallet'}
          </button>
        </form>

        <div className="oc-banner oc-banner-info" style={{ marginTop: 14 }}>
          <Lock size={16} style={{ flexShrink: 0, marginTop: 2 }} />
          <span>
            Private signing keys are generated and encrypted strictly inside the local device wallet
            agent—never stored in browser storage or sent to the backend.
          </span>
        </div>
      </div>
    </div>
  );
}
