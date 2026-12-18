// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { App } from '../App';
import { HttpOfflineCashAdapter } from '../services/httpAdapter';

describe('OfflineCash HTTP mode UI integration (with stubbed fetch)', () => {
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

  it('signs in, initializes wallet, and displays updated authoritative backend balance after sync', async () => {
    let backendAvailableMinor = 100000; // ₹1,000.00
    let backendReservedMinor = 30000;   // ₹300.00
    let localAvailable = '300.00';
    let localPending = '0.00';
    let localSettledOut = '0.00';
    let synced = false;

    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const method = (init?.method ?? 'GET').toUpperCase();

      const jsonRes = (data: unknown, status = 200) =>
        new Response(JSON.stringify(data), {
          status,
          headers: { 'Content-Type': 'application/json' },
        });

      if (url.endsWith('/api/v1/auth/login') && method === 'POST') {
        return jsonRes({
          access_token: 'access-token-123',
          refresh_token: 'refresh-token-123',
          token_type: 'bearer',
          expires_in_seconds: 1800,
          user: {
            id: 'usr-1',
            email: 'aditi@example.com',
            phone: null,
            full_name: 'Aditi Sharma',
            role: 'USER',
            status: 'ACTIVE',
            created_at: '2026-12-18T10:00:00Z',
          },
        });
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
            id: 'wal-aditi-1',
            user_id: 'usr-1',
            currency: 'INR',
            status: 'ACTIVE',
            available_minor: backendAvailableMinor,
            reserved_minor: backendReservedMinor,
            ledger_balance_minor: backendAvailableMinor + backendReservedMinor,
            next_allowance_epoch: 2,
            created_at: '2026-12-18T10:00:00Z',
            updated_at: '2026-12-18T10:00:00Z',
          },
        ]);
      }
      if (url.endsWith('/wallet/v1/wallets') && method === 'POST') {
        return jsonRes(
          {
            wallet_id: 'wal-aditi-1',
            owner_id: 'Aditi Sharma',
            device_id: 'dev-aditi-1',
            currency: 'INR',
            authorised_offline_allowance: '300.00',
            available_offline_balance: localAvailable,
            total_offline_spending: '0.00',
            total_incoming_provisional: '0.00',
            total_outgoing_pending: localPending,
            settled_incoming_total: '0.00',
            settled_outgoing_total: localSettledOut,
            status: 'ACTIVE',
            last_sync_at: null,
            version: 1,
            created_at: '2026-12-18T10:00:00Z',
            updated_at: '2026-12-18T10:00:00Z',
          },
          200
        );
      }
      if (url.endsWith('/wallet/v1/wallets/wal-aditi-1/device')) {
        return jsonRes({
          device_id: 'dev-aditi-1',
          wallet_id: 'wal-aditi-1',
          kid: 'ed25519_abc123',
          public_key_b64: 'PUBKEY',
          fingerprint_hash: 'a'.repeat(64),
          status: 'ACTIVE',
        });
      }
      if (url.endsWith('/wallet/v1/wallets/wal-aditi-1')) {
        return jsonRes({
          wallet_id: 'wal-aditi-1',
          owner_id: 'Aditi Sharma',
          device_id: 'dev-aditi-1',
          currency: 'INR',
          authorised_offline_allowance: '300.00',
          available_offline_balance: localAvailable,
          total_offline_spending: '0.00',
          total_incoming_provisional: '0.00',
          total_outgoing_pending: localPending,
          settled_incoming_total: '0.00',
          settled_outgoing_total: localSettledOut,
          status: 'ACTIVE',
          last_sync_at: synced ? '2026-12-18T12:00:00Z' : null,
          version: 1,
          created_at: '2026-12-18T10:00:00Z',
          updated_at: '2026-12-18T10:00:00Z',
        });
      }
      if (url.endsWith('/wallet/v1/wallets/wal-aditi-1/allowances')) return jsonRes([]);
      if (url.endsWith('/wallet/v1/wallets/wal-aditi-1/transactions')) return jsonRes([]);
      if (url.endsWith('/wallet/v1/wallets/wal-aditi-1/transactions/pending')) return jsonRes([]);
      if (url.endsWith('/wallet/v1/wallets/wal-aditi-1/sync/queue')) return jsonRes([]);
      if (url.endsWith('/wallet/v1/wallets/wal-aditi-1/sync/status')) {
        return jsonRes({
          wallet_id: 'wal-aditi-1',
          last_sync_at: synced ? '2026-12-18T12:00:00Z' : null,
          pending_delivery_count: 0,
          pending_sync_count: synced ? 0 : 1,
          submitted_count: 0,
          failed_sync_count: 0,
          awaiting_validation_count: 0,
          incoming_provisional_count: 0,
          disputed_count: 0,
        });
      }
      if (url.endsWith('/api/v1/wallets/wal-aditi-1/balance')) {
        return jsonRes({
          wallet_id: 'wal-aditi-1',
          currency: 'INR',
          available_minor: backendAvailableMinor,
          reserved_minor: backendReservedMinor,
          ledger_balance_minor: backendAvailableMinor + backendReservedMinor,
          status: 'ACTIVE',
          updated_at: '2026-12-18T12:00:00Z',
        });
      }
      if (url.includes('/api/v1/wallets/wal-aditi-1/history')) return jsonRes([]);
      if (url.endsWith('/api/v1/bank/accounts')) return jsonRes([]);
      if (url.endsWith('/wallet/v1/wallets/wal-aditi-1/sync') && method === 'POST') {
        synced = true;
        backendReservedMinor = 15000; // ₹150.00 left reserved after ₹150.00 settled
        localAvailable = '150.00';
        localSettledOut = '150.00';
        return jsonRes({
          batch_id: 'BATCH-1',
          wallet_id: 'wal-aditi-1',
          processed_at: '2026-12-18T12:00:00Z',
          results: [
            {
              transaction_id: 'TXN-1',
              status: 'SETTLED',
              backend_reference: 'hash-1',
              reason: null,
              release_allowance: false,
              settled_at: '2026-12-18T12:00:00Z',
            },
          ],
          new_allowances: [],
        });
      }
      return jsonRes({ detail: `Unhandled ${method} ${url}` }, 404);
    });

    vi.stubGlobal('fetch', fetchMock);
    const adapter = new HttpOfflineCashAdapter('http://127.0.0.1:8000', 'http://127.0.0.1:8001');
    render(<App serviceOverride={adapter} />);

    // Renders AuthPage first
    const emailInput = await screen.findByLabelText(/Email Address/i);
    const passwordInput = screen.getByLabelText(/Password/i);
    fireEvent.change(emailInput, { target: { value: 'aditi@example.com' } });
    fireEvent.change(passwordInput, { target: { value: 'StrongPassword123!' } });
    fireEvent.click(screen.getByRole('button', { name: /Sign In to OfflineCash/i }));

    // Dashboard shows authoritative backend ledger card & balances
    await waitFor(() => {
      expect(screen.getByText(/Authoritative Backend Ledger/i)).toBeTruthy();
      expect(screen.getByText('₹1,000.00')).toBeTruthy();
      expect(screen.getAllByText('₹300.00').length).toBeGreaterThanOrEqual(1);
    });

    // Trigger Sync Now -> backend reserved updates from ₹300.00 to ₹150.00
    const syncBtn = screen.getByRole('button', { name: /Sync Now/i });
    fireEvent.click(syncBtn);

    await waitFor(() => {
      expect(screen.getAllByText('₹150.00').length).toBeGreaterThanOrEqual(1);
    });
  });
});
