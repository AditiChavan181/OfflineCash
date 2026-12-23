import { useEffect, useMemo, useRef, useState } from 'react';
import { AlertCircle, Bluetooth, Check, Copy, QrCode, ShieldAlert, X } from 'lucide-react';
import { EmptyState } from '../components/common/EmptyState';
import { QrCodeDisplay } from '../components/common/QrCodeDisplay';
import { StatusBadge } from '../components/common/StatusBadge';
import { useWallet } from '../state/WalletContext';
import {
  TransactionDirection,
  TransactionStatus,
  type IncomingTransactionResult,
} from '../types';
import {
  detectBluetoothSupport,
  discoverBluetoothDevice,
  receivePayloadOverBluetooth,
  type BluetoothCapabilityReport,
  type BluetoothConnectionStatus,
} from '../utils/bluetoothTransport';
import { formatDateTime } from '../utils/format';
import { formatCurrency, fromMinorUnits, toMinorUnits } from '../utils/money';

export function ReceiveMoneyPage() {
  const {
    wallet,
    transactions,
    ingestIncomingPayload,
    confirmIncoming,
    rejectIncoming,
    busyAction,
    navigate,
    openTransactionDetail,
  } = useWallet();

  const [requestedAmount, setRequestedAmount] = useState('');
  const [requestNote, setRequestNote] = useState('');
  const [copiedId, setCopiedId] = useState(false);

  const [bleCapability, setBleCapability] = useState<BluetoothCapabilityReport | null>(null);
  const [bleReceiveStatus, setBleReceiveStatus] = useState<BluetoothConnectionStatus>('idle');
  const [bleReceiveMessage, setBleReceiveMessage] = useState<string | null>(null);
  const [bleIngestResult, setBleIngestResult] = useState<IncomingTransactionResult | null>(null);
  const bleAbortRef = useRef<AbortController | null>(null);

  useEffect(() => {
    let active = true;
    void detectBluetoothSupport().then((report) => {
      if (active) {
        setBleCapability(report);
        if (!report.canActAsCentral) {
          setBleReceiveStatus('unsupported');
        }
      }
    });
    return () => {
      active = false;
      bleAbortRef.current?.abort();
    };
  }, []);

  const incomingItems = useMemo(
    () =>
      transactions.filter(
        (tx) =>
          tx.direction === TransactionDirection.INCOMING &&
          (tx.status === TransactionStatus.PROVISIONAL ||
            tx.status === TransactionStatus.OFFLINE_ACCEPTED)
      ),
    [transactions]
  );

  const qrAmountCheck = useMemo(() => {
    const trimmed = requestedAmount.trim();
    if (!trimmed) return { valid: true, normalized: undefined as string | undefined, error: null };
    try {
      const minor = toMinorUnits(trimmed);
      if (minor <= 0) {
        return { valid: false, normalized: undefined, error: 'Requested amount must be positive.' };
      }
      return { valid: true, normalized: fromMinorUnits(minor), error: null };
    } catch (err) {
      return {
        valid: false,
        normalized: undefined,
        error: err instanceof Error ? err.message : 'Invalid decimal amount.',
      };
    }
  }, [requestedAmount]);

  if (!wallet) return null;

  const handleReceiveViaBluetooth = async () => {
    setBleReceiveMessage(null);
    setBleIngestResult(null);
    const cap = await detectBluetoothSupport();
    setBleCapability(cap);
    if (!cap.canActAsCentral) {
      setBleReceiveStatus('unsupported');
      setBleReceiveMessage(cap.reason);
      return;
    }

    bleAbortRef.current?.abort();
    const controller = new AbortController();
    bleAbortRef.current = controller;
    setBleReceiveStatus('scanning');

    try {
      const device = await discoverBluetoothDevice({ signal: controller.signal });
      setBleReceiveStatus('connecting');
      const payload = await receivePayloadOverBluetooth({
        device,
        signal: controller.signal,
      });
      setBleReceiveStatus('transferring');
      const res = await ingestIncomingPayload(payload);
      setBleIngestResult(res);
      if (res.accepted) {
        setBleReceiveStatus('completed');
        setBleReceiveMessage(
          res.is_duplicate
            ? `Duplicate transaction ${res.transaction?.transaction_id ?? payload.transaction_id} ignored safely.`
            : `Verified and stored ${payload.transaction_id} as ${res.status} (not settled until online sync).`
        );
      } else {
        setBleReceiveStatus('failed');
        setBleReceiveMessage(res.reason ?? 'Incoming Bluetooth voucher was rejected.');
      }
    } catch (err) {
      if (err instanceof DOMException && (err.name === 'AbortError' || err.name === 'NotFoundError')) {
        setBleReceiveStatus('cancelled');
        setBleReceiveMessage('Bluetooth receive cancelled or no peer selected.');
      } else if (err instanceof Error && err.name === 'BluetoothTimeoutError') {
        setBleReceiveStatus('timeout');
        setBleReceiveMessage(err.message);
      } else {
        setBleReceiveStatus('failed');
        setBleReceiveMessage(
          err instanceof Error ? err.message : 'Bluetooth receive failed. Use QR Scanner fallback.'
        );
      }
    }
  };

  const qrPayload = JSON.stringify({
    type: 'OFFLINECASH_PAYMENT_REQUEST',
    wallet_id: wallet.wallet_id,
    currency: wallet.currency,
    ...(qrAmountCheck.normalized ? { amount: qrAmountCheck.normalized } : {}),
    ...(requestNote.trim() ? { description: requestNote.trim() } : {}),
  });

  return (
    <div className="oc-two-col">
      {/* Personal Wallet QR Card */}
      <section className="oc-card oc-card-mint">
        <div className="oc-card-header">
          <h2 className="oc-card-title">
            <span className="oc-card-icon-chip mint">
              <QrCode size={16} />
            </span>
            Your Receive QR
          </h2>
        </div>

        <div
          className="oc-subcard"
          style={{
            display: 'flex',
            justifyContent: 'space-between',
            alignItems: 'center',
            gap: 10,
            marginBottom: 14,
            padding: '12px 14px',
          }}
        >
          <div style={{ minWidth: 0 }}>
            <div style={{ fontSize: '0.72rem', color: 'var(--oc-text-muted)' }}>Personal Wallet ID</div>
            <div className="oc-mono" style={{ fontWeight: 700, fontSize: '0.88rem' }}>
              {wallet.wallet_id}
            </div>
          </div>
          <button
            type="button"
            className="oc-btn oc-btn-secondary oc-btn-sm"
            onClick={async () => {
              await navigator.clipboard?.writeText(wallet.wallet_id);
              setCopiedId(true);
            }}
          >
            <Copy size={14} />
            <span>{copiedId ? 'Copied' : 'Copy'}</span>
          </button>
        </div>

        <div className="oc-form" style={{ marginBottom: 16 }}>
          <div className="oc-field">
            <label className="oc-label" htmlFor="req-amount">
              Optional Request Amount ({wallet.currency})
            </label>
            <input
              id="req-amount"
              className="oc-input"
              type="text"
              inputMode="decimal"
              placeholder="Leave blank for any amount"
              value={requestedAmount}
              onChange={(e) => setRequestedAmount(e.target.value)}
            />
            {qrAmountCheck.error && <span className="oc-field-error">{qrAmountCheck.error}</span>}
          </div>

          <div className="oc-field">
            <label className="oc-label" htmlFor="req-note">
              Optional Note
            </label>
            <input
              id="req-note"
              className="oc-input"
              type="text"
              placeholder="e.g. Table 4 order"
              value={requestNote}
              onChange={(e) => setRequestNote(e.target.value)}
            />
          </div>
        </div>

        <div style={{ display: 'flex', flexDirection: 'column', alignItems: 'center', gap: 12 }}>
          <QrCodeDisplay
            value={qrPayload}
            size={210}
            caption={
              qrAmountCheck.normalized
                ? `Requesting ${formatCurrency(qrAmountCheck.normalized, wallet.currency)}`
                : 'Share this QR so payers can prefill your Wallet ID'
            }
          />
          <button
            type="button"
            className="oc-btn oc-btn-primary"
            style={{ width: '100%' }}
            onClick={() => navigate('scan')}
          >
            Scan / Import Incoming Payment Voucher
          </button>

          <div
            className="oc-subcard"
            style={{
              width: '100%',
              display: 'flex',
              flexDirection: 'column',
              gap: 9,
            }}
          >
            <div
              style={{
                display: 'flex',
                justifyContent: 'space-between',
                alignItems: 'center',
                gap: 8,
                flexWrap: 'wrap',
              }}
            >
              <span style={{ fontWeight: 700, display: 'flex', alignItems: 'center', gap: 7, color: 'var(--oc-navy-900)' }}>
                <Bluetooth size={16} color="var(--oc-periwinkle-600)" />
                Bluetooth Nearby Receive
              </span>
              <span
                className={`oc-pill ${
                  bleCapability?.canActAsCentral ? 'oc-pill-online' : 'oc-pill-offline'
                }`}
              >
                {bleCapability?.canActAsCentral
                  ? `Status: ${bleReceiveStatus}`
                  : 'Bluetooth Unsupported'}
              </span>
            </div>

            {!bleCapability?.canActAsCentral ? (
              <div style={{ fontSize: '0.8rem', color: 'var(--oc-text-muted)' }}>
                {bleCapability?.reason ??
                  'Web Bluetooth is unsupported in this browser. Ask the sender to show a QR code and use Scan / Import above.'}
              </div>
            ) : (
              <div className="oc-row-wrap">
                <button
                  type="button"
                  className="oc-btn oc-btn-secondary oc-btn-sm"
                  disabled={
                    busyAction !== null ||
                    bleReceiveStatus === 'scanning' ||
                    bleReceiveStatus === 'connecting' ||
                    bleReceiveStatus === 'transferring'
                  }
                  onClick={() => void handleReceiveViaBluetooth()}
                >
                  <Bluetooth size={14} />
                  <span>
                    {bleReceiveStatus === 'scanning'
                      ? 'Scanning Bluetooth...'
                      : bleReceiveStatus === 'connecting' || bleReceiveStatus === 'transferring'
                        ? 'Receiving Voucher...'
                        : 'Receive via Bluetooth'}
                  </span>
                </button>
                {(bleReceiveStatus === 'scanning' ||
                  bleReceiveStatus === 'connecting' ||
                  bleReceiveStatus === 'transferring') && (
                  <button
                    type="button"
                    className="oc-btn oc-btn-outline oc-btn-sm"
                    onClick={() => bleAbortRef.current?.abort()}
                  >
                    Cancel
                  </button>
                )}
              </div>
            )}

            {bleReceiveMessage && (
              <div
                className={`oc-banner ${
                  bleIngestResult?.accepted ? 'oc-banner-success' : 'oc-banner-warning'
                }`}
              >
                {bleReceiveMessage}
              </div>
            )}
          </div>
        </div>
      </section>

      {/* Incoming Provisional Receipts */}
      <section className="oc-card oc-card-sky">
        <div className="oc-card-header">
          <h2 className="oc-card-title">Incoming Provisional Payments</h2>
          <span className="oc-badge oc-badge-warning">
            {formatCurrency(wallet.total_incoming_provisional, wallet.currency)} Held
          </span>
        </div>

        <div className="oc-banner oc-banner-warning" style={{ marginBottom: 14 }}>
          <ShieldAlert size={18} style={{ flexShrink: 0, marginTop: 2 }} />
          <div>
            <strong>Not Spendable Offline:</strong> Incoming payments enter{' '}
            <code>PROVISIONAL</code> (or <code>OFFLINE_ACCEPTED</code> after your confirmation) and
            do <strong>not</strong> increase your spendable offline balance until verified and
            settled online.
          </div>
        </div>

        {incomingItems.length === 0 ? (
          <EmptyState
            icon={<AlertCircle size={22} />}
            title="No incoming provisional payments"
            description="Scan a sender's voucher QR in the QR Scanner to receive an offline payment."
          />
        ) : (
          <div className="oc-tx-list">
            {incomingItems.map((tx) => {
              const isProvisional = tx.status === TransactionStatus.PROVISIONAL;
              return (
                <div
                  key={tx.transaction_id}
                  className="oc-list-item-card"
                  style={{
                    flexDirection: 'column',
                    alignItems: 'stretch',
                    gap: 10,
                  }}
                >
                  <div
                    style={{
                      display: 'flex',
                      justifyContent: 'space-between',
                      alignItems: 'flex-start',
                      gap: 10,
                    }}
                  >
                    <div>
                      <div style={{ fontWeight: 700, color: 'var(--oc-navy-900)' }}>{tx.sender_wallet_id}</div>
                      <div style={{ fontSize: '0.76rem', color: 'var(--oc-text-muted)', marginTop: 2 }}>
                        {formatDateTime(tx.created_at)} · {tx.description ?? tx.transaction_id}
                      </div>
                    </div>
                    <div style={{ textAlign: 'right' }}>
                      <div
                        className="oc-num"
                        style={{
                          fontFamily: 'var(--oc-font-display)',
                          fontWeight: 800,
                          color: 'var(--oc-success)',
                        }}
                      >
                        +{formatCurrency(tx.amount, tx.currency)}
                      </div>
                      <StatusBadge status={tx.status} />
                    </div>
                  </div>

                  <div className="oc-row-wrap">
                    {isProvisional && (
                      <>
                        <button
                          type="button"
                          className="oc-btn oc-btn-primary oc-btn-sm"
                          disabled={busyAction !== null}
                          onClick={() => void confirmIncoming(tx.transaction_id)}
                        >
                          <Check size={14} />
                          Confirm
                        </button>
                        <button
                          type="button"
                          className="oc-btn oc-btn-danger oc-btn-sm"
                          disabled={busyAction !== null}
                          onClick={() =>
                            void rejectIncoming(tx.transaction_id, 'Rejected by receiver')
                          }
                        >
                          <X size={14} />
                          Reject
                        </button>
                      </>
                    )}
                    <button
                      type="button"
                      className="oc-btn oc-btn-outline oc-btn-sm"
                      onClick={() => openTransactionDetail(tx.transaction_id)}
                    >
                      Details
                    </button>
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </section>
    </div>
  );
}
