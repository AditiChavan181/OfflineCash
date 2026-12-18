import { useEffect, useState, type FormEvent } from 'react';
import {
  AlertTriangle,
  ArrowLeft,
  Bluetooth,
  CheckCircle2,
  Copy,
  MessageSquare,
  Nfc,
  QrCode,
  Send,
} from 'lucide-react';
import { QrCodeDisplay } from '../components/common/QrCodeDisplay';
import { StatusBadge } from '../components/common/StatusBadge';
import { useWallet } from '../state/WalletContext';
import {
  TransportChannel,
  type OutgoingTransactionResult,
  type OutgoingTransportEnvelope,
} from '../types';
import { formatTransportLabel } from '../utils/format';
import { compareDecimals, formatCurrency, fromMinorUnits, toMinorUnits } from '../utils/money';

type SendStep = 'form' | 'confirm' | 'result';

const CHANNELS: Array<{
  id: TransportChannel;
  label: string;
  icon: typeof QrCode;
  supportedInBrowser: boolean;
}> = [
  { id: TransportChannel.QR, label: 'QR Code', icon: QrCode, supportedInBrowser: true },
  { id: TransportChannel.SMS, label: 'Offline SMS', icon: MessageSquare, supportedInBrowser: true },
  { id: TransportChannel.BLUETOOTH, label: 'Bluetooth', icon: Bluetooth, supportedInBrowser: false },
  { id: TransportChannel.NFC, label: 'NFC Tap', icon: Nfc, supportedInBrowser: false },
];

