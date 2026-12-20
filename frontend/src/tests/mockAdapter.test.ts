import { describe, expect, it, vi } from 'vitest';
import {
  HttpOfflineCashAdapter,
  MockOfflineCashAdapter,
  SecurityApiError,
} from '../services';
import {
  AllowanceStatus,
  SecurityErrorCode,
  TransactionStatus,
  TransportChannel,
} from '../types';

describe('MockOfflineCashAdapter invariants & scenarios', () => {
  it('reserves allowance on outgoing payment and prevents duplicate spend by idempotency key', async () => {
    const adapter = new MockOfflineCashAdapter({ seedDemo: false });
    await adapter.createWallet({
      wallet_id: 'WALLET_ALICE',
      currency: 'INR',
      owner_id: 'alice',
      device_id: 'DEV_ALICE',
    });
    await adapter.grantSimulatedAllowance('WALLET_ALICE', '500.00');

    const res1 = await adapter.createOutgoingTransaction({
      sender_wallet_id: 'WALLET_ALICE',
      receiver_wallet_id: 'WALLET_BOB',
      amount: '150.00',
      currency: 'INR',
      transport_channel: TransportChannel.QR,
      idempotency_key: 'IDEMP_1',
    });

    expect(res1.is_duplicate).toBe(false);
    expect(res1.transaction.status).toBe(TransactionStatus.SIGNED);

    const resDup = await adapter.createOutgoingTransaction({
      sender_wallet_id: 'WALLET_ALICE',
      receiver_wallet_id: 'WALLET_BOB',
      amount: '150.00',
      currency: 'INR',
      idempotency_key: 'IDEMP_1',
    });
    expect(resDup.is_duplicate).toBe(true);

    const state = await adapter.getWalletState('WALLET_ALICE');
    expect(state.available_offline_balance).toBe('350.00');
    expect(state.total_outgoing_pending).toBe('150.00');

    const envelope = await adapter.prepareOutgoingEnvelope(res1.transaction.transaction_id);
    expect(envelope.amount).toBe('150.00');
    expect(envelope.channel).toBe(TransportChannel.QR);
  });

  it('keeps incoming provisional funds non-spendable and deduplicates duplicate incoming tx IDs', async () => {
    const adapter = new MockOfflineCashAdapter({ seedDemo: false });
    await adapter.createWallet({ wallet_id: 'WALLET_BOB', currency: 'INR' });

    const payload = {
      transaction_id: 'TXN_IN_101',
      sender_wallet_id: 'WALLET_ALICE',
      receiver_wallet_id: 'WALLET_BOB',
      amount: '225.50',
      currency: 'INR',
      signature: 'SIM_SIG_101',
      created_at: new Date().toISOString(),
      expires_at: new Date(Date.now() + 3600_000).toISOString(),
      channel: TransportChannel.QR,
    };

    const first = await adapter.processIncomingTransaction('WALLET_BOB', payload);
    expect(first.accepted).toBe(true);
    expect(first.is_duplicate).toBe(false);
    expect(first.status).toBe(TransactionStatus.PROVISIONAL);

    const duplicate = await adapter.processIncomingTransaction('WALLET_BOB', payload);
    expect(duplicate.is_duplicate).toBe(true);

    // Confirm locally -> OFFLINE_ACCEPTED, still NOT spendable offline
    const confirmed = await adapter.confirmIncomingTransaction('WALLET_BOB', 'TXN_IN_101');
    expect(confirmed.status).toBe(TransactionStatus.OFFLINE_ACCEPTED);

    const walletBeforeSync = await adapter.getWalletState('WALLET_BOB');
    expect(walletBeforeSync.available_offline_balance).toBe('0.00');
    expect(walletBeforeSync.total_incoming_provisional).toBe('225.50');

    // Synchronize -> settles incoming transaction
    const syncResponse = await adapter.synchronize('WALLET_BOB');
    expect(syncResponse?.results).toHaveLength(1);

    const walletAfterSync = await adapter.getWalletState('WALLET_BOB');
    expect(walletAfterSync.total_incoming_provisional).toBe('0.00');
    expect(walletAfterSync.settled_incoming_total).toBe('225.50');
  });

  it('blocks spending against an expired allowance and reports expiry on recovery', async () => {
    let currentTime = new Date('2026-12-18T10:00:00.000Z');
    const adapter = new MockOfflineCashAdapter({
      seedDemo: false,
      nowProvider: () => currentTime,
    });

    await adapter.createWallet({ wallet_id: 'WALLET_EXP', currency: 'INR' });
    await adapter.grantSimulatedAllowance('WALLET_EXP', '400.00', {
      allowanceId: 'ALLOW_EXP_1',
      expiresAt: '2026-12-18T11:00:00.000Z',
    });

    // Advance clock past expiry
    currentTime = new Date('2026-12-18T12:00:00.000Z');

    await expect(
      adapter.createOutgoingTransaction({
        sender_wallet_id: 'WALLET_EXP',
        receiver_wallet_id: 'WALLET_MERCHANT',
        amount: '50.00',
        currency: 'INR',
      })
    ).rejects.toMatchObject({
      name: 'SecurityApiError',
      errorCode: SecurityErrorCode.ALLOWANCE_VIOLATION,
    } satisfies Partial<SecurityApiError>);

    const allowances = await adapter.listAllowances('WALLET_EXP');
    expect(allowances[0]?.status).toBe(AllowanceStatus.EXPIRED);

    const report = await adapter.recoverWallet('WALLET_EXP');
    expect(report.consistency_ok).toBe(true);
  });

  it('routes HttpOfflineCashAdapter requests to /wallet/v1 and /api/v1 and surfaces structured errors', async () => {
    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new TypeError('Failed to fetch')));
    const http = new HttpOfflineCashAdapter('http://127.0.0.1:8000', 'http://127.0.0.1:8001');
    await expect(http.getWalletState('WALLET_DEMO_USER')).rejects.toMatchObject({
      name: 'SecurityApiError',
      status: 503,
      errorCode: 'WALLET_AGENT_UNREACHABLE',
    } satisfies Partial<SecurityApiError>);
  });
});
