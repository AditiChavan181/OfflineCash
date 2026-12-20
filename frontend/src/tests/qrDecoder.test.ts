import QRCode from 'qrcode';
import { describe, expect, it, vi } from 'vitest';
import { decodeQrImageData } from '../utils/qrDecoder';
import { parseAndValidateQrPayload } from '../utils/payloadValidation';

function renderQrAsRgba(payload: string): {
  data: Uint8ClampedArray;
  width: number;
  height: number;
} {
  const qr = QRCode.create(payload, { errorCorrectionLevel: 'L' });
  const scale = 4;
  const quietZone = 4;
  const width = (qr.modules.size + quietZone * 2) * scale;
  const data = new Uint8ClampedArray(width * width * 4);

  for (let i = 0; i < data.length; i += 4) {
    data[i] = 255;
    data[i + 1] = 255;
    data[i + 2] = 255;
    data[i + 3] = 255;
  }

  for (let row = 0; row < qr.modules.size; row += 1) {
    for (let col = 0; col < qr.modules.size; col += 1) {
      if (!qr.modules.get(row, col)) continue;
      for (let y = 0; y < scale; y += 1) {
        for (let x = 0; x < scale; x += 1) {
          const pixelX = (col + quietZone) * scale + x;
          const pixelY = (row + quietZone) * scale + y;
          const offset = (pixelY * width + pixelX) * 4;
          data[offset] = 0;
          data[offset + 1] = 0;
          data[offset + 2] = 0;
        }
      }
    }
  }

  return { data, width, height: width };
}

describe('local QR decoding', () => {
  it('decodes and validates a QR payload while offline without network requests', () => {
    const fetchMock = vi.fn();
    vi.stubGlobal('fetch', fetchMock);
    const payload = JSON.stringify({
      transaction_id: 'TXN-OFFLINE-QR-TEST',
      sender_wallet_id: 'wal-qr-sender',
      receiver_wallet_id: 'wal-local-qr-test',
      amount: '25.00',
      currency: 'INR',
      signature: 'SIGNED_OFFLINE_VOUCHER',
      signer_device_id: 'dev-qr-sender',
      payload_hash: 'test-hash',
      created_at: '2026-12-19T05:00:00Z',
      signed_at: '2026-12-19T05:00:01Z',
      expires_at: '2026-12-20T05:00:00Z',
      channel: 'QR',
      metadata: { signed_tx: { payload: { tx_id: 'TXN-OFFLINE-QR-TEST' } } },
    });
    const image = renderQrAsRgba(payload);

    const decoded = decodeQrImageData(image.data, image.width, image.height);

    expect(decoded).toBe(payload);
    expect(parseAndValidateQrPayload(decoded ?? '')).toMatchObject({
      ok: true,
      data: {
        kind: 'INCOMING_TRANSACTION',
        payload: {
          transaction_id: 'TXN-OFFLINE-QR-TEST',
          receiver_wallet_id: 'wal-local-qr-test',
          amount: '25.00',
        },
      },
    });
    expect(fetchMock).not.toHaveBeenCalled();
    vi.unstubAllGlobals();
  });
});