export function SendMoneyPage() {
  const {
    wallet,
    sendPrefill,
    clearSendPrefill,
    sendPayment,
    prepareEnvelope,
    getSmsPayload,
    service,
    refreshAll,
    busyAction,
    navigate,
  } = useWallet();

  const [step, setStep] = useState<SendStep>('form');
  const [receiverWalletId, setReceiverWalletId] = useState(sendPrefill?.receiverWalletId ?? '');
  const [amountInput, setAmountInput] = useState(sendPrefill?.amount ?? '');
  const [description, setDescription] = useState(sendPrefill?.description ?? '');
  const [channel, setChannel] = useState<TransportChannel>(TransportChannel.QR);

  const [validationError, setValidationError] = useState<string | null>(null);
  const [submitError, setSubmitError] = useState<string | null>(null);
  const [txResult, setTxResult] = useState<OutgoingTransactionResult | null>(null);
  const [envelope, setEnvelope] = useState<OutgoingTransportEnvelope | null>(null);
  const [smsText, setSmsText] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);

  useEffect(() => {
    if (sendPrefill) {
      if (sendPrefill.receiverWalletId) setReceiverWalletId(sendPrefill.receiverWalletId);
      if (sendPrefill.amount) setAmountInput(sendPrefill.amount);
      if (sendPrefill.description) setDescription(sendPrefill.description);
      clearSendPrefill();
    }
  }, [sendPrefill, clearSendPrefill]);

  if (!wallet) return null;

  const validateAndProceed = (e: FormEvent) => {
    e.preventDefault();
    setValidationError(null);
    setSubmitError(null);

    const trimmedReceiver = receiverWalletId.trim();
    if (!trimmedReceiver) {
      setValidationError('Please enter a recipient wallet ID.');
      return;
    }
    if (trimmedReceiver === wallet.wallet_id) {
      setValidationError('Sender and recipient wallet IDs must be different.');
      return;
    }

    let normalizedAmount: string;
    try {
      const minor = toMinorUnits(amountInput);
      if (minor <= 0) {
        setValidationError('Amount must be greater than zero.');
        return;
      }
      normalizedAmount = fromMinorUnits(minor);
    } catch (err) {
      setValidationError(err instanceof Error ? err.message : 'Enter a valid amount (max 2 decimals).');
      return;
    }

    if (compareDecimals(normalizedAmount, wallet.available_offline_balance) > 0) {
      setValidationError(
        `Insufficient offline balance. Available: ${formatCurrency(wallet.available_offline_balance, wallet.currency)}.`
      );
      return;
    }

    setAmountInput(normalizedAmount);
    setStep('confirm');
  };

  const handleConfirmSend = async () => {
    setSubmitError(null);
    try {
      const result = await sendPayment({
        sender_wallet_id: wallet.wallet_id,
        receiver_wallet_id: receiverWalletId.trim(),
        amount: amountInput,
        currency: wallet.currency,
        description: description.trim() || null,
        transport_channel: channel,
      });
      const env = await prepareEnvelope(result.transaction.transaction_id, channel);
      if (channel === TransportChannel.SMS) {
        const sms = await getSmsPayload(result.transaction.transaction_id);
        setSmsText(sms);
      } else {
        setSmsText(null);
      }
      setTxResult(result);
      setEnvelope(env);
      setStep('result');
    } catch (err) {
      setSubmitError(err instanceof Error ? err.message : 'Failed to create offline transaction.');
    }
  };

  const handleConfirmDelivered = async (deliveredChannel: TransportChannel) => {
    if (!txResult) return;
    setSubmitError(null);
    try {
      const updatedTx = await service.recordDeliveryReceipt({
        transaction_id: txResult.transaction.transaction_id,
        channel: deliveredChannel,
        delivered: true,
        delivered_at: new Date().toISOString(),
        failure_reason: null,
      });
      setTxResult({ ...txResult, transaction: updatedTx });
      await refreshAll();
    } catch (err) {
      setSubmitError(err instanceof Error ? err.message : 'Could not record delivery receipt.');
    }
  };

  const handleReset = () => {
    setStep('form');
    setReceiverWalletId('');
    setAmountInput('');
    setDescription('');
    setTxResult(null);
    setEnvelope(null);
    setSmsText(null);
    setValidationError(null);
    setSubmitError(null);
    setCopied(false);
  };

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 16, maxWidth: 680, width: '100%' }}>
      {/* Balance strip */}
      <div
        className="oc-card"
        style={{
          background: 'linear-gradient(135deg, var(--oc-purple-700), var(--oc-purple-900))',
          color: '#ffffff',
          display: 'flex',
          justifyContent: 'space-between',
          alignItems: 'center',
          gap: 12,
          flexWrap: 'wrap',
        }}
      >
        <div>
          <div style={{ fontSize: '0.76rem', opacity: 0.85 }}>Available Offline Balance</div>
          <div style={{ fontSize: '1.45rem', fontWeight: 800 }}>
            {formatCurrency(wallet.available_offline_balance, wallet.currency)}
          </div>
        </div>
        <span className="oc-pill oc-pill-light">From: {wallet.wallet_id}</span>
      </div>

      {step === 'form' && (
        <section className="oc-card">
          <div className="oc-card-header">
            <h2 className="oc-card-title">
              <Send size={18} color="var(--oc-purple-700)" />
              New Offline Payment
            </h2>
          </div>

          <form className="oc-form" onSubmit={validateAndProceed} noValidate>
            <div className="oc-field">
              <label className="oc-label" htmlFor="send-recipient">
                Recipient Wallet ID
              </label>
              <input
                id="send-recipient"
                className="oc-input"
                type="text"
                placeholder="e.g. WALLET_CAFE_CORNER or wal-..."
                value={receiverWalletId}
                onChange={(e) => setReceiverWalletId(e.target.value)}
                required
              />
            </div>

            <div className="oc-field">
              <label className="oc-label" htmlFor="send-amount">
                Amount ({wallet.currency})
              </label>
              <input
                id="send-amount"
                className="oc-input"
                type="text"
                inputMode="decimal"
                placeholder="0.00"
                value={amountInput}
                onChange={(e) => setAmountInput(e.target.value)}
                required
              />
            </div>

            <div className="oc-field">
              <label className="oc-label" htmlFor="send-desc">
                Description (Optional)
              </label>
              <input
                id="send-desc"
                className="oc-input"
                type="text"
                maxLength={512}
                placeholder="Coffee, groceries, cab..."
                value={description}
                onChange={(e) => setDescription(e.target.value)}
              />
            </div>

            <div className="oc-field">
              <span className="oc-label">Offline Transport Channel</span>
              <div className="oc-channel-grid">
                {CHANNELS.map(({ id, label, icon: Icon, supportedInBrowser }) => (
                  <button
                    key={id}
                    type="button"
                    className={`oc-channel-card ${channel === id ? 'selected' : ''}`}
                    onClick={() => setChannel(id)}
                  >
                    <Icon size={20} color="var(--oc-purple-700)" />
                    <span>{label}</span>
                    <span style={{ fontSize: '0.68rem', color: 'var(--oc-text-muted)' }}>
                      {supportedInBrowser ? 'Ready in Web' : 'Native BLE/NFC required'}
                    </span>
                  </button>
                ))}
              </div>
            </div>

            {channel === TransportChannel.SMS && (
              <div className="oc-banner oc-banner-info">
                <MessageSquare size={17} style={{ flexShrink: 0, marginTop: 2 }} />
                <span>
                  <strong>Offline SMS Payload:</strong> Generates a compact{' '}
                  <code>OC1:&lt;base64url&gt;</code> signed voucher to send via your SMS app. SMS
                  delivery does <strong>not</strong> settle funds until synchronized online.
                </span>
              </div>
            )}

            {(channel === TransportChannel.BLUETOOTH || channel === TransportChannel.NFC) && (
              <div className="oc-banner oc-banner-warning">
                <AlertTriangle size={17} style={{ flexShrink: 0, marginTop: 2 }} />
                <span>
                  <strong>{formatTransportLabel(channel)} limitation in web browsers:</strong>{' '}
                  Standard browsers cannot act as Bluetooth GATT servers or host NFC card emulation.
                  You can still sign and export the envelope JSON for relay, or use QR / SMS.
                </span>
              </div>
            )}

            {validationError && (
              <div className="oc-banner oc-banner-danger" role="alert">
                {validationError}
              </div>
            )}

            <button type="submit" className="oc-btn oc-btn-primary">
              Review Payment
            </button>
          </form>
        </section>
      )}

      {step === 'confirm' && (
        <section className="oc-card">
          <div className="oc-card-header">
            <h2 className="oc-card-title">Confirm Offline Payment</h2>
            <button
              type="button"
              className="oc-btn oc-btn-outline oc-btn-sm"
              onClick={() => setStep('form')}
            >
              <ArrowLeft size={15} />
              Edit
            </button>
          </div>

          <div
            style={{
              background: 'var(--oc-purple-50)',
              border: '1px solid var(--oc-border)',
              borderRadius: 16,
              padding: 18,
              textAlign: 'center',
              marginBottom: 14,
            }}
          >
            <div style={{ fontSize: '0.8rem', color: 'var(--oc-text-muted)' }}>Paying</div>
            <div style={{ fontSize: '2rem', fontWeight: 800, color: 'var(--oc-purple-900)' }}>
              {formatCurrency(amountInput, wallet.currency)}
            </div>
            <div style={{ fontWeight: 600, marginTop: 4 }}>to {receiverWalletId.trim()}</div>
            <div style={{ fontSize: '0.8rem', color: 'var(--oc-text-muted)', marginTop: 4 }}>
              Channel: {formatTransportLabel(channel)}
              {description.trim() ? ` · "${description.trim()}"` : ''}
            </div>
          </div>

          <div className="oc-banner oc-banner-info" style={{ marginBottom: 14 }}>
            Confirming reserves this amount from your active offline allowance and creates a signed
            offline voucher. Final settlement occurs when synchronized with the backend.
          </div>

          {submitError && (
            <div className="oc-banner oc-banner-danger" role="alert" style={{ marginBottom: 14 }}>
              {submitError}
            </div>
          )}

          <div className="oc-row-wrap">
            <button
              type="button"
              className="oc-btn oc-btn-outline"
              onClick={() => setStep('form')}
              disabled={busyAction === 'send'}
            >
              Back
            </button>
            <button
              type="button"
              className="oc-btn oc-btn-primary"
              style={{ flex: 1 }}
              disabled={busyAction === 'send'}
              onClick={() => void handleConfirmSend()}
            >
              {busyAction === 'send' ? 'Signing Voucher...' : 'Confirm & Sign Payment'}
            </button>
          </div>
        </section>
      )}

      {step === 'result' && txResult && envelope && (
        <section className="oc-card">
          <div className="oc-card-header">
            <div className="oc-row-wrap">
              <CheckCircle2 size={22} color="var(--oc-success)" />
              <h2 className="oc-card-title">Offline Voucher Signed</h2>
            </div>
            <StatusBadge status={txResult.transaction.status} />
          </div>

          <div className="oc-stat-grid" style={{ marginBottom: 16 }}>
            <div className="oc-stat-tile">
              <div className="oc-stat-label">Amount Reserved</div>
              <div className="oc-stat-value">
                {formatCurrency(txResult.transaction.amount, txResult.transaction.currency)}
              </div>
            </div>
            <div className="oc-stat-tile">
              <div className="oc-stat-label">Recipient</div>
              <div style={{ fontWeight: 700, fontSize: '0.92rem' }}>
                {txResult.transaction.receiver_wallet_id}
              </div>
            </div>
            <div className="oc-stat-tile">
              <div className="oc-stat-label">Transaction ID</div>
              <div className="oc-mono">{txResult.transaction.transaction_id}</div>
            </div>
          </div>

          {channel === TransportChannel.QR && (
            <div
              style={{
                display: 'flex',
                flexDirection: 'column',
                alignItems: 'center',
                gap: 12,
                marginBottom: 16,
              }}
            >
              <QrCodeDisplay
                value={JSON.stringify(envelope)}
                size={220}
                caption="Ask the recipient to scan this voucher QR in OfflineCash"
              />
              <div className="oc-banner oc-banner-warning" style={{ width: '100%' }}>
                Displaying or scanning a QR voucher does <strong>not</strong> guarantee backend
                settlement. Settlement completes only after online synchronization.
              </div>
              {txResult.transaction.status === 'SIGNED' && (
                <button
                  type="button"
                  className="oc-btn oc-btn-secondary"
                  onClick={() => void handleConfirmDelivered(TransportChannel.QR)}
                >
                  Mark QR Handed Off to Recipient (DELIVERED)
                </button>
              )}
            </div>
          )}

          {channel === TransportChannel.SMS && smsText && (
            <div style={{ display: 'flex', flexDirection: 'column', gap: 12, marginBottom: 16 }}>
              <div className="oc-field">
                <label className="oc-label" htmlFor="sms-export">
                  Signed Offline SMS Payload (OC1 Format)
                </label>
                <textarea
                  id="sms-export"
                  className="oc-textarea"
                  readOnly
                  value={smsText}
                />
              </div>
              <div className="oc-banner oc-banner-warning">
                Copy and send this text over SMS to the recipient. SMS delivery does{' '}
                <strong>not</strong> settle the transaction until verified and synchronized online.
              </div>
              <div className="oc-row-wrap">
                <button
                  type="button"
                  className="oc-btn oc-btn-secondary"
                  onClick={async () => {
                    await navigator.clipboard?.writeText(smsText);
                    setCopied(true);
                  }}
                >
                  <Copy size={16} />
                  <span>{copied ? 'SMS Copied' : 'Copy SMS Payload'}</span>
                </button>
                {txResult.transaction.status === 'SIGNED' && (
                  <button
                    type="button"
                    className="oc-btn oc-btn-primary"
                    onClick={() => void handleConfirmDelivered(TransportChannel.SMS)}
                  >
                    Mark SMS Sent (DELIVERED)
                  </button>
                )}
              </div>
            </div>
          )}

          {(channel === TransportChannel.BLUETOOTH || channel === TransportChannel.NFC) && (
            <div className="oc-banner oc-banner-warning" style={{ marginBottom: 16 }}>
              <AlertTriangle size={18} style={{ flexShrink: 0, marginTop: 2 }} />
              <div>
                <strong>{formatTransportLabel(channel)} delivery not available in browser:</strong>{' '}
                Standard Web APIs cannot open a BLE GATT server or NFC card emulation endpoint.
                Transaction remains in <strong>{txResult.transaction.status}</strong> status. Copy
                the signed envelope JSON below for relay.
              </div>
            </div>
          )}

          {submitError && (
            <div className="oc-banner oc-banner-danger" role="alert" style={{ marginBottom: 12 }}>
              {submitError}
            </div>
          )}

          <div className="oc-row-wrap">
            <button
              type="button"
              className="oc-btn oc-btn-outline"
              onClick={async () => {
                await navigator.clipboard?.writeText(JSON.stringify(envelope, null, 2));
                setCopied(true);
              }}
            >
              <Copy size={16} />
              <span>{copied ? 'Envelope Copied' : 'Copy Envelope JSON'}</span>
            </button>
            <button type="button" className="oc-btn oc-btn-secondary" onClick={handleReset}>
              Send Another
            </button>
            <button
              type="button"
              className="oc-btn oc-btn-primary"
              onClick={() => navigate('history')}
            >
              View History
            </button>
          </div>
        </section>
      )}
    </div>
  );
}
