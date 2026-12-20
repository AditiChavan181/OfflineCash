import { useState, type FormEvent } from 'react';
import { Clock, Landmark, PlusCircle, RefreshCw, ShieldCheck, Wallet } from 'lucide-react';
import { EmptyState } from '../components/common/EmptyState';
import { StatusBadge } from '../components/common/StatusBadge';
import { TransactionListItem } from '../components/transactions/TransactionListItem';
import { useWallet } from '../state/WalletContext';
import { AllowanceStatus, TransactionDirection } from '../types';
import { formatDateTime } from '../utils/format';
import { addDecimals, formatCurrency, fromMinorUnits, toMinorUnits } from '../utils/money';

interface PendingAllowanceRequest {
  key: string;
  maxTotalMinor: number;
  maxTxMinor: number;
}

function readPendingAllowance(walletId: string): PendingAllowanceRequest | null {
  try {
    const raw = sessionStorage.getItem(`offlinecash.pendingAllowance.${walletId}`);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as Partial<PendingAllowanceRequest>;
    if (
      typeof parsed.key === 'string' &&
      Number.isSafeInteger(parsed.maxTotalMinor) &&
      Number.isSafeInteger(parsed.maxTxMinor)
    ) {
      return {
        key: parsed.key,
        maxTotalMinor: parsed.maxTotalMinor!,
        maxTxMinor: parsed.maxTxMinor!,
      };
    }
    return null;
  } catch {
    return null;
  }
}

