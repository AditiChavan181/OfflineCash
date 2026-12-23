import { useCallback, useEffect, useRef, useState, type FormEvent } from 'react';
import {
  AlertTriangle,
  ArrowLeft,
  Bluetooth,
  CheckCircle2,
  Copy,
  MessageSquare,
  Nfc,
  QrCode,
  RefreshCw,
  Send,
  XCircle,
} from 'lucide-react';
import { QrCodeDisplay } from '../components/common/QrCodeDisplay';
import { StatusBadge } from '../components/common/StatusBadge';
import { useWallet } from '../state/WalletContext';
import {
  TransportChannel,
  type OutgoingTransactionResult,
  type OutgoingTransportEnvelope,
} from '../types';
import {
  detectBluetoothSupport,
  discoverBluetoothDevice,
  sendEnvelopeOverBluetooth,
  type BluetoothCapabilityReport,
  type BluetoothConnectionStatus,
  type BluetoothDeviceLike,
  type BluetoothTransferProgress,
} from '../utils/bluetoothTransport';
import { formatTransportLabel } from '../utils/format';
import { compareDecimals, formatCurrency, fromMinorUnits, toMinorUnits } from '../utils/money';

type SendStep = 'form' | 'confirm' | 'result' | 'onlineResult';

const CHANNELS: Array<{
  id: TransportChannel;
  label: string;
  icon: typeof QrCode;
}> = [
  { id: TransportChannel.QR, label: 'QR Code', icon: QrCode },
  { id: TransportChannel.SMS, label: 'Offline SMS', icon: MessageSquare },
  { id: TransportChannel.BLUETOOTH, label: 'Bluetooth', icon: Bluetooth },
  { id: TransportChannel.NFC, label: 'NFC Tap', icon: Nfc },
];

