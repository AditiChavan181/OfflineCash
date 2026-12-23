import { useMemo } from 'react';
import {
  ArrowDownLeft,
  ArrowUpRight,
  BarChart3,
  Clock,
  Layers,
  ShieldCheck,
} from 'lucide-react';
import { EmptyState } from '../components/common/EmptyState';
import { useWallet } from '../state/WalletContext';
import { TransactionDirection, TransactionStatus, TransportChannel } from '../types';
import { formatTransportLabel } from '../utils/format';
import { formatCurrency, fromMinorUnits, toMinorUnits } from '../utils/money';

export function AnalyticsPage() {
  const { wallet, transactions, backendHistory, navigate } = useWallet();

  const stats = useMemo(() => {
    let incomingMinor = 0;
    let outgoingMinor = 0;
    let settledCount = 0;
    let provisionalCount = 0;
    let pendingOutCount = 0;
    let flaggedCount = 0;

    const byChannel = new Map<TransportChannel, { count: number; minor: number }>();
    const byDay = new Map<string, { label: string; inMinor: number; outMinor: number }>();

    for (const tx of transactions) {
      const m = Math.max(0, toMinorUnits(tx.amount));
      const isIn = tx.direction === TransactionDirection.INCOMING;
      if (tx.status !== TransactionStatus.REJECTED && tx.status !== TransactionStatus.EXPIRED) {
        if (isIn) incomingMinor += m;
        else outgoingMinor += m;
      }

      if (tx.status === TransactionStatus.SETTLED) settledCount += 1;
      else if (
        tx.status === TransactionStatus.PROVISIONAL ||
        tx.status === TransactionStatus.OFFLINE_ACCEPTED
      ) {
        provisionalCount += 1;
      } else if (
        tx.status === TransactionStatus.REJECTED ||
        tx.status === TransactionStatus.DISPUTED ||
        tx.status === TransactionStatus.EXPIRED
      ) {
        flaggedCount += 1;
      } else {
        pendingOutCount += 1;
      }

      const existingCh = byChannel.get(tx.transport_channel) ?? { count: 0, minor: 0 };
      byChannel.set(tx.transport_channel, {
        count: existingCh.count + 1,
        minor: existingCh.minor + m,
      });

      const d = new Date(tx.created_at);
      if (!Number.isNaN(d.getTime())) {
        const key = `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
        const label = new Intl.DateTimeFormat('en-IN', { day: '2-digit', month: 'short' }).format(d);
        const dayEntry = byDay.get(key) ?? { label, inMinor: 0, outMinor: 0 };
        if (isIn) dayEntry.inMinor += m;
        else dayEntry.outMinor += m;
        byDay.set(key, dayEntry);
      }
    }

    const totalCount = Math.max(1, transactions.length);
    const channelRows = Array.from(byChannel.entries())
      .map(([channel, data]) => ({
        channel,
        ...data,
        pct: Math.round((data.count / totalCount) * 100),
      }))
      .sort((a, b) => b.count - a.count);

    const dayRows = Array.from(byDay.entries())
      .sort((a, b) => a[0].localeCompare(b[0]))
      .slice(-7)
      .map(([, val]) => val);

    const maxDayVal = Math.max(
      1,
      ...dayRows.map((d) => Math.max(d.inMinor, d.outMinor))
    );

    const netMinor = incomingMinor - outgoingMinor;

    return {
      incomingMinor,
      outgoingMinor,
      netMinor,
      settledCount,
      provisionalCount,
      pendingOutCount,
      flaggedCount,
      channelRows,
      dayRows,
      maxDayVal,
    };
  }, [transactions]);

  if (!wallet) return null;

  const totalStatus = Math.max(
    1,
    stats.settledCount + stats.provisionalCount + stats.pendingOutCount + stats.flaggedCount
  );

  // Clean SVG Donut ring math
  const radius = 52;
  const circumference = 2 * Math.PI * radius;
  const settledLen = (stats.settledCount / totalStatus) * circumference;
  const provLen = (stats.provisionalCount / totalStatus) * circumference;
  const pendLen = (stats.pendingOutCount / totalStatus) * circumference;

  return (
    <div className="oc-stack">
      {/* KPI Summary Strip */}
      <div
        style={{
          display: 'grid',
          gridTemplateColumns: 'repeat(auto-fit, minmax(min(180px, 100%), 1fr))',
          gap: 12,
        }}
      >
        <div className="oc-card oc-stack" style={{ gap: 6 }}>
          <span className="oc-stat-label" style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}>
            <ArrowDownLeft size={14} color="var(--oc-success)" />
            Total Incoming
          </span>
          <div className="oc-stat-value" style={{ fontSize: '1.35rem', color: 'var(--oc-success)' }}>
            {formatCurrency(fromMinorUnits(stats.incomingMinor), wallet.currency)}
          </div>
          <span style={{ fontSize: '0.73rem', color: 'var(--oc-text-muted)' }}>
            Includes provisional receipts
          </span>
        </div>

        <div className="oc-card oc-stack" style={{ gap: 6 }}>
          <span className="oc-stat-label" style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}>
            <ArrowUpRight size={14} />
            Total Outgoing
          </span>
          <div className="oc-stat-value" style={{ fontSize: '1.35rem' }}>
            {formatCurrency(fromMinorUnits(stats.outgoingMinor), wallet.currency)}
          </div>
          <span style={{ fontSize: '0.73rem', color: 'var(--oc-text-muted)' }}>
            Signed &amp; settled vouchers
          </span>
        </div>

        <div className="oc-card oc-stack" style={{ gap: 6 }}>
          <span className="oc-stat-label" style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}>
            <ShieldCheck size={14} color="var(--oc-accent-strong)" />
            Settlement Rate
          </span>
          <div className="oc-stat-value" style={{ fontSize: '1.35rem' }}>
            {transactions.length > 0
              ? `${Math.round((stats.settledCount / transactions.length) * 100)}%`
              : '0%'}
          </div>
          <span style={{ fontSize: '0.73rem', color: 'var(--oc-text-muted)' }}>
            {stats.settledCount} of {transactions.length} local tx settled
          </span>
        </div>

        <div className="oc-card oc-stack" style={{ gap: 6 }}>
          <span className="oc-stat-label" style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}>
            <Layers size={14} color="var(--oc-accent-2-strong)" />
            Backend Entries
          </span>
          <div className="oc-stat-value" style={{ fontSize: '1.35rem' }}>
            {backendHistory.length}
          </div>
          <span style={{ fontSize: '0.73rem', color: 'var(--oc-text-muted)' }}>
            Authoritative ledger rows
          </span>
        </div>
      </div>

      {transactions.length === 0 ? (
        <section className="oc-card">
          <EmptyState
            icon={<BarChart3 size={22} />}
            title="No analytics data yet"
            description="Complete a few offline QR, SMS, or Bluetooth payments to visualize your spending rhythm and settlement breakdown."
            action={
              <button
                type="button"
                className="oc-btn oc-btn-primary oc-btn-sm"
                onClick={() => navigate('send')}
              >
                Send First Payment
              </button>
            }
          />
        </section>
      ) : (
        <>
          <div className="oc-dashboard-grid">
            {/* Activity Volume Bar Chart */}
            <section className="oc-card" aria-label="Payment flow chart">
              <div className="oc-card-header">
                <div>
                  <h2 className="oc-card-title">
                    <span className="oc-card-icon-chip mint">
                      <BarChart3 size={15} />
                    </span>
                    Recent Cash Flow
                  </h2>
                  <p className="oc-card-subtitle">Incoming vs outgoing offline volume by date</p>
                </div>
                <div className="oc-row-wrap" style={{ gap: 12, fontSize: '0.74rem', color: 'var(--oc-text-muted)' }}>
                  <span style={{ display: 'inline-flex', alignItems: 'center', gap: 5 }}>
                    <span style={{ width: 9, height: 9, borderRadius: 3, background: 'var(--oc-accent-strong)' }} />
                    Incoming
                  </span>
                  <span style={{ display: 'inline-flex', alignItems: 'center', gap: 5 }}>
                    <span style={{ width: 9, height: 9, borderRadius: 3, background: 'var(--oc-accent-2)' }} />
                    Outgoing
                  </span>
                </div>
              </div>

              <div
                style={{
                  display: 'flex',
                  alignItems: 'flex-end',
                  justifyContent: 'space-around',
                  gap: 12,
                  height: 210,
                  padding: '16px 8px 0',
                  borderBottom: '1px solid var(--oc-border)',
                }}
              >
                {stats.dayRows.map((day) => {
                  const inPct = Math.max(day.inMinor > 0 ? 8 : 0, Math.round((day.inMinor / stats.maxDayVal) * 100));
                  const outPct = Math.max(day.outMinor > 0 ? 8 : 0, Math.round((day.outMinor / stats.maxDayVal) * 100));
                  return (
                    <div
                      key={day.label}
                      style={{
                        flex: 1,
                        maxWidth: 68,
                        height: '100%',
                        display: 'flex',
                        flexDirection: 'column',
                        justifyContent: 'flex-end',
                        alignItems: 'center',
                        gap: 8,
                      }}
                    >
                      <div
                        style={{
                          width: '100%',
                          height: '85%',
                          display: 'flex',
                          alignItems: 'flex-end',
                          justifyContent: 'center',
                          gap: 5,
                        }}
                      >
                        <div
                          className="oc-chart-bar"
                          title={`Incoming: ${formatCurrency(fromMinorUnits(day.inMinor), wallet.currency)}`}
                          style={{
                            width: '40%',
                            height: `${inPct}%`,
                            borderRadius: '6px 6px 2px 2px',
                            background: 'var(--oc-accent-strong)',
                          }}
                        />
                        <div
                          className="oc-chart-bar"
                          title={`Outgoing: ${formatCurrency(fromMinorUnits(day.outMinor), wallet.currency)}`}
                          style={{
                            width: '40%',
                            height: `${outPct}%`,
                            borderRadius: '6px 6px 2px 2px',
                            background: 'var(--oc-accent-2)',
                          }}
                        />
                      </div>
                    </div>
                  );
                })}
              </div>
              <div
                style={{
                  display: 'flex',
                  justifyContent: 'space-around',
                  gap: 12,
                  padding: '8px 8px 0',
                }}
              >
                {stats.dayRows.map((day) => (
                  <span
                    key={day.label}
                    style={{
                      flex: 1,
                      maxWidth: 68,
                      textAlign: 'center',
                      fontSize: '0.71rem',
                      color: 'var(--oc-text-muted)',
                    }}
                  >
                    {day.label}
                  </span>
                ))}
              </div>
            </section>

            {/* Settlement Mix Donut */}
            <section className="oc-card" aria-label="Settlement breakdown">
              <div className="oc-card-header">
                <h2 className="oc-card-title">
                  <span className="oc-card-icon-chip amber">
                    <Clock size={15} />
                  </span>
                  Settlement Mix
                </h2>
              </div>

              <div style={{ display: 'flex', flexDirection: 'column', alignItems: 'center', gap: 18 }}>
                <svg width="144" height="144" viewBox="0 0 144 144" role="img" aria-label="Transaction settlement breakdown chart">
                  <circle
                    cx="72"
                    cy="72"
                    r={radius}
                    fill="none"
                    stroke="var(--oc-surface-2)"
                    strokeWidth="16"
                  />
                  {settledLen > 0 && (
                    <circle
                      cx="72"
                      cy="72"
                      r={radius}
                      fill="none"
                      stroke="var(--oc-accent-strong)"
                      strokeWidth="16"
                      strokeDasharray={`${settledLen} ${circumference}`}
                      transform="rotate(-90 72 72)"
                    />
                  )}
                  {provLen > 0 && (
                    <circle
                      cx="72"
                      cy="72"
                      r={radius}
                      fill="none"
                      stroke="var(--oc-accent-2-strong)"
                      strokeWidth="16"
                      strokeDasharray={`${provLen} ${circumference}`}
                      strokeDashoffset={-settledLen}
                      transform="rotate(-90 72 72)"
                    />
                  )}
                  {pendLen > 0 && (
                    <circle
                      cx="72"
                      cy="72"
                      r={radius}
                      fill="none"
                      stroke="var(--oc-text-subtle)"
                      strokeWidth="16"
                      strokeDasharray={`${pendLen} ${circumference}`}
                      strokeDashoffset={-(settledLen + provLen)}
                      transform="rotate(-90 72 72)"
                    />
                  )}
                  <text
                    x="72"
                    y="68"
                    textAnchor="middle"
                    fill="var(--oc-text)"
                    style={{ fontFamily: 'var(--oc-font-display)', fontSize: 22, fontWeight: 700 }}
                  >
                    {transactions.length}
                  </text>
                  <text
                    x="72"
                    y="86"
                    textAnchor="middle"
                    fill="var(--oc-text-muted)"
                    style={{ fontSize: 11 }}
                  >
                    total tx
                  </text>
                </svg>

                <div className="oc-stack" style={{ width: '100%', gap: 8, fontSize: '0.82rem' }}>
                  <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                    <span style={{ display: 'inline-flex', alignItems: 'center', gap: 8 }}>
                      <span style={{ width: 9, height: 9, borderRadius: '50%', background: 'var(--oc-accent-strong)' }} />
                      Settled on ledger
                    </span>
                    <strong className="oc-num">{stats.settledCount}</strong>
                  </div>
                  <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                    <span style={{ display: 'inline-flex', alignItems: 'center', gap: 8 }}>
                      <span style={{ width: 9, height: 9, borderRadius: '50%', background: 'var(--oc-accent-2-strong)' }} />
                      Provisional / Unsettled
                    </span>
                    <strong className="oc-num">{stats.provisionalCount}</strong>
                  </div>
                  <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                    <span style={{ display: 'inline-flex', alignItems: 'center', gap: 8 }}>
                      <span style={{ width: 9, height: 9, borderRadius: '50%', background: 'var(--oc-text-subtle)' }} />
                      Pending Outgoing
                    </span>
                    <strong className="oc-num">{stats.pendingOutCount}</strong>
                  </div>
                  {stats.flaggedCount > 0 && (
                    <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                      <span style={{ display: 'inline-flex', alignItems: 'center', gap: 8 }}>
                        <span style={{ width: 9, height: 9, borderRadius: '50%', background: 'var(--oc-danger)' }} />
                        Rejected / Expired
                      </span>
                      <strong className="oc-num">{stats.flaggedCount}</strong>
                    </div>
                  )}
                </div>
              </div>
            </section>
          </div>

          {/* Transport Channel Mix */}
          <section className="oc-card">
            <div className="oc-card-header">
              <h2 className="oc-card-title">Payment Channels</h2>
              <span className="oc-badge oc-badge-info">Offline Transports</span>
            </div>
            <div className="oc-stack" style={{ gap: 14 }}>
              {stats.channelRows.map((row) => (
                <div key={row.channel} className="oc-stack" style={{ gap: 6 }}>
                  <div
                    style={{
                      display: 'flex',
                      justifyContent: 'space-between',
                      alignItems: 'center',
                      fontSize: '0.85rem',
                    }}
                  >
                    <strong>{formatTransportLabel(row.channel)}</strong>
                    <span className="oc-num oc-muted">
                      {row.count} tx · {formatCurrency(fromMinorUnits(row.minor), wallet.currency)} ({row.pct}%)
                    </span>
                  </div>
                  <div className="oc-meter">
                    <div className="oc-meter-fill" style={{ width: `${row.pct}%` }} />
                  </div>
                </div>
              ))}
            </div>
          </section>
        </>
      )}
    </div>
  );
}
