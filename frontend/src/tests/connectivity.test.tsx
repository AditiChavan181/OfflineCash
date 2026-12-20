// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { App } from '../App';
import { HttpOfflineCashAdapter } from '../services/httpAdapter';
import { isLocalOrLoopbackUrl, probeExternalInternet } from '../utils/connectivity';

interface LocalTxRecord {
  transaction_id: string;
  sender_wallet_id: string;
  receiver_wallet_id: string;
  amount: string;
  currency: string;
  direction: 'OUTGOING' | 'INCOMING';
  status: 'SIGNED' | 'SETTLED';
  channel: string;
  allowance_id: string;
  sequence_number: number;
  nonce: string;
  signature: string;
  public_key: string;
  payload_hash: string;
  note: string | null;
  created_at: string;
  updated_at: string;
  settled_at: string | null;
}

describe('Internet connectivity detection & offline-to-online auto-sync', () => {
  beforeEach(() => {
    sessionStorage.clear();
    Object.defineProperty(window.navigator, 'onLine', {
      configurable: true,
      value: true,
    });
  });

  afterEach(() => {
    vi.restoreAllMocks();
    cleanup();
  });

  it('never treats localhost or local backend URLs as external internet proof', async () => {
    expect(isLocalOrLoopbackUrl('http://127.0.0.1:8000/health')).toBe(true);
    expect(isLocalOrLoopbackUrl('http://localhost:8001/wallet/v1/health')).toBe(true);
    expect(isLocalOrLoopbackUrl('/api/v1/health')).toBe(true);
    expect(isLocalOrLoopbackUrl('https://clients3.google.com/generate_204')).toBe(false);

    const fetchSpy = vi.fn(async () => new Response('ok', { status: 200 }));
    vi.stubGlobal('fetch', fetchSpy);

    const localhostResult = await probeExternalInternet({
      url: 'http://127.0.0.1:8000/health',
      timeoutMs: 500,
    });
    expect(localhostResult).toBe(false);
    expect(fetchSpy).not.toHaveBeenCalled();

    const externalResult = await probeExternalInternet({
      url: 'https://clients3.google.com/generate_204',
      timeoutMs: 500,
    });
    expect(externalResult).toBe(true);
    expect(fetchSpy).toHaveBeenCalledTimes(1);

    // Timeout / aborted probe fails gracefully
    vi.stubGlobal(
      'fetch',
      vi.fn(
        (_input: RequestInfo | URL, init?: RequestInit) =>
          new Promise<Response>((_resolve, reject) => {
            init?.signal?.addEventListener('abort', () => {
              reject(new DOMException('Aborted', 'AbortError'));
            });
          })
      )
    );
    const timedOut = await probeExternalInternet({
      url: 'https://clients3.google.com/generate_204',
      timeoutMs: 30,
    });
    expect(timedOut).toBe(false);
  });

  it('shows Offline when Wi-Fi is disconnected despite navigator.onLine === true and local backend reachable', async () => {
    sessionStorage.setItem(
      'offlinecash.session.tokens.v1',
      JSON.stringify({ access_token: 'access-1', refresh_token: 'refresh-1' })
    );

    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const method = (init?.method ?? 'GET').toUpperCase();
      const jsonRes = (data: unknown, status = 200) =>
        new Response(JSON.stringify(data), {
          status,
          headers: { 'Content-Type': 'application/json' },
        });

      // Simulate disconnected Wi-Fi / no external internet even though navigator.onLine === true
      if (url.startsWith('https://clients3.google.com/generate_204')) {
        throw new TypeError('Failed to fetch');
      }

      // Simulate local backend AND local wallet agent BOTH reachable
      if (url.endsWith('/health') && !url.includes('/wallet/')) {
        return jsonRes({ status: 'ok' });
      }
      if (url.endsWith('/wallet/v1/health')) {
        return jsonRes({ status: 'ok' });
      }
      if (url.endsWith('/api/v1/auth/me')) {
        return jsonRes({
          id: 'usr-1',
          email: 'aditi@example.com',
          phone: null,
          full_name: 'Aditi Sharma',
          role: 'USER',
          status: 'ACTIVE',
          created_at: '2026-12-18T10:00:00Z',
        });
      }
      if (url.endsWith('/wallet/v1/session')) {
        return jsonRes({ authenticated: true, issuer_keys_cached: 1 });
      }
      if (url.endsWith('/api/v1/wallets') && method === 'GET') {
        return jsonRes([
          {
            id: 'wal-wifi-test',
            user_id: 'usr-1',
            currency: 'INR',
            status: 'ACTIVE',
            available_minor: 50000,
            reserved_minor: 20000,
            ledger_balance_minor: 70000,
            next_allowance_epoch: 1,
            created_at: '2026-12-18T10:00:00Z',
            updated_at: '2026-12-18T10:00:00Z',
          },
        ]);
      }
      if (url.endsWith('/wallet/v1/wallets') && method === 'POST') {
        return jsonRes({
          wallet_id: 'wal-wifi-test',
          owner_id: 'Aditi Sharma',
          device_id: 'dev-1',
          currency: 'INR',
          authorised_offline_allowance: '200.00',
          available_offline_balance: '200.00',
          total_offline_spending: '0.00',
          total_incoming_provisional: '0.00',
          total_outgoing_pending: '0.00',
          settled_incoming_total: '0.00',
          settled_outgoing_total: '0.00',
          status: 'ACTIVE',
          last_sync_at: null,
          version: 1,
          created_at: '2026-12-18T10:00:00Z',
          updated_at: '2026-12-18T10:00:00Z',
        });
      }
      if (url.endsWith('/wallet/v1/wallets/wal-wifi-test/device')) {
        return jsonRes({
          device_id: 'dev-1',
          wallet_id: 'wal-wifi-test',
          kid: 'ed25519_1',
          public_key_b64: 'PUBKEY',
          fingerprint_hash: 'a'.repeat(64),
          status: 'ACTIVE',
        });
      }
      if (url.endsWith('/wallet/v1/wallets/wal-wifi-test')) {
        return jsonRes({
          wallet_id: 'wal-wifi-test',
          owner_id: 'Aditi Sharma',
          device_id: 'dev-1',
          currency: 'INR',
          authorised_offline_allowance: '200.00',
          available_offline_balance: '200.00',
          total_offline_spending: '0.00',
          total_incoming_provisional: '0.00',
          total_outgoing_pending: '0.00',
          settled_incoming_total: '0.00',
          settled_outgoing_total: '0.00',
          status: 'ACTIVE',
          last_sync_at: null,
          version: 1,
          created_at: '2026-12-18T10:00:00Z',
          updated_at: '2026-12-18T10:00:00Z',
        });
      }
      if (url.endsWith('/wallet/v1/wallets/wal-wifi-test/allowances')) return jsonRes([]);
      if (url.endsWith('/wallet/v1/wallets/wal-wifi-test/transactions')) return jsonRes([]);
      if (url.endsWith('/wallet/v1/wallets/wal-wifi-test/transactions/pending')) return jsonRes([]);
      if (url.endsWith('/wallet/v1/wallets/wal-wifi-test/sync/queue')) return jsonRes([]);
      if (url.endsWith('/wallet/v1/wallets/wal-wifi-test/sync/status')) {
        return jsonRes({
          wallet_id: 'wal-wifi-test',
          last_sync_at: null,
          pending_delivery_count: 0,
          pending_sync_count: 0,
          submitted_count: 0,
          failed_sync_count: 0,
          awaiting_validation_count: 0,
          incoming_provisional_count: 0,
          disputed_count: 0,
        });
      }
      return jsonRes({ detail: `Unhandled ${method} ${url}` }, 404);
    });

    vi.stubGlobal('fetch', fetchMock);
    const adapter = new HttpOfflineCashAdapter('http://127.0.0.1:8000', 'http://127.0.0.1:8001');
    render(
      <App
        serviceOverride={adapter}
        connectivityConfig={{ checkIntervalMs: 5000, timeoutMs: 300 }}
      />
    );

    await waitFor(() => {
      expect(screen.getAllByText('₹200.00').length).toBeGreaterThanOrEqual(1);
    });

    // navigator.onLine is still true, and localhost backend responded 200, yet indicator MUST show Offline
    expect(window.navigator.onLine).toBe(true);
    expect(screen.getAllByText('Offline Mode').length).toBeGreaterThanOrEqual(1);
    expect(screen.getByText(/Internet: Offline/i)).toBeTruthy();
    expect(screen.getByText(/Wallet Agent: Ready/i)).toBeTruthy();
    expect(screen.getByText(/Backend: Reachable/i)).toBeTruthy();
    expect(screen.getByRole('button', { name: /Offline \(Sync Paused\)/i })).toHaveProperty(
      'disabled',
      true
    );
  });

  it('creates and persists offline transactions while offline, then auto-syncs safely when internet returns', async () => {
    sessionStorage.setItem(
      'offlinecash.session.tokens.v1',
      JSON.stringify({ access_token: 'access-1', refresh_token: 'refresh-1' })
    );
    sessionStorage.setItem(
      'offlinecash.session.meta.v1',
      JSON.stringify({
        user: {
          id: 'usr-1',
          email: 'aditi@example.com',
          phone: null,
          full_name: 'Aditi Sharma',
          role: 'USER',
          status: 'ACTIVE',
          created_at: '2026-12-18T10:00:00Z',
        },
        walletId: 'wal-offline-sync',
      })
    );

    let internetUp = false;
    let syncCallCount = 0;
    const localTxs: LocalTxRecord[] = [];
    let backendReservedMinor = 30000;
    const backendAvailableMinor = 100000;

    const currentAvailableStr = () => {
      const pendingMinusSettled = localTxs
        .filter((t) => t.status === 'SIGNED' || t.status === 'SETTLED')
        .reduce((acc, t) => acc + Math.round(Number(t.amount) * 100), 0);
      return ((30000 - pendingMinusSettled) / 100).toFixed(2);
    };

    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const method = (init?.method ?? 'GET').toUpperCase();
      const jsonRes = (data: unknown, status = 200) =>
        new Response(JSON.stringify(data), {
          status,
          headers: { 'Content-Type': 'application/json' },
        });

      if (url.startsWith('https://clients3.google.com/generate_204')) {
        if (!internetUp) {
          throw new TypeError('No internet route');
        }
        return new Response(null, { status: 204 });
      }

      // Local wallet agent ALWAYS available even when internetUp is false
      if (url.endsWith('/wallet/v1/health')) {
        return jsonRes({ status: 'ok' });
      }
      if (url.endsWith('/wallet/v1/session')) {
        return jsonRes({ authenticated: true, issuer_keys_cached: 1 });
      }
      if (url.endsWith('/wallet/v1/wallets/wal-offline-sync/device')) {
        return jsonRes({
          device_id: 'dev-1',
          wallet_id: 'wal-offline-sync',
          kid: 'ed25519_1',
          public_key_b64: 'PUBKEY',
          fingerprint_hash: 'a'.repeat(64),
          status: 'ACTIVE',
        });
      }
      if (url.endsWith('/wallet/v1/wallets/wal-offline-sync') && method === 'GET') {
        const pendingTotal = localTxs
          .filter((t) => t.status === 'SIGNED')
          .reduce((acc, t) => acc + Number(t.amount), 0)
          .toFixed(2);
        const settledTotal = localTxs
          .filter((t) => t.status === 'SETTLED')
          .reduce((acc, t) => acc + Number(t.amount), 0)
          .toFixed(2);
        const spendingTotal = (Number(pendingTotal) + Number(settledTotal)).toFixed(2);
        return jsonRes({
          wallet_id: 'wal-offline-sync',
          owner_id: 'Aditi Sharma',
          device_id: 'dev-1',
          currency: 'INR',
          authorised_offline_allowance: '300.00',
          available_offline_balance: currentAvailableStr(),
          total_offline_spending: spendingTotal,
          total_incoming_provisional: '0.00',
          total_outgoing_pending: pendingTotal,
          settled_incoming_total: '0.00',
          settled_outgoing_total: settledTotal,
          status: 'ACTIVE',
          last_sync_at: syncCallCount > 0 ? '2026-12-18T12:05:00Z' : null,
          version: 1 + localTxs.length,
          created_at: '2026-12-18T10:00:00Z',
          updated_at: '2026-12-18T10:00:00Z',
        });
      }
      if (url.endsWith('/wallet/v1/wallets/wal-offline-sync/allowances')) {
        return jsonRes([
          {
            allowance_id: 'ALW-1',
            wallet_id: 'wal-offline-sync',
            device_id: 'dev-1',
            authorised_amount: '300.00',
            remaining_amount: currentAvailableStr(),
            spent_amount: localTxs
              .reduce((acc, t) => acc + Number(t.amount), 0)
              .toFixed(2),
            max_tx_amount: '250.00',
            currency: 'INR',
            status: 'ACTIVE',
            issued_at: '2026-12-18T10:00:00Z',
            expires_at: '2026-12-20T10:00:00Z',
            epoch: 1,
            issuer_signature: 'SIG',
          },
        ]);
      }
      if (url.endsWith('/wallet/v1/transactions/outgoing') && method === 'POST') {
        const body = JSON.parse(String(init?.body ?? '{}')) as {
          receiver_wallet_id: string;
          amount: string;
          note?: string;
        };
        const createdTx: LocalTxRecord = {
          transaction_id: `TXN-OFF-${localTxs.length + 1}`,
          sender_wallet_id: 'wal-offline-sync',
          receiver_wallet_id: body.receiver_wallet_id,
          amount: Number(body.amount).toFixed(2),
          currency: 'INR',
          direction: 'OUTGOING',
          status: 'SIGNED', // Local wallet MUST NOT settle locally
          channel: 'QR',
          allowance_id: 'ALW-1',
          sequence_number: localTxs.length + 1,
          nonce: 'nonce-1',
          signature: 'sig-1',
          public_key: 'PUBKEY',
          payload_hash: 'hash-1',
          note: body.note ?? null,
          created_at: '2026-12-18T11:00:00Z',
          updated_at: '2026-12-18T11:00:00Z',
          settled_at: null,
        };
        localTxs.push(createdTx);
        return jsonRes({
          transaction: createdTx,
          signed_payload: {
            transaction_id: createdTx.transaction_id,
            sender_wallet_id: createdTx.sender_wallet_id,
            receiver_wallet_id: createdTx.receiver_wallet_id,
            amount: createdTx.amount,
            currency: 'INR',
            allowance_id: 'ALW-1',
            sequence_number: createdTx.sequence_number,
            nonce: createdTx.nonce,
            timestamp: createdTx.created_at,
            signature: createdTx.signature,
            public_key: createdTx.public_key,
          },
        });
      }
      if (url.endsWith('/wallet/v1/wallets/wal-offline-sync/transactions')) {
        return jsonRes(localTxs);
      }
      if (url.endsWith('/wallet/v1/wallets/wal-offline-sync/transactions/pending')) {
        return jsonRes(localTxs.filter((t) => t.status === 'SIGNED'));
      }
      if (url.endsWith('/wallet/v1/wallets/wal-offline-sync/sync/queue')) {
        return jsonRes([]);
      }
      if (url.endsWith('/wallet/v1/wallets/wal-offline-sync/sync/status')) {
        const pendingCount = localTxs.filter((t) => t.status === 'SIGNED').length;
        return jsonRes({
          wallet_id: 'wal-offline-sync',
          last_sync_at: syncCallCount > 0 ? '2026-12-18T12:05:00Z' : null,
          pending_delivery_count: 0,
          pending_sync_count: pendingCount,
          submitted_count: 0,
          failed_sync_count: 0,
          awaiting_validation_count: 0,
          incoming_provisional_count: 0,
          disputed_count: 0,
        });
      }
      if (url.includes('/transactions/TXN-OFF-') && url.includes('/envelope')) {
        const tx = localTxs[0]!;
        return jsonRes({
          envelope_id: 'ENV-1',
          channel: 'QR',
          payload: {
            transaction_id: tx.transaction_id,
            sender_wallet_id: tx.sender_wallet_id,
            receiver_wallet_id: tx.receiver_wallet_id,
            amount: tx.amount,
            currency: 'INR',
            allowance_id: 'ALW-1',
            sequence_number: tx.sequence_number,
            nonce: tx.nonce,
            timestamp: tx.created_at,
            signature: tx.signature,
            public_key: tx.public_key,
          },
          created_at: tx.created_at,
        });
      }

      // Remote backend unreachable until internetUp === true
      if (!internetUp) {
        throw new TypeError('Network unreachable');
      }

      if (url.endsWith('/health') && !url.includes('/wallet/')) {
        return jsonRes({ status: 'ok' });
      }
      if (url.endsWith('/api/v1/auth/me')) {
        return jsonRes({
          id: 'usr-1',
          email: 'aditi@example.com',
          phone: null,
          full_name: 'Aditi Sharma',
          role: 'USER',
          status: 'ACTIVE',
          created_at: '2026-12-18T10:00:00Z',
        });
      }
      if (url.endsWith('/api/v1/wallets/wal-offline-sync/balance')) {
        return jsonRes({
          wallet_id: 'wal-offline-sync',
          currency: 'INR',
          available_minor: backendAvailableMinor,
          reserved_minor: backendReservedMinor,
          ledger_balance_minor: backendAvailableMinor + backendReservedMinor,
          status: 'ACTIVE',
          updated_at: '2026-12-18T12:05:00Z',
        });
      }
      if (url.includes('/api/v1/wallets/wal-offline-sync/history')) {
        return jsonRes([]);
      }
      if (url.endsWith('/api/v1/bank/accounts')) {
        return jsonRes([]);
      }
      if (url.endsWith('/wallet/v1/wallets/wal-offline-sync/sync') && method === 'POST') {
        syncCallCount += 1;
        // Backend settles pending outgoing TXN
        for (const tx of localTxs) {
          if (tx.status === 'SIGNED') {
            tx.status = 'SETTLED';
            tx.settled_at = '2026-12-18T12:05:00Z';
            backendReservedMinor -= Math.round(Number(tx.amount) * 100);
          }
        }
        return jsonRes({
          batch_id: 'BATCH-AUTO-1',
          wallet_id: 'wal-offline-sync',
          processed_at: '2026-12-18T12:05:00Z',
          results: localTxs.map((tx) => ({
            transaction_id: tx.transaction_id,
            status: 'SETTLED',
            backend_reference: `ref-${tx.transaction_id}`,
            reason: null,
            release_allowance: false,
            settled_at: tx.settled_at,
          })),
          new_allowances: [],
        });
      }
      return jsonRes({ detail: `Unhandled ${method} ${url}` }, 404);
    });

    vi.stubGlobal('fetch', fetchMock);
    const adapter = new HttpOfflineCashAdapter('http://127.0.0.1:8000', 'http://127.0.0.1:8001');
    render(
      <App
        serviceOverride={adapter}
        connectivityConfig={{ checkIntervalMs: 500, timeoutMs: 250 }}
      />
    );

    // Offline session restores from cached metadata + local wallet agent even without internet
    await waitFor(() => {
      expect(screen.getAllByText('₹300.00').length).toBeGreaterThanOrEqual(1);
    });
    expect(screen.getAllByText('Offline Mode').length).toBeGreaterThanOrEqual(1);

    // Create an offline transaction while internet is down
    fireEvent.click(screen.getAllByRole('button', { name: /Send Money/i })[0]!);
    const recipientInput = await screen.findByLabelText(/Recipient Wallet ID/i);
    const amountInput = screen.getByLabelText(/Amount \(INR\)/i);
    fireEvent.change(recipientInput, { target: { value: 'WALLET_COFFEE' } });
    fireEvent.change(amountInput, { target: { value: '50.00' } });
    fireEvent.click(screen.getByRole('button', { name: /Review Payment/i }));

    const confirmBtn = await screen.findByRole('button', { name: /Confirm & Sign Payment/i });
    fireEvent.click(confirmBtn);

    await waitFor(() => {
      expect(screen.getByText(/Offline Voucher Signed/i)).toBeTruthy();
      expect(screen.getByText(/Ask the recipient to scan this voucher QR/i)).toBeTruthy();
    });

    // Transaction persisted locally as SIGNED, NEVER settled locally
    expect(localTxs).toHaveLength(1);
    expect(localTxs[0]?.status).toBe('SIGNED');
    expect(syncCallCount).toBe(0);

    // Restore internet -> next probe switches UI to Online AND auto-syncs pending transaction
    internetUp = true;

    await waitFor(
      () => {
        expect(screen.getAllByText('Online').length).toBeGreaterThanOrEqual(1);
        expect(syncCallCount).toBe(1);
        expect(localTxs[0]?.status).toBe('SETTLED');
      },
      { timeout: 3000 }
    );
  });

  it('does not mark transactions settled on sync failure and retries automatically after intermittent outage', async () => {
    sessionStorage.setItem(
      'offlinecash.session.tokens.v1',
      JSON.stringify({ access_token: 'access-1', refresh_token: 'refresh-1' })
    );
    sessionStorage.setItem(
      'offlinecash.session.meta.v1',
      JSON.stringify({
        user: {
          id: 'usr-1',
          email: 'aditi@example.com',
          phone: null,
          full_name: 'Aditi Sharma',
          role: 'USER',
          status: 'ACTIVE',
          created_at: '2026-12-18T10:00:00Z',
        },
        walletId: 'wal-retry',
      })
    );

    let internetUp = false;
    let failFirstSync = true;
    let syncAttempts = 0;
    const localTx: LocalTxRecord = {
      transaction_id: 'TXN-RETRY-1',
      sender_wallet_id: 'wal-retry',
      receiver_wallet_id: 'WALLET_SHOP',
      amount: '75.00',
      currency: 'INR',
      direction: 'OUTGOING',
      status: 'SIGNED',
      channel: 'QR',
      allowance_id: 'ALW-1',
      sequence_number: 1,
      nonce: 'n1',
      signature: 's1',
      public_key: 'PUB',
      payload_hash: 'h1',
      note: null,
      created_at: '2026-12-18T10:00:00Z',
      updated_at: '2026-12-18T10:00:00Z',
      settled_at: null,
    };

    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const method = (init?.method ?? 'GET').toUpperCase();
      const jsonRes = (data: unknown, status = 200) =>
        new Response(JSON.stringify(data), {
          status,
          headers: { 'Content-Type': 'application/json' },
        });

      if (url.startsWith('https://clients3.google.com/generate_204')) {
        if (!internetUp) throw new TypeError('Offline');
        return new Response(null, { status: 204 });
      }
      if (url.endsWith('/wallet/v1/health')) return jsonRes({ status: 'ok' });
      if (url.endsWith('/wallet/v1/session')) return jsonRes({ authenticated: true, issuer_keys_cached: 1 });
      if (url.endsWith('/wallet/v1/wallets/wal-retry/device')) {
        return jsonRes({
          device_id: 'dev-1',
          wallet_id: 'wal-retry',
          kid: 'k1',
          public_key_b64: 'PUB',
          fingerprint_hash: 'a'.repeat(64),
          status: 'ACTIVE',
        });
      }
      if (url.endsWith('/wallet/v1/wallets/wal-retry') && method === 'GET') {
        return jsonRes({
          wallet_id: 'wal-retry',
          owner_id: 'Aditi Sharma',
          device_id: 'dev-1',
          currency: 'INR',
          authorised_offline_allowance: '300.00',
          available_offline_balance: '225.00',
          total_offline_spending: '75.00',
          total_incoming_provisional: '0.00',
          total_outgoing_pending: localTx.status === 'SIGNED' ? '75.00' : '0.00',
          settled_incoming_total: '0.00',
          settled_outgoing_total: localTx.status === 'SETTLED' ? '75.00' : '0.00',
          status: 'ACTIVE',
          last_sync_at: localTx.settled_at,
          version: 2,
          created_at: '2026-12-18T10:00:00Z',
          updated_at: '2026-12-18T10:00:00Z',
        });
      }
      if (url.endsWith('/wallet/v1/wallets/wal-retry/allowances')) return jsonRes([]);
      if (url.endsWith('/wallet/v1/wallets/wal-retry/transactions')) return jsonRes([localTx]);
      if (url.endsWith('/wallet/v1/wallets/wal-retry/transactions/pending')) {
        return jsonRes(localTx.status === 'SIGNED' ? [localTx] : []);
      }
      if (url.endsWith('/wallet/v1/wallets/wal-retry/sync/queue')) return jsonRes([]);
      if (url.endsWith('/wallet/v1/wallets/wal-retry/sync/status')) {
        return jsonRes({
          wallet_id: 'wal-retry',
          last_sync_at: localTx.settled_at,
          pending_delivery_count: 0,
          pending_sync_count: localTx.status === 'SIGNED' ? 1 : 0,
          submitted_count: 0,
          failed_sync_count: 0,
          awaiting_validation_count: 0,
          incoming_provisional_count: 0,
          disputed_count: 0,
        });
      }

      if (!internetUp) throw new TypeError('No internet');
      if (url.endsWith('/health') && !url.includes('/wallet/')) {
        if (failFirstSync && syncAttempts === 0) return jsonRes({ status: 'ok' });
        return jsonRes({ status: 'ok' });
      }
      if (url.endsWith('/api/v1/wallets/wal-retry/balance')) {
        return jsonRes({
          wallet_id: 'wal-retry',
          currency: 'INR',
          available_minor: 100000,
          reserved_minor: localTx.status === 'SETTLED' ? 22500 : 30000,
          ledger_balance_minor: localTx.status === 'SETTLED' ? 122500 : 130000,
          status: 'ACTIVE',
          updated_at: '2026-12-18T12:10:00Z',
        });
      }
      if (url.includes('/api/v1/wallets/wal-retry/history')) return jsonRes([]);
      if (url.endsWith('/api/v1/bank/accounts')) return jsonRes([]);
      if (url.endsWith('/wallet/v1/wallets/wal-retry/sync') && method === 'POST') {
        syncAttempts += 1;
        if (failFirstSync) {
          failFirstSync = false;
          return jsonRes(
            { error_code: 'BACKEND_SYNC_TIMEOUT', message: 'Upstream backend temporarily unavailable' },
            503
          );
        }
        localTx.status = 'SETTLED';
        localTx.settled_at = '2026-12-18T12:10:00Z';
        return jsonRes({
          batch_id: 'BATCH-RETRY-2',
          wallet_id: 'wal-retry',
          processed_at: '2026-12-18T12:10:00Z',
          results: [
            {
              transaction_id: 'TXN-RETRY-1',
              status: 'SETTLED',
              backend_reference: 'ref-retry-1',
              reason: null,
              release_allowance: false,
              settled_at: localTx.settled_at,
            },
          ],
          new_allowances: [],
        });
      }
      return jsonRes({ detail: `Unhandled ${method} ${url}` }, 404);
    });

    vi.stubGlobal('fetch', fetchMock);
    const adapter = new HttpOfflineCashAdapter('http://127.0.0.1:8000', 'http://127.0.0.1:8001');
    const { unmount } = render(
      <App
        serviceOverride={adapter}
        connectivityConfig={{ checkIntervalMs: 500, timeoutMs: 250 }}
      />
    );

    await waitFor(() => {
      expect(screen.getByText('₹225.00')).toBeTruthy();
    });

    // Bring internet online: first sync attempt returns 503, tx MUST stay SIGNED
    internetUp = true;
    await waitFor(() => expect(syncAttempts).toBe(1), { timeout: 3000 });
    expect(localTx.status).toBe('SIGNED');

    // On subsequent health recovery check, auto-sync retries once and settles
    await waitFor(
      () => {
        expect(syncAttempts).toBe(2);
        expect(localTx.status).toBe('SETTLED');
      },
      { timeout: 3000 }
    );

    const callsBeforeUnmount = fetchMock.mock.calls.length;
    unmount();
    await new Promise((r) => setTimeout(r, 600));
    expect(fetchMock.mock.calls.length).toBe(callsBeforeUnmount);
  });
});