export function SendMoneyPage() {
  const {
    wallet,
    transactions,
    sendPrefill,
    clearSendPrefill,
    sendPayment,
    prepareEnvelope,
    getSmsPayload,
    sendOnlineTransfer,
    backendBalance,
    isHttpMode,
    isEffectivelyOnline,
    backendAvailable,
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
  const [transferMode, setTransferMode] = useState<'offline' | 'online'>('offline');

  const [validationError, setValidationError] = useState<string | null>(null);
  const [submitError, setSubmitError] = useState<string | null>(null);
  const [txResult, setTxResult] = useState<OutgoingTransactionResult | null>(null);
  const [envelope, setEnvelope] = useState<OutgoingTransportEnvelope | null>(null);
  const [smsText, setSmsText] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);

  const [bleCapability, setBleCapability] = useState<BluetoothCapabilityReport | null>(null);
  const [selectedBleDevice, setSelectedBleDevice] = useState<BluetoothDeviceLike | null>(null);
  const [bleStatus, setBleStatus] = useState<BluetoothConnectionStatus>('idle');
  const [bleProgress, setBleProgress] = useState<BluetoothTransferProgress | null>(null);
  const [bleMessage, setBleMessage] = useState<string | null>(null);
  const [qrFallbackEnvelope, setQrFallbackEnvelope] = useState<OutgoingTransportEnvelope | null>(null);
  const bleAbortRef = useRef<AbortController | null>(null);
  const activeIdempotencyKeyRef = useRef<string | null>(null);

  useEffect(() => {
    let active = true;
    void detectBluetoothSupport().then((report) => {
      if (active) {
        setBleCapability(report);
        if (!report.canActAsCentral) {
          setBleStatus('unsupported');
        }
      }
    });
    return () => {
      active = false;
      bleAbortRef.current?.abort();
    };
  }, []);

  useEffect(() => {
    if (sendPrefill) {
      if (sendPrefill.receiverWalletId) setReceiverWalletId(sendPrefill.receiverWalletId);
      if (sendPrefill.amount) setAmountInput(sendPrefill.amount);
      if (sendPrefill.description) setDescription(sendPrefill.description);
      clearSendPrefill();
    }
  }, [sendPrefill, clearSendPrefill]);

  const resetActiveIdempotency = () => {
    activeIdempotencyKeyRef.current = null;
  };

  const handleScanBluetooth = useCallback(async () => {
    setBleMessage(null);
    setValidationError(null);
    const cap = await detectBluetoothSupport();
    setBleCapability(cap);
    if (!cap.canActAsCentral) {
      setBleStatus('unsupported');
      setBleMessage(cap.reason);
      return;
    }

    bleAbortRef.current?.abort();
    const controller = new AbortController();
    bleAbortRef.current = controller;
    setBleStatus('scanning');

    try {
      const device = await discoverBluetoothDevice({ signal: controller.signal });
      setSelectedBleDevice(device);
      setBleStatus('connected');
      setBleMessage(`Selected nearby device: ${device.name?.trim() || device.id}`);
    } catch (err) {
      if (err instanceof DOMException && (err.name === 'AbortError' || err.name === 'NotFoundError')) {
        setBleStatus('cancelled');
        setBleMessage('Bluetooth scan cancelled or no device chosen.');
      } else if (err instanceof Error && err.name === 'BluetoothTimeoutError') {
        setBleStatus('timeout');
        setBleMessage(err.message);
      } else {
        setBleStatus('failed');
        setBleMessage(err instanceof Error ? err.message : 'Unable to discover Bluetooth devices.');
      }
    }
  }, []);

  const executeBluetoothTransfer = useCallback(
    async (
      targetResult: OutgoingTransactionResult,
      targetEnvelope: OutgoingTransportEnvelope,
      targetDevice?: BluetoothDeviceLike | null
    ) => {
      const dev = targetDevice ?? selectedBleDevice;
      if (!dev) {
        setBleStatus('idle');
        setBleMessage(
          'Voucher signed locally (not settled). Scan and connect to a nearby Bluetooth receiver to send, or fall back to QR Code.'
        );
        return;
      }

      bleAbortRef.current?.abort();
      const controller = new AbortController();
      bleAbortRef.current = controller;
      setBleMessage(null);
      setBleProgress({
        status: 'connecting',
        sentChunks: 0,
        totalChunks: 1,
        percent: 0,
        deviceName: dev.name?.trim() || dev.id,
      });
      setBleStatus('connecting');

      const transferResult = await sendEnvelopeOverBluetooth({
        device: dev,
        envelope: targetEnvelope,
        signal: controller.signal,
        onProgress: (progress) => {
          setBleStatus(progress.status);
          setBleProgress(progress);
        },
      });

      setBleStatus(transferResult.status);
      if (transferResult.ok) {
        setBleMessage(
          `Transferred ${transferResult.framesSent}/${transferResult.totalFrames} frames to ${transferResult.deviceName}. Receipt remains provisional until online sync.`
        );
        try {
          const updatedTx = await service.recordDeliveryReceipt({
            transaction_id: targetResult.transaction.transaction_id,
            channel: TransportChannel.BLUETOOTH,
            delivered: true,
            delivered_at: new Date().toISOString(),
            failure_reason: null,
          });
          setTxResult({ ...targetResult, transaction: updatedTx });
          await refreshAll();
        } catch {
          // Signed voucher already saved locally even if receipt update fails
        }
      } else {
        setBleMessage(transferResult.error ?? 'Bluetooth transmission did not complete.');
      }
    },
    [refreshAll, selectedBleDevice, service]
  );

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

    if (transferMode === 'offline') {
      if (compareDecimals(normalizedAmount, wallet.available_offline_balance) > 0) {
        setValidationError(
          `Insufficient offline balance. Available: ${formatCurrency(wallet.available_offline_balance, wallet.currency)}.`
        );
        return;
      }
    } else if (backendBalance) {
      const minor = toMinorUnits(normalizedAmount);
      if (minor > backendBalance.available_minor) {
        setValidationError(
          `Insufficient authoritative balance. Available: ${formatCurrency(
            fromMinorUnits(backendBalance.available_minor),
            backendBalance.currency
          )}.`
        );
        return;
      }
    }

    setAmountInput(normalizedAmount);
    setStep('confirm');
  };

  const handleConfirmSend = async () => {
    setSubmitError(null);
    setQrFallbackEnvelope(null);
    try {
      if (transferMode === 'online') {
        if (!isHttpMode) {
          throw new Error('Online settlement requires HTTP mode and a reachable central backend.');
        }
        if (!isEffectivelyOnline || !backendAvailable) {
          throw new Error('Online settlement requires verified internet and backend connectivity.');
        }
        const minor = toMinorUnits(amountInput);
        await sendOnlineTransfer(receiverWalletId.trim(), minor, description.trim() || undefined);
        setStep('onlineResult');
        return;
      }

      const stableIdemp =
        activeIdempotencyKeyRef.current ??
        `idemp-send-${typeof crypto !== 'undefined' && crypto.randomUUID ? crypto.randomUUID() : Date.now().toString(36)}`;
      activeIdempotencyKeyRef.current = stableIdemp;

      const result = await sendPayment({
        sender_wallet_id: wallet.wallet_id,
        receiver_wallet_id: receiverWalletId.trim(),
        amount: amountInput,
        currency: wallet.currency,
        description: description.trim() || null,
        transport_channel: channel,
        idempotency_key: stableIdemp,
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
      activeIdempotencyKeyRef.current = null;

      if (channel === TransportChannel.BLUETOOTH) {
        await executeBluetoothTransfer(result, env, selectedBleDevice);
      }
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
    bleAbortRef.current?.abort();
    setStep('form');
    setTransferMode('offline');
    setReceiverWalletId('');
    setAmountInput('');
    setDescription('');
    setTxResult(null);
    setEnvelope(null);
    setSmsText(null);
    setQrFallbackEnvelope(null);
    setSelectedBleDevice(null);
    setBleProgress(null);
    setBleMessage(null);
    setBleStatus(bleCapability?.canActAsCentral ? 'idle' : 'unsupported');
    setValidationError(null);
    setSubmitError(null);
    setCopied(false);
    resetActiveIdempotency();
  };

  const handleActivateQrFallback = async () => {
    if (!txResult) return;
    setSubmitError(null);
    try {
      const qrEnv = await prepareEnvelope(txResult.transaction.transaction_id, TransportChannel.QR);
      setQrFallbackEnvelope(qrEnv);
    } catch (err) {
      setSubmitError(err instanceof Error ? err.message : 'Could not prepare QR fallback.');
    }
  };

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 16, maxWidth: 700, width: '100%' }}>
      {/* Balance strip */}
      <div className="oc-balance-strip">
        <div>
          <div style={{ fontSize: '0.76rem', fontWeight: 600, color: 'var(--oc-text-muted)' }}>
            Available Offline Balance
          </div>
          <div className="oc-balance-strip-amount">
            {formatCurrency(wallet.available_offline_balance, wallet.currency)}
          </div>
        </div>
        <span className="oc-hero-chip">From: {wallet.wallet_id}</span>
      </div>

      {/* Subtle 3-step flow indicator */}
      <div className="oc-stepper" aria-label="Payment steps">
        <span className={`oc-step-pill ${step === 'form' ? 'active' : 'done'}`}>1. Details</span>
        <span className={`oc-step-pill ${step === 'confirm' ? 'active' : step === 'result' || step === 'onlineResult' ? 'done' : ''}`}>
          2. Confirm
        </span>
        <span className={`oc-step-pill ${step === 'result' || step === 'onlineResult' ? 'active' : ''}`}>
          3. {transferMode === 'online' ? 'Settlement' : 'Voucher'}
        </span>
      </div>

      {step === 'form' && (
        <section className="oc-card oc-card-peach">
          <div className="oc-card-header">
            <h2 className="oc-card-title">
              <span className="oc-card-icon-chip peach">
                <Send size={16} />
              </span>
              New Offline Payment
            </h2>
          </div>

          <form className="oc-form" onSubmit={validateAndProceed} noValidate>
            <div className="oc-field">
              <span className="oc-label">Transfer Mode</span>
              <div className="oc-segmented" style={{ maxWidth: 360 }}>
                <button
                  type="button"
                  className={`oc-segmented-btn ${transferMode === 'offline' ? 'active' : ''}`}
                  onClick={() => {
                    setTransferMode('offline');
                    setValidationError(null);
                  }}
                >
                  Offline Voucher
                </button>
                <button
                  type="button"
                  className={`oc-segmented-btn ${transferMode === 'online' ? 'active' : ''}`}
                  onClick={() => {
                    setTransferMode('online');
                    setValidationError(null);
                  }}
                  disabled={!isHttpMode}
                >
                  Online Settlement
                </button>
              </div>
              {transferMode === 'online' && (
                <div className="oc-banner oc-banner-info" style={{ marginTop: 8 }}>
                  Uses the authoritative backend ledger
                  {backendBalance
                    ? ` (available ${formatCurrency(
                        fromMinorUnits(backendBalance.available_minor),
                        backendBalance.currency
                      )})`
                    : ''}.
                  {!isEffectivelyOnline || !backendAvailable
                    ? ' Currently unavailable because internet or backend connectivity is not verified.'
                    : ''}
                </div>
              )}
            </div>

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
              {(() => {
                const recentPeers = Array.from(
                  new Set(
                    transactions
                      .map((tx) =>
                        tx.sender_wallet_id === wallet.wallet_id
                          ? tx.receiver_wallet_id
                          : tx.sender_wallet_id
                      )
                      .filter((id) => id && id !== wallet.wallet_id)
                  )
                ).slice(0, 4);
                if (recentPeers.length === 0) return null;
                return (
                  <div className="oc-chip-row" style={{ marginTop: 2 }}>
                    <span style={{ fontSize: '0.72rem', color: 'var(--oc-text-muted)' }}>Recent:</span>
                    {recentPeers.map((peer) => (
                      <button
                        key={peer}
                        type="button"
                        className={`oc-filter-chip ${receiverWalletId === peer ? 'active' : ''}`}
                        style={{ padding: '4px 10px', fontSize: '0.72rem' }}
                        onClick={() => setReceiverWalletId(peer)}
                      >
                        {peer}
                      </button>
                    ))}
                  </div>
                );
              })()}
            </div>

            <div className="oc-field">
              <label className="oc-label" htmlFor="send-amount">
                Amount ({wallet.currency})
              </label>
              <input
                id="send-amount"
                className="oc-input oc-input-amount"
                type="text"
                inputMode="decimal"
                placeholder="0.00"
                value={amountInput}
                onChange={(e) => setAmountInput(e.target.value)}
                required
              />
              <div className="oc-chip-row" style={{ marginTop: 2 }}>
                {['50.00', '100.00', '250.00', '500.00'].map((preset) => (
                  <button
                    key={preset}
                    type="button"
                    className={`oc-filter-chip ${amountInput === preset ? 'active' : ''}`}
                    onClick={() => setAmountInput(preset)}
                  >
                    {formatCurrency(preset, wallet.currency)}
                  </button>
                ))}
              </div>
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
                {CHANNELS.map(({ id, label, icon: Icon }) => {
                  const statusText =
                    id === TransportChannel.QR || id === TransportChannel.SMS
                      ? 'Ready in Web'
                      : id === TransportChannel.BLUETOOTH
                        ? bleCapability?.canActAsCentral
                          ? 'Web Bluetooth Ready'
                          : 'Unavailable (QR Fallback)'
                        : 'Native NFC required';
                  return (
                    <button
                      key={id}
                      type="button"
                      className={`oc-channel-card ${channel === id ? 'selected' : ''}`}
                      onClick={() => {
                        setChannel(id);
                        resetActiveIdempotency();
                      }}
                    >
                      <span className="oc-channel-icon">
                        <Icon size={19} />
                      </span>
                      <span>{label}</span>
                      <span style={{ fontSize: '0.67rem', color: 'var(--oc-text-muted)', fontWeight: 500 }}>
                        {statusText}
                      </span>
                    </button>
                  );
                })}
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

            {channel === TransportChannel.BLUETOOTH && (
              <div
                className="oc-subcard"
                style={{
                  display: 'flex',
                  flexDirection: 'column',
                  gap: 10,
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
                  <div style={{ display: 'flex', alignItems: 'center', gap: 7, fontWeight: 700, color: 'var(--oc-navy-900)' }}>
                    <Bluetooth size={16} color="var(--oc-periwinkle-600)" />
                    <span>Bluetooth Nearby Transfer</span>
                  </div>
                  <span
                    className={`oc-pill ${
                      bleCapability?.canActAsCentral ? 'oc-pill-online' : 'oc-pill-offline'
                    }`}
                  >
                    {bleCapability?.canActAsCentral
                      ? `Status: ${bleStatus}`
                      : 'Bluetooth Unsupported'}
                  </span>
                </div>

                {!bleCapability?.canActAsCentral ? (
                  <div style={{ fontSize: '0.82rem', display: 'flex', flexDirection: 'column', gap: 8 }}>
                    <div>
                      <strong>Unsupported in this browser:</strong>{' '}
                      {bleCapability?.reason ??
                        'Web Bluetooth is unavailable here. Use QR Code as an offline nearby fallback.'}
                    </div>
                    <div>
                      <button
                        type="button"
                        className="oc-btn oc-btn-secondary oc-btn-sm"
                        onClick={() => setChannel(TransportChannel.QR)}
                      >
                        <QrCode size={14} />
                        <span>Switch to QR Fallback</span>
                      </button>
                    </div>
                  </div>
                ) : (
                  <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
                    <div style={{ fontSize: '0.8rem', color: 'var(--oc-text-muted)' }}>
                      Discover a nearby OfflineCash Bluetooth receiver before confirming, or sign first
                      and pair/fallback on the next screen. Transfer does not settle funds until synced online.
                    </div>
                    <div className="oc-row-wrap">
                      <button
                        type="button"
                        className="oc-btn oc-btn-secondary oc-btn-sm"
                        disabled={bleStatus === 'scanning'}
                        onClick={() => void handleScanBluetooth()}
                      >
                        <Bluetooth size={14} />
                        <span>
                          {bleStatus === 'scanning'
                            ? 'Scanning Nearby Devices...'
                            : selectedBleDevice
                              ? 'Change Bluetooth Device'
                              : 'Scan Nearby Devices'}
                        </span>
                      </button>
                      {bleStatus === 'scanning' && (
                        <button
                          type="button"
                          className="oc-btn oc-btn-outline oc-btn-sm"
                          onClick={() => {
                            bleAbortRef.current?.abort();
                            setBleStatus('cancelled');
                            setBleMessage('Bluetooth scan cancelled.');
                          }}
                        >
                          Cancel Scan
                        </button>
                      )}
                      {selectedBleDevice && (
                        <span className="oc-badge oc-badge-success">
                          Selected: {selectedBleDevice.name?.trim() || selectedBleDevice.id}
                        </span>
                      )}
                    </div>
                    {bleMessage && (
                      <div style={{ fontSize: '0.8rem', color: 'var(--oc-text-muted)' }}>
                        {bleMessage}
                      </div>
                    )}
                  </div>
                )}
              </div>
            )}

            {channel === TransportChannel.NFC && (
              <div className="oc-banner oc-banner-warning">
                <AlertTriangle size={17} style={{ flexShrink: 0, marginTop: 2 }} />
                <span>
                  <strong>NFC Tap limitation in web browsers:</strong> Standard browsers cannot host
                  NFC card emulation. You can sign and export the envelope JSON, or switch to QR / Bluetooth.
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
        <section className="oc-card oc-card-lavender">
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
            className="oc-balance-strip"
            style={{
              flexDirection: 'column',
              alignItems: 'center',
              textAlign: 'center',
              padding: 24,
              marginBottom: 14,
              boxShadow: 'var(--oc-shadow-xs)',
            }}
          >
            <div style={{ fontSize: '0.8rem', fontWeight: 600, color: 'var(--oc-text-muted)' }}>
              Paying
            </div>
            <div
              className="oc-num"
              style={{
                fontFamily: 'var(--oc-font-display)',
                fontSize: '2.2rem',
                fontWeight: 800,
                letterSpacing: '-0.03em',
                color: 'var(--oc-navy-950)',
              }}
            >
              {formatCurrency(amountInput, wallet.currency)}
            </div>
            <div style={{ fontWeight: 700, color: 'var(--oc-hero-text)' }}>
              to {receiverWalletId.trim()}
            </div>
            <div style={{ fontSize: '0.8rem', color: 'var(--oc-text-muted)' }}>
              Channel: {formatTransportLabel(channel)}
              {channel === TransportChannel.BLUETOOTH && selectedBleDevice
                ? ` · Peer: ${selectedBleDevice.name?.trim() || selectedBleDevice.id}`
                : ''}
              {description.trim() ? ` · "${description.trim()}"` : ''}
            </div>
          </div>

          <div className="oc-banner oc-banner-info" style={{ marginBottom: 14 }}>
            {transferMode === 'online'
              ? 'Confirming submits an authoritative online ledger transfer. The result will be settled by the backend.'
              : 'Confirming reserves this amount from your active offline allowance and creates a signed offline voucher. Final settlement occurs when synchronized with the backend.'}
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
              {busyAction === 'send'
                ? transferMode === 'online'
                  ? 'Submitting Transfer...'
                  : 'Signing Voucher...'
                : transferMode === 'online'
                  ? 'Confirm & Submit Online'
                  : 'Confirm & Sign Payment'}
            </button>
          </div>
        </section>
      )}

      {step === 'onlineResult' && (
        <section className="oc-card oc-card-mint">
          <div className="oc-card-header">
            <div className="oc-row-wrap">
              <CheckCircle2 size={22} color="var(--oc-success)" />
              <h2 className="oc-card-title">Online Transfer Submitted</h2>
            </div>
          </div>
          <div className="oc-banner oc-banner-success" style={{ marginBottom: 14 }}>
            The central backend accepted the transfer. Authoritative wallet balances and history have been refreshed.
          </div>
          <div className="oc-stat-grid" style={{ marginBottom: 16 }}>
            <div className="oc-stat-tile">
              <div className="oc-stat-label">Amount</div>
              <div className="oc-stat-value">{formatCurrency(amountInput, wallet.currency)}</div>
            </div>
            <div className="oc-stat-tile">
              <div className="oc-stat-label">Recipient</div>
              <div className="oc-mono">{receiverWalletId.trim()}</div>
            </div>
          </div>
          <div className="oc-row-wrap">
            <button type="button" className="oc-btn oc-btn-primary" onClick={handleReset}>
              Send Another Payment
            </button>
            <button type="button" className="oc-btn oc-btn-secondary" onClick={() => navigate('history')}>
              View Transaction History
            </button>
          </div>
        </section>
      )}

      {step === 'result' && txResult && envelope && (
        <section className="oc-card oc-card-mint">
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

          {channel === TransportChannel.BLUETOOTH && (
            <div style={{ display: 'flex', flexDirection: 'column', gap: 12, marginBottom: 16 }}>
              <div
                className="oc-subcard"
                style={{
                  display: 'flex',
                  flexDirection: 'column',
                  gap: 10,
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
                  <div style={{ display: 'flex', alignItems: 'center', gap: 7, fontWeight: 700, color: 'var(--oc-navy-900)' }}>
                    <Bluetooth size={17} color="var(--oc-periwinkle-600)" />
                    <span>Bluetooth Transfer Status</span>
                  </div>
                  <span
                    className={`oc-pill ${
                      bleStatus === 'completed' ? 'oc-pill-online' : 'oc-pill-offline'
                    }`}
                  >
                    {bleStatus.toUpperCase()}
                  </span>
                </div>

                {bleProgress && (
                  <div style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
                    <div style={{ fontSize: '0.8rem', color: 'var(--oc-text-muted)' }}>
                      Peer: <strong>{bleProgress.deviceName}</strong> · {bleProgress.sentChunks}/
                      {bleProgress.totalChunks} chunks ({bleProgress.percent}%)
                    </div>
                    <progress
                      value={bleProgress.percent}
                      max={100}
                      style={{ width: '100%', height: 8 }}
                    />
                  </div>
                )}

                {bleMessage && (
                  <div
                    className={`oc-banner ${
                      bleStatus === 'completed'
                        ? 'oc-banner-success'
                        : bleStatus === 'unsupported' ||
                            bleStatus === 'interrupted' ||
                            bleStatus === 'timeout' ||
                            bleStatus === 'failed'
                          ? 'oc-banner-warning'
                          : 'oc-banner-info'
                    }`}
                  >
                    {bleMessage}
                  </div>
                )}

                <div className="oc-banner oc-banner-warning">
                  Bluetooth transmission does <strong>not</strong> settle funds. Settlement only
                  occurs after authoritative backend synchronization.
                </div>

                <div className="oc-row-wrap">
                  {(bleStatus === 'connecting' || bleStatus === 'transferring') && (
                    <button
                      type="button"
                      className="oc-btn oc-btn-danger oc-btn-sm"
                      onClick={() => bleAbortRef.current?.abort()}
                    >
                      <XCircle size={15} />
                      <span>Cancel Transfer</span>
                    </button>
                  )}

                  {bleCapability?.canActAsCentral &&
                    bleStatus !== 'completed' &&
                    bleStatus !== 'transferring' &&
                    bleStatus !== 'connecting' && (
                      <button
                        type="button"
                        className="oc-btn oc-btn-primary oc-btn-sm"
                        onClick={async () => {
                          if (!selectedBleDevice) {
                            await handleScanBluetooth();
                          } else {
                            await executeBluetoothTransfer(txResult, envelope, selectedBleDevice);
                          }
                        }}
                      >
                        <RefreshCw size={15} />
                        <span>
                          {selectedBleDevice
                            ? 'Retry Bluetooth Transfer'
                            : 'Scan & Send over Bluetooth'}
                        </span>
                      </button>
                    )}

                  <button
                    type="button"
                    className="oc-btn oc-btn-secondary oc-btn-sm"
                    onClick={() => void handleActivateQrFallback()}
                  >
                    <QrCode size={15} />
                    <span>Fallback to QR Code</span>
                  </button>
                </div>
              </div>

              {qrFallbackEnvelope && (
                <div
                  style={{
                    display: 'flex',
                    flexDirection: 'column',
                    alignItems: 'center',
                    gap: 10,
                  }}
                >
                  <QrCodeDisplay
                    value={JSON.stringify(qrFallbackEnvelope)}
                    size={210}
                    caption="QR Fallback for the same signed voucher (no duplicate debit)"
                  />
                  {txResult.transaction.status === 'SIGNED' && (
                    <button
                      type="button"
                      className="oc-btn oc-btn-secondary oc-btn-sm"
                      onClick={() => void handleConfirmDelivered(TransportChannel.QR)}
                    >
                      Mark QR Handed Off (DELIVERED)
                    </button>
                  )}
                </div>
              )}
            </div>
          )}

          {channel === TransportChannel.NFC && (
            <div className="oc-banner oc-banner-warning" style={{ marginBottom: 16 }}>
              <AlertTriangle size={18} style={{ flexShrink: 0, marginTop: 2 }} />
              <div>
                <strong>NFC Tap delivery not available in browser:</strong> Standard Web APIs cannot
                host NFC card emulation. Transaction remains in{' '}
                <strong>{txResult.transaction.status}</strong> status. Copy the signed envelope JSON
                below or use QR fallback.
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
