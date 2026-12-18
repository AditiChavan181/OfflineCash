import { useEffect, useState } from 'react';
import QRCode from 'qrcode';

export function QrCodeDisplay({
  value,
  size = 200,
  caption,
}: {
  value: string;
  size?: number;
  caption?: string;
}) {
  const [dataUrl, setDataUrl] = useState<string>('');
  const [qrError, setQrError] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    QRCode.toDataURL(value, {
      width: size,
      margin: 2,
      color: {
        dark: '#3C1269',
        light: '#FFFFFF',
      },
      errorCorrectionLevel: 'M',
    })
      .then((url) => {
        if (active) {
          setDataUrl(url);
          setQrError(null);
        }
      })
      .catch((err) => {
        if (active) {
          setQrError(err instanceof Error ? err.message : 'Could not render QR code.');
        }
      });

    return () => {
      active = false;
    };
  }, [value, size]);

  return (
    <div className="oc-qr-box">
      {qrError ? (
        <div className="oc-field-error">{qrError}</div>
      ) : dataUrl ? (
        <img
          src={dataUrl}
          alt={caption ?? 'OfflineCash payment QR code'}
          width={size}
          height={size}
          style={{ display: 'block', borderRadius: 10, maxWidth: '100%', height: 'auto' }}
        />
      ) : (
        <div
          style={{
            width: size,
            height: size,
            display: 'grid',
            placeItems: 'center',
            color: 'var(--oc-text-muted)',
            fontSize: '0.82rem',
          }}
        >
          Generating QR...
        </div>
      )}
      {caption && (
        <span style={{ fontSize: '0.78rem', color: 'var(--oc-text-muted)', textAlign: 'center' }}>
          {caption}
        </span>
      )}
    </div>
  );
}
