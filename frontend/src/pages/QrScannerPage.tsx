import { useCallback, useEffect, useRef, useState } from 'react';
import { Camera, CameraOff, CheckCircle2, FileText, QrCode, ShieldAlert } from 'lucide-react';
import { StatusBadge } from '../components/common/StatusBadge';
import { useWallet } from '../state/WalletContext';
import {
  TransportChannel,
  type IncomingTransactionResult,
} from '../types';
import { formatCurrency } from '../utils/money';
import { parseAndValidateQrPayload, type ParsedQrScanResult } from '../utils/payloadValidation';
import { decodeQrImageData } from '../utils/qrDecoder';

type CameraState = 'idle' | 'requesting' | 'active' | 'denied' | 'unavailable';

interface BarcodeDetectorLike {
  detect(source: HTMLVideoElement): Promise<Array<{ rawValue?: string }>>;
}

export function QrScannerPage() {
  const { wallet, ingestIncomingPayload, navigate, busyAction } = useWallet();

  const videoRef = useRef<HTMLVideoElement | null>(null);
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const rafRef = useRef<number | null>(null);

  const [cameraState, setCameraState] = useState<CameraState>('idle');
  const [cameraMessage, setCameraMessage] = useState<string | null>(null);
  const [rawInput, setRawInput] = useState('');
  const [validationResult, setValidationResult] = useState<ParsedQrScanResult | null>(null);
  const [ingestResult, setIngestResult] = useState<IncomingTransactionResult | null>(null);
  const [submitError, setSubmitError] = useState<string | null>(null);

  const stopCamera = useCallback(() => {
    if (rafRef.current !== null) {
      cancelAnimationFrame(rafRef.current);
      rafRef.current = null;
    }
    if (streamRef.current) {
      for (const track of streamRef.current.getTracks()) {
        track.stop();
      }
      streamRef.current = null;
    }
    if (videoRef.current) {
      videoRef.current.srcObject = null;
    }
  }, []);

  useEffect(() => stopCamera, [stopCamera]);

  const handleDecodedText = useCallback(
    (text: string) => {
      stopCamera();
      setCameraState('idle');
      setRawInput(text);
      setIngestResult(null);
      setSubmitError(null);
      setValidationResult(parseAndValidateQrPayload(text));
    },
    [stopCamera]
  );

  const startCamera = async () => {
    setCameraMessage(null);
    setIngestResult(null);
    setSubmitError(null);

    if (typeof window !== 'undefined' && window.isSecureContext === false) {
      setCameraState('unavailable');
      setCameraMessage(
        'Camera scanning requires a secure browser context (HTTPS or localhost). Open the installed PWA from its trusted HTTPS origin, or paste the QR payload below.'
      );
      return;
    }

    if (
      typeof navigator === 'undefined' ||
      !navigator.mediaDevices ||
      !navigator.mediaDevices.getUserMedia
    ) {
      setCameraState('unavailable');
      setCameraMessage(
        'Camera API is unavailable in this browser or context. Use the manual QR payload import below.'
      );
      return;
    }

    setCameraState('requesting');
    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        video: { facingMode: 'environment' },
        audio: false,
      });
      streamRef.current = stream;
      if (videoRef.current) {
        videoRef.current.srcObject = stream;
        await videoRef.current.play();
      }
      setCameraState('active');

      const DetectorCtor = (
        window as unknown as { BarcodeDetector?: new (opts: { formats: string[] }) => BarcodeDetectorLike }
      ).BarcodeDetector;
      let detector: BarcodeDetectorLike | null = null;
      if (DetectorCtor) {
        try {
          detector = new DetectorCtor({ formats: ['qr_code'] });
        } catch {
          // Use the locally bundled decoder when native QR detection is unavailable.
        }
      }

      const scanLoop = async () => {
        const video = videoRef.current;
        if (!video || !streamRef.current) return;

        if (video.readyState >= HTMLMediaElement.HAVE_ENOUGH_DATA) {
          if (detector) {
            try {
              const codes = await detector.detect(video);
              const first = codes[0]?.rawValue;
              if (first) {
                handleDecodedText(first);
                return;
              }
            } catch {
              // Fall through to jsQR canvas decode
            }
          }

          const canvas = canvasRef.current;
          if (canvas && video.videoWidth > 0 && video.videoHeight > 0) {
            canvas.width = video.videoWidth;
            canvas.height = video.videoHeight;
            const ctx = canvas.getContext('2d');
            if (!ctx) {
              stopCamera();
              setCameraState('unavailable');
              setCameraMessage(
                'This browser cannot access a 2D canvas for local QR decoding. Use the manual payload importer below.'
              );
              return;
            }
            ctx.drawImage(video, 0, 0, canvas.width, canvas.height);
            const imageData = ctx.getImageData(0, 0, canvas.width, canvas.height);
            const decoded = decodeQrImageData(
              imageData.data,
              imageData.width,
              imageData.height
            );
            if (decoded) {
              handleDecodedText(decoded);
              return;
            }
          }
        }
        rafRef.current = requestAnimationFrame(() => {
          void scanLoop();
        });
      };

      rafRef.current = requestAnimationFrame(() => {
        void scanLoop();
      });
    } catch (err) {
      stopCamera();
      const name =
        typeof err === 'object' &&
        err !== null &&
        'name' in err &&
        typeof err.name === 'string'
          ? err.name
          : '';
      if (name === 'NotAllowedError' || name === 'PermissionDeniedError') {
        setCameraState('denied');
        setCameraMessage(
          'Camera permission was denied. Allow camera access in browser settings or paste the QR payload below.'
        );
      } else if (name === 'NotFoundError' || name === 'DevicesNotFoundError') {
        setCameraState('unavailable');
        setCameraMessage(
          'No camera device was found. Connect a camera or paste the QR payload below.'
        );
      } else if (name === 'NotReadableError' || name === 'TrackStartError') {
        setCameraState('unavailable');
        setCameraMessage(
          'The camera is unavailable or already in use by another application. Close other camera apps or paste the QR payload below.'
        );
      } else if (name === 'SecurityError') {
        setCameraState('unavailable');
        setCameraMessage(
          'The browser blocked camera access for this origin. Open the installed PWA from its trusted HTTPS origin, or paste the QR payload below.'
        );
      } else {
        setCameraState('unavailable');
        const detail = err instanceof Error ? ` (${err.message})` : '';
        setCameraMessage(`Unable to start the camera${detail}. Use the fallback payload importer below.`);
      }
    }
  };

  const handleValidateManual = () => {
    setIngestResult(null);
    setSubmitError(null);
    setValidationResult(parseAndValidateQrPayload(rawInput));
  };

  const handleLoadSampleVoucher = () => {
    if (!wallet) return;
    const sample = {
      transaction_id: `TXN_QR_SAMPLE_${Date.now().toString(36).toUpperCase()}`,
      sender_wallet_id: 'WALLET_MEERA',
      receiver_wallet_id: wallet.wallet_id,
      amount: '180.00',
      currency: wallet.currency,
      description: 'Sample QR voucher (simulated)',
      signature: 'SIMULATED_QR_ED25519_SIG',
      signer_device_id: 'DEV_MEERA',
      created_at: new Date().toISOString(),
      expires_at: new Date(Date.now() + 24 * 3600 * 1000).toISOString(),
      channel: TransportChannel.QR,
    };
    const json = JSON.stringify(sample, null, 2);
    setRawInput(json);
    setIngestResult(null);
    setSubmitError(null);
    setValidationResult(parseAndValidateQrPayload(json));
  };

  const handleAcceptIncoming = async () => {
    if (!validationResult?.ok || validationResult.data.kind !== 'INCOMING_TRANSACTION') return;
    setSubmitError(null);
    try {
      const res = await ingestIncomingPayload(validationResult.data.payload);
      setIngestResult(res);
    } catch (err) {
      setSubmitError(err instanceof Error ? err.message : 'Failed to process incoming payload.');
    }
  };

  return (
    <div className="oc-two-col">
      {/* Camera Scanner Pane */}
      <section className="oc-card oc-card-lavender">
        <div className="oc-card-header">
          <h2 className="oc-card-title">
            <span className="oc-card-icon-chip lavender">
              <QrCode size={16} />
            </span>
            Camera QR Scanner
          </h2>
        </div>

        <div className="oc-camera-frame" style={{ marginBottom: 14 }}>
          <video ref={videoRef} className="oc-camera-video" playsInline muted />
          <canvas ref={canvasRef} style={{ display: 'none' }} />
          {cameraState === 'active' ? (
            <div className="oc-camera-reticle">
              <div className="oc-camera-scan-line" aria-hidden="true" />
            </div>
          ) : (
            <div
              style={{
                position: 'absolute',
                inset: 0,
                display: 'flex',
                flexDirection: 'column',
                alignItems: 'center',
                justifyContent: 'center',
                padding: 20,
                textAlign: 'center',
                gap: 10,
              }}
            >
              {cameraState === 'denied' || cameraState === 'unavailable' ? (
                <CameraOff size={38} />
              ) : (
                <Camera size={38} />
              )}
              <div style={{ fontSize: '0.88rem', opacity: 0.9 }}>
                {cameraState === 'requesting'
                  ? 'Requesting camera permission...'
                  : 'Camera preview inactive'}
              </div>
            </div>
          )}
        </div>

        {cameraMessage && (
          <div className="oc-banner oc-banner-warning" style={{ marginBottom: 12 }}>
            {cameraMessage}
          </div>
        )}

        <div className="oc-row-wrap">
          {cameraState === 'active' ? (
            <button
              type="button"
              className="oc-btn oc-btn-danger"
              style={{ flex: 1 }}
              onClick={() => {
                stopCamera();
                setCameraState('idle');
              }}
            >
              Stop Camera
            </button>
          ) : (
            <button
              type="button"
              className="oc-btn oc-btn-primary"
              style={{ flex: 1 }}
              onClick={() => void startCamera()}
            >
              <Camera size={17} />
              <span>Enable Camera Scan</span>
            </button>
          )}
        </div>
      </section>

      {/* Graceful Fallback & Validation Pane */}
      <section className="oc-card oc-card-periwinkle">
        <div className="oc-card-header">
          <h2 className="oc-card-title">
            <span className="oc-card-icon-chip">
              <FileText size={16} />
            </span>
            Payload Validator &amp; Fallback Import
          </h2>
        </div>

        <div className="oc-form" style={{ marginBottom: 14 }}>
          <div className="oc-field">
            <label className="oc-label" htmlFor="qr-raw-json">
              Paste QR JSON, OC1 SMS, or OCBLE1 Bluetooth Payload
            </label>
            <textarea
              id="qr-raw-json"
              className="oc-textarea"
              placeholder='{"transaction_id": "...", "amount": "150.00", ...} or OC1:... or OCBLE1:...'
              value={rawInput}
              onChange={(e) => setRawInput(e.target.value)}
            />
          </div>

          <div className="oc-row-wrap">
            <button
              type="button"
              className="oc-btn oc-btn-primary"
              onClick={handleValidateManual}
            >
              Validate Payload
            </button>
            <button
              type="button"
              className="oc-btn oc-btn-secondary"
              onClick={handleLoadSampleVoucher}
            >
              Load Sample Incoming QR
            </button>
          </div>
        </div>

        {validationResult && !validationResult.ok && (
          <div className="oc-banner oc-banner-danger" role="alert">
            {validationResult.error}
          </div>
        )}

        {validationResult?.ok && validationResult.data.kind === 'PAYMENT_REQUEST' && (
          <div className="oc-subcard" style={{ borderColor: 'var(--oc-success-border)', background: 'var(--oc-accent-soft)' }}>
            <div style={{ fontWeight: 700, marginBottom: 6, color: 'var(--oc-text)' }}>
              Payment Request QR Detected
            </div>
            <div style={{ fontSize: '0.86rem', marginBottom: 10 }}>
              Recipient: <strong>{validationResult.data.wallet_id}</strong>
              {validationResult.data.amount
                ? ` · Requested: ${formatCurrency(validationResult.data.amount, validationResult.data.currency ?? 'INR')}`
                : ''}
            </div>
            <button
              type="button"
              className="oc-btn oc-btn-primary"
              onClick={() =>
                navigate('send', {
                  sendPrefill: {
                    receiverWalletId: validationResult.data.kind === 'PAYMENT_REQUEST' ? validationResult.data.wallet_id : '',
                    amount: validationResult.data.kind === 'PAYMENT_REQUEST' ? validationResult.data.amount : undefined,
                    description: validationResult.data.kind === 'PAYMENT_REQUEST' ? validationResult.data.description : undefined,
                  },
                })
              }
            >
              Proceed to Send Money
            </button>
          </div>
        )}

        {validationResult?.ok && validationResult.data.kind === 'INCOMING_TRANSACTION' && (
          <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
            <div className="oc-banner oc-banner-info">
              <ShieldAlert size={18} style={{ flexShrink: 0, marginTop: 2 }} />
              <div>
                Valid voucher structure. Accepting stores it as <strong>PROVISIONAL</strong> only—it
                does <strong>not</strong> guarantee settlement until online synchronization.
              </div>
            </div>

            <div className="oc-stat-grid">
              <div className="oc-stat-tile">
                <div className="oc-stat-label">From</div>
                <div style={{ fontWeight: 700 }}>{validationResult.data.payload.sender_wallet_id}</div>
              </div>
              <div className="oc-stat-tile">
                <div className="oc-stat-label">Amount</div>
                <div className="oc-stat-value">
                  {formatCurrency(
                    validationResult.data.payload.amount,
                    validationResult.data.payload.currency
                  )}
                </div>
              </div>
            </div>

            {!ingestResult && (
              <button
                type="button"
                className="oc-btn oc-btn-primary"
                disabled={busyAction === 'receive'}
                onClick={() => void handleAcceptIncoming()}
              >
                {busyAction === 'receive' ? 'Verifying...' : 'Accept as Provisional Receipt'}
              </button>
            )}
          </div>
        )}

        {submitError && (
          <div className="oc-banner oc-banner-danger" role="alert" style={{ marginTop: 12 }}>
            {submitError}
          </div>
        )}

        {ingestResult && (
          <div
            className={`oc-banner ${ingestResult.accepted ? 'oc-banner-success' : 'oc-banner-danger'}`}
            style={{ marginTop: 12 }}
          >
            <CheckCircle2 size={18} style={{ flexShrink: 0, marginTop: 2 }} />
            <div>
              <div className="oc-row-wrap" style={{ marginBottom: 4 }}>
                <strong>
                  {ingestResult.is_duplicate
                    ? 'Duplicate Voucher Ignored'
                    : ingestResult.accepted
                      ? 'Stored as Provisional'
                      : 'Voucher Rejected'}
                </strong>
                <StatusBadge status={ingestResult.status} />
              </div>
              {ingestResult.reason && <div>{ingestResult.reason}</div>}
              {ingestResult.accepted && (
                <button
                  type="button"
                  className="oc-btn oc-btn-secondary oc-btn-sm"
                  style={{ marginTop: 8 }}
                  onClick={() => navigate('receive')}
                >
                  Review in Receive Money
                </button>
              )}
            </div>
          </div>
        )}
      </section>
    </div>
  );
}