export function OfflineWalletPage() {
  const {
    wallet,
    walletId,
    isHttpMode,
    backendBalance,
    bankAccounts,
    allowances,
    pendingTransactions,
    isEffectivelyOnline,
    backendAvailable,
    service,
    addSimulatedAllowance,
    reserveAuthorisedAllowance,
    syncAllowances,
    linkAndDepositBank,
    depositToBankAccount,
    openTransactionDetail,
    busyAction,
  } = useWallet();

  const [allowanceFeedback, setAllowanceFeedback] = useState<string | null>(null);
  const [allowanceError, setAllowanceError] = useState<string | null>(null);
  const [savedPendingReserve] = useState(() => readPendingAllowance(walletId));
  const [reserveTotalInput, setReserveTotalInput] = useState(
    () => savedPendingReserve ? fromMinorUnits(savedPendingReserve.maxTotalMinor) : '500.00'
  );
  const [reservePerTxInput, setReservePerTxInput] = useState(
    () => savedPendingReserve ? fromMinorUnits(savedPendingReserve.maxTxMinor) : '250.00'
  );
  const [pendingReserveKey, setPendingReserveKey] = useState<string | null>(
    () => savedPendingReserve?.key ?? null
  );
  const [depositInput, setDepositInput] = useState('1000.00');

  if (!wallet) return null;

  const activeAllowances = allowances.filter((a) => a.status === AllowanceStatus.ACTIVE);
  let remainingAllowanceTotal = '0.00';
  for (const allowance of activeAllowances) {
    remainingAllowanceTotal = addDecimals(remainingAllowanceTotal, allowance.remaining_amount);
  }

  const provisionalIncoming = pendingTransactions.filter(
    (tx) => tx.direction === TransactionDirection.INCOMING
  );
  const pendingOutgoing = pendingTransactions.filter(
    (tx) => tx.direction === TransactionDirection.OUTGOING
  );

  const handleGrantSimulated = async () => {
    setAllowanceFeedback(null);
    setAllowanceError(null);
    const created = await addSimulatedAllowance('500.00');
    setAllowanceFeedback(
      `Added simulated allowance ${created.allowance_id} (${formatCurrency(created.authorised_amount, created.currency)}).`
    );
  };

  const handleReserveBackendAllowance = async (e: FormEvent) => {
    e.preventDefault();
    setAllowanceFeedback(null);
    setAllowanceError(null);
    try {
      const totalMinor = toMinorUnits(reserveTotalInput);
      const perTxMinor = toMinorUnits(reservePerTxInput);
      if (totalMinor <= 0 || perTxMinor <= 0) {
        setAllowanceError('Allowance amounts must be positive.');
        return;
      }
      if (perTxMinor > totalMinor) {
        setAllowanceError('Per-transaction cap cannot exceed total allowance.');
        return;
      }
      const rememberedKey = pendingReserveKey ?? readPendingAllowance(walletId)?.key ?? null;
      const stableKey =
        rememberedKey ??
        `allow-${typeof crypto !== 'undefined' && crypto.randomUUID ? crypto.randomUUID() : Date.now().toString(36)}`;
      setPendingReserveKey(stableKey);
      try {
        sessionStorage.setItem(
          `offlinecash.pendingAllowance.${walletId}`,
          JSON.stringify({ key: stableKey, maxTotalMinor: totalMinor, maxTxMinor: perTxMinor })
        );
      } catch {
        // Continue with the stable in-memory key if storage is unavailable.
      }
      const created = await reserveAuthorisedAllowance(totalMinor, perTxMinor, 86400, stableKey);
      setPendingReserveKey(null);
      try {
        sessionStorage.removeItem(`offlinecash.pendingAllowance.${walletId}`);
      } catch {
        // Ignore storage errors after the backend confirms the reservation.
      }
      setAllowanceFeedback(
        `Reserved cryptographic allowance ${created.allowance_id} (${formatCurrency(created.authorised_amount, created.currency)}).`
      );
    } catch (err) {
      setAllowanceError(err instanceof Error ? err.message : 'Allowance reservation failed.');
    }
  };

  const handleBankDeposit = async (e: FormEvent) => {
    e.preventDefault();
    setAllowanceFeedback(null);
    setAllowanceError(null);
    try {
      const minor = toMinorUnits(depositInput);
      if (minor <= 0) {
        setAllowanceError('Deposit amount must be positive.');
        return;
      }
      if (bankAccounts.length === 0) {
        await linkAndDepositBank({
          bank_name: 'Sandbox National Bank',
          account_number_last4: '4321',
          routing_code: 'SBIN0001',
          amount_minor: minor,
        });
      } else {
        await depositToBankAccount(bankAccounts[0]!.id, minor);
      }
      setAllowanceFeedback(
        `Deposited ${formatCurrency(fromMinorUnits(minor), wallet.currency)} from sandbox bank into backend wallet.`
      );
    } catch (err) {
      setAllowanceError(err instanceof Error ? err.message : 'Bank deposit failed.');
    }
  };

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
      {/* Offline Status & Separated Balances */}
      <section className="oc-card">
        <div className="oc-card-header">
          <h2 className="oc-card-title">
            <Wallet size={18} color="var(--oc-purple-700)" />
            Offline Balance &amp; Allowance Breakdown
          </h2>
          <span
            className={`oc-pill ${isEffectivelyOnline ? 'oc-pill-online' : 'oc-pill-offline'}`}
          >
            {isEffectivelyOnline ? 'Online Ready' : 'Operating Offline'}
          </span>
        </div>

        <div className="oc-stat-grid">
          <div className="oc-stat-tile">
            <div className="oc-stat-label">Main Wallet Balance</div>
            <div className="oc-stat-value">
              {backendBalance
                ? formatCurrency(
                    fromMinorUnits(backendBalance.ledger_balance_minor),
                    backendBalance.currency
                  )
                : 'Unavailable'}
            </div>
            <div className="oc-stat-label">Authoritative backend funds, including offline reserves</div>
          </div>
          <div className="oc-stat-tile">
            <div className="oc-stat-label">Available Offline Balance</div>
            <div className="oc-stat-value">
              {formatCurrency(wallet.available_offline_balance, wallet.currency)}
            </div>
          </div>
          <div className="oc-stat-tile">
            <div className="oc-stat-label">Authorised Allowance (Total)</div>
            <div className="oc-stat-value">
              {formatCurrency(wallet.authorised_offline_allowance, wallet.currency)}
            </div>
          </div>
          <div className="oc-stat-tile">
            <div className="oc-stat-label">Remaining Active Allowance</div>
            <div className="oc-stat-value">
              {formatCurrency(remainingAllowanceTotal, wallet.currency)}
            </div>
          </div>
          <div className="oc-stat-tile">
            <div className="oc-stat-label">Pending Outgoing</div>
            <div className="oc-stat-value">
              {formatCurrency(wallet.total_outgoing_pending, wallet.currency)}
            </div>
          </div>
          <div className="oc-stat-tile">
            <div className="oc-stat-label">Provisional Incoming (Unspendable)</div>
            <div className="oc-stat-value">
              {formatCurrency(wallet.total_incoming_provisional, wallet.currency)}
            </div>
          </div>
          <div className="oc-stat-tile">
            <div className="oc-stat-label">Settled Net (In / Out)</div>
            <div style={{ fontWeight: 700, fontSize: '0.9rem' }}>
              +{formatCurrency(wallet.settled_incoming_total, wallet.currency)} / -
              {formatCurrency(wallet.settled_outgoing_total, wallet.currency)}
            </div>
          </div>
        </div>
      </section>

      {/* Bank Deposit & Cryptographic Allowance Reservation (HTTP Mode) */}
      {isHttpMode && (
        <div className="oc-two-col">
          <section className="oc-card">
            <div className="oc-card-header">
              <h2 className="oc-card-title">
                <Landmark size={18} color="var(--oc-purple-700)" />
                Backend Funding (Mock Bank Sandbox)
              </h2>
              {backendBalance && (
                <span className="oc-badge oc-badge-info">
                  Available: {formatCurrency(fromMinorUnits(backendBalance.available_minor), backendBalance.currency)}
                </span>
              )}
            </div>
            <form className="oc-form" onSubmit={(e) => void handleBankDeposit(e)}>
              <div className="oc-field">
                <label className="oc-label" htmlFor="bank-deposit-amt">
                  Deposit Amount ({wallet.currency})
                </label>
                <input
                  id="bank-deposit-amt"
                  className="oc-input"
                  type="text"
                  inputMode="decimal"
                  value={depositInput}
                  onChange={(e) => setDepositInput(e.target.value)}
                />
              </div>
              <button
                type="submit"
                className="oc-btn oc-btn-secondary"
                disabled={!isEffectivelyOnline || !backendAvailable || busyAction !== null}
              >
                <Landmark size={16} />
                <span>
                  {busyAction === 'bankDeposit'
                    ? 'Depositing...'
                    : bankAccounts.length === 0
                      ? 'Link Sandbox Bank & Deposit'
                      : 'Deposit from Linked Bank'}
                </span>
              </button>
            </form>
          </section>

          <section className="oc-card">
            <div className="oc-card-header">
              <h2 className="oc-card-title">
                <ShieldCheck size={18} color="var(--oc-purple-700)" />
                Reserve Authorised Offline Allowance
              </h2>
            </div>
            <form className="oc-form" onSubmit={(e) => void handleReserveBackendAllowance(e)}>
              <div className="oc-two-col">
                <div className="oc-field">
                  <label className="oc-label" htmlFor="reserve-total">
                    Total Allowance ({wallet.currency})
                  </label>
                  <input
                    id="reserve-total"
                    className="oc-input"
                    type="text"
                    inputMode="decimal"
                    value={reserveTotalInput}
                    onChange={(e) => {
                      setReserveTotalInput(e.target.value);
                      setPendingReserveKey(null);
                      try {
                        sessionStorage.removeItem(`offlinecash.pendingAllowance.${walletId}`);
                      } catch {
                        // Ignore storage errors.
                      }
                    }}
                  />
                </div>
                <div className="oc-field">
                  <label className="oc-label" htmlFor="reserve-per-tx">
                    Max Per Transaction ({wallet.currency})
                  </label>
                  <input
                    id="reserve-per-tx"
                    className="oc-input"
                    type="text"
                    inputMode="decimal"
                    value={reservePerTxInput}
                    onChange={(e) => {
                      setReservePerTxInput(e.target.value);
                      setPendingReserveKey(null);
                      try {
                        sessionStorage.removeItem(`offlinecash.pendingAllowance.${walletId}`);
                      } catch {
                        // Ignore storage errors.
                      }
                    }}
                  />
                </div>
              </div>
              <button
                type="submit"
                className="oc-btn oc-btn-primary"
                disabled={!isEffectivelyOnline || !backendAvailable || busyAction !== null}
              >
                <ShieldCheck size={16} />
                <span>
                  {busyAction === 'reserveAllowance'
                    ? 'Issuing Signed Certificate...'
                    : 'Reserve & Sign Allowance'}
                </span>
              </button>
            </form>
          </section>
        </div>
      )}

      {/* Authorised Allowances */}
      <section className="oc-card">
        <div className="oc-card-header">
          <h2 className="oc-card-title">
            <ShieldCheck size={18} color="var(--oc-purple-700)" />
            Offline Allowances ({allowances.length})
          </h2>
          {service.mode === 'mock' ? (
            <button
              type="button"
              className="oc-btn oc-btn-secondary oc-btn-sm"
              disabled={busyAction !== null}
              onClick={() => void handleGrantSimulated()}
            >
              <PlusCircle size={15} />
              <span>+₹500 Simulated Allowance</span>
            </button>
          ) : (
            <button
              type="button"
              className="oc-btn oc-btn-secondary oc-btn-sm"
              disabled={!isEffectivelyOnline || !backendAvailable || busyAction !== null}
              onClick={() => void syncAllowances().catch(() => {})}
            >
              <RefreshCw size={15} />
              <span>Pull Backend Allowances</span>
            </button>
          )}
        </div>

        {allowanceFeedback && (
          <div className="oc-banner oc-banner-success" style={{ marginBottom: 12 }}>
            {allowanceFeedback}
          </div>
        )}
        {allowanceError && (
          <div className="oc-banner oc-banner-danger" role="alert" style={{ marginBottom: 12 }}>
            {allowanceError}
          </div>
        )}

        {allowances.length === 0 ? (
          <EmptyState
            icon={<ShieldCheck size={22} />}
            title="No offline allowances"
            description="Request an authorised offline allowance when online before spending offline."
          />
        ) : (
          <div className="oc-tx-list">
            {allowances.map((a) => (
              <div
                key={a.allowance_id}
                style={{
                  border: '1px solid var(--oc-border)',
                  borderRadius: 14,
                  padding: 14,
                  display: 'flex',
                  justifyContent: 'space-between',
                  alignItems: 'center',
                  gap: 12,
                  flexWrap: 'wrap',
                }}
              >
                <div>
                  <div className="oc-row-wrap" style={{ gap: 8 }}>
                    <strong>{a.allowance_id}</strong>
                    <StatusBadge status={a.status} />
                    {a.is_simulated && <span className="oc-badge oc-badge-purple">Simulated</span>}
                  </div>
                  <div style={{ fontSize: '0.78rem', color: 'var(--oc-text-muted)', marginTop: 4 }}>
                    Issued: {formatDateTime(a.issued_at)} · Expires:{' '}
                    {a.expires_at ? formatDateTime(a.expires_at) : 'No expiry'}
                  </div>
                </div>

                <div style={{ textAlign: 'right' }}>
                  <div style={{ fontWeight: 800, color: 'var(--oc-purple-900)' }}>
                    {formatCurrency(a.remaining_amount, a.currency)} left
                  </div>
                  <div style={{ fontSize: '0.76rem', color: 'var(--oc-text-muted)' }}>
                    of {formatCurrency(a.authorised_amount, a.currency)}
                  </div>
                </div>
              </div>
            ))}
          </div>
        )}
      </section>

      {/* Pending Outgoing & Provisional Incoming */}
      <div className="oc-two-col">
        <section className="oc-card">
          <div className="oc-card-header">
            <h2 className="oc-card-title">
              <Clock size={18} color="var(--oc-purple-700)" />
              Pending Outgoing ({pendingOutgoing.length})
            </h2>
          </div>
          {pendingOutgoing.length === 0 ? (
            <div style={{ fontSize: '0.85rem', color: 'var(--oc-text-muted)' }}>
              No pending outgoing offline transactions.
            </div>
          ) : (
            <div className="oc-tx-list">
              {pendingOutgoing.map((tx) => (
                <TransactionListItem
                  key={tx.transaction_id}
                  tx={tx}
                  onSelect={openTransactionDetail}
                />
              ))}
            </div>
          )}
        </section>

        <section className="oc-card">
          <div className="oc-card-header">
            <h2 className="oc-card-title">
              <Clock size={18} color="var(--oc-warning)" />
              Provisional Incoming ({provisionalIncoming.length})
            </h2>
          </div>
          {provisionalIncoming.length === 0 ? (
            <div style={{ fontSize: '0.85rem', color: 'var(--oc-text-muted)' }}>
              No provisional incoming receipts awaiting settlement.
            </div>
          ) : (
            <div className="oc-tx-list">
              {provisionalIncoming.map((tx) => (
                <TransactionListItem
                  key={tx.transaction_id}
                  tx={tx}
                  onSelect={openTransactionDetail}
                />
              ))}
            </div>
          )}
        </section>
      </div>
    </div>
  );
}
