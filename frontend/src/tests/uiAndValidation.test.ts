import { describe, expect, it } from 'vitest';
import { TransportChannel } from '../types';
import { parseAndValidateQrPayload } from '../utils/payloadValidation';

describe('QR & payload validation', () => {
  it('parses a valid OFFLINECASH_PAYMENT_REQUEST QR payload', () => {
    const res = parseAndValidateQrPayload(
      JSON.stringify({
        type: 'OFFLINECASH_PAYMENT_REQUEST',
        wallet_id: 'WALLET_TEA_STALL',
        amount: '45.5',
        currency: 'inr',
        description: 'Masala chai',
      })
    );
    expect(res.ok).toBe(true);
    if (res.ok && res.data.kind === 'PAYMENT_REQUEST') {
      expect(res.data.wallet_id).toBe('WALLET_TEA_STALL');
      expect(res.data.amount).toBe('45.50');
      expect(res.data.currency).toBe('INR');
    }
  });

  it('rejects float numbers and invalid JSON in QR payloads', () => {
    const badJson = parseAndValidateQrPayload('{not-json');
    expect(badJson.ok).toBe(false);

    const floatReq = parseAndValidateQrPayload(
      JSON.stringify({
        type: 'OFFLINECASH_PAYMENT_REQUEST',
        wallet_id: 'WALLET_TEA_STALL',
        amount: 45.5,
      })
    );
    expect(floatReq.ok).toBe(false);
  });

  it('parses a valid IncomingTransportPayload voucher JSON', () => {
    const res = parseAndValidateQrPayload(
      JSON.stringify({
        transaction_id: 'TXN_TEST_01',
        sender_wallet_id: 'WALLET_SENDER',
        receiver_wallet_id: 'WALLET_DEMO_USER',
        amount: '120.00',
        currency: 'INR',
        signature: 'SIG_ABC',
        created_at: '2026-12-18T10:00:00.000Z',
        channel: 'QR',
      })
    );
    expect(res.ok).toBe(true);
    if (res.ok && res.data.kind === 'INCOMING_TRANSACTION') {
      expect(res.data.payload.amount).toBe('120.00');
      expect(res.data.payload.channel).toBe(TransportChannel.QR);
    }
  });

  it('parses valid OC1 SMS payloads and rejects corrupted OC1 encodings', () => {
    const sample = {
      transaction_id: 'TXN_SMS_01',
      sender_wallet_id: 'WALLET_SENDER',
      receiver_wallet_id: 'WALLET_DEMO_USER',
      amount: '75.00',
      currency: 'INR',
      signature: 'SIG_SMS',
      created_at: '2026-12-18T10:00:00.000Z',
      channel: 'SMS',
    };
    const b64 = Buffer.from(JSON.stringify(sample), 'utf-8')
      .toString('base64')
      .replace(/\+/g, '-')
      .replace(/\//g, '_')
      .replace(/=+$/, '');
    const res = parseAndValidateQrPayload(`OC1:${b64}`);
    expect(res.ok).toBe(true);
    if (res.ok && res.data.kind === 'INCOMING_TRANSACTION') {
      expect(res.data.payload.amount).toBe('75.00');
      expect(res.data.payload.channel).toBe(TransportChannel.SMS);
    }

    const bad = parseAndValidateQrPayload('OC1:%%%not-base64%%%');
    expect(bad.ok).toBe(false);
  });
});
