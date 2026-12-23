// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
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

  it('keeps main balance separate and refreshes authorised allowance after reservation and reload', async () => {
    let backendAvailableMinor = 600000; // ₹6,000.00
    let backendReservedMinor = 0;
    let localAvailable = '0.00';
    let localPending = '0.00';
    let localSettledOut = '0.00';
    let localAuthorisedAllowance = '0.00';
    let localSubmittedCount = 0;
    let localAllowances: unknown[] = [];
    const reservationRequests: Array<{
      max_total_minor: number;
      max_tx_minor: number;
      idempotency_key: string;
    }> = [];
    let firstFailedIdempotencyKey: string | null = null;
    let failNextReservation = true;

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
      if (url.startsWith('https://clients3.google.com/generate_204')) {
        return new Response(null, { status: 204 });
      }
      if (url.endsWith('/health') && !url.includes('/wallet/')) {
        return jsonRes({ status: 'ok' });
      }
      if (url.endsWith('/wallet/v1/health')) {
        return jsonRes({ status: 'ok' });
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
            authorised_offline_allowance: localAuthorisedAllowance,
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
          authorised_offline_allowance: localAuthorisedAllowance,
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
        });
      }
      if (url.endsWith('/wallet/v1/wallets/wal-aditi-1/allowances/reserve') && method === 'POST') {
        const requestBody = JSON.parse(String(init?.body)) as {
          max_total_minor: number;
          max_tx_minor: number;
          idempotency_key: string;
        };
        if (failNextReservation) {
          failNextReservation = false;
          firstFailedIdempotencyKey = requestBody.idempotency_key;
          return jsonRes({ detail: 'Insufficient available funds' }, 409);
        }
        reservationRequests.push(requestBody);
        const authorised = (requestBody.max_total_minor / 100).toFixed(2);
        const allowance = {
          allowance_id: 'allow-http-1',
          wallet_id: 'wal-aditi-1',
          currency: 'INR',
          authorised_amount: authorised,
          remaining_amount: authorised,
          status: 'ACTIVE',
          issuer_reference: 'issuer-http-1',
          security_proof: '{"signed":true}',
          is_simulated: false,
          issued_at: '2026-12-18T12:05:00Z',
          expires_at: '2026-12-19T12:05:00Z',
          created_at: '2026-12-18T12:05:00Z',
          updated_at: '2026-12-18T12:05:00Z',
        };
        localAllowances = [allowance];
        localAvailable = authorised;
        localAuthorisedAllowance = authorised;
        backendAvailableMinor -= requestBody.max_total_minor;
        backendReservedMinor += requestBody.max_total_minor;
        return jsonRes(allowance, 201);
      }
      if (url.endsWith('/wallet/v1/wallets/wal-aditi-1/allowances')) return jsonRes(localAllowances);
      if (url.endsWith('/wallet/v1/wallets/wal-aditi-1/allowances/sync') && method === 'POST') {
        return jsonRes(localAllowances);
      }
      if (url.endsWith('/wallet/v1/wallets/wal-aditi-1/transactions')) return jsonRes([]);
      if (url.endsWith('/wallet/v1/wallets/wal-aditi-1/transactions/pending')) return jsonRes([]);
      if (url.endsWith('/wallet/v1/wallets/wal-aditi-1/sync/queue')) return jsonRes([]);
      if (url.endsWith('/wallet/v1/wallets/wal-aditi-1/sync/status')) {
        return jsonRes({
          wallet_id: 'wal-aditi-1',
          last_sync_at: null,
          pending_delivery_count: 0,
          pending_sync_count: 0,
          submitted_count: localSubmittedCount,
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
      if (url.includes('/api/v1/wallets/wal-aditi-1/history')) {
        return jsonRes([
          {
            tx_id: 'TXN-BACKEND-HISTORY',
            tx_type: 'OFFLINE_SYNC',
            direction: 'CREDIT',
            counterparty_wallet_id: 'wal-peer',
            amount_minor: 12500,
            currency: 'INR',
            status: 'SETTLED',
            failure_code: null,
            failure_reason: null,
            created_at: '2026-12-18T11:55:00Z',
            settled_at: '2026-12-18T12:00:00Z',
          },
        ]);
      }
      if (url.endsWith('/api/v1/bank/accounts')) return jsonRes([]);
      if (url.endsWith('/wallet/v1/wallets/wal-aditi-1/sync') && method === 'POST') {
        backendReservedMinor -= 15000;
        localAvailable = '1850.00';
        localPending = '0.00';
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
    const { unmount } = render(<App serviceOverride={adapter} />);

    // Renders AuthPage first
    const emailInput = await screen.findByLabelText(/Email Address/i);
    const passwordInput = screen.getByLabelText(/Password/i);
    fireEvent.change(emailInput, { target: { value: 'aditi@example.com' } });
    fireEvent.change(passwordInput, { target: { value: 'StrongPassword123!' } });
    fireEvent.click(screen.getByRole('button', { name: /Sign In to OfflineCash/i }));

    // The main wallet remains separate from offline spending funds.
    await waitFor(() => {
      expect(screen.getByText(/Authoritative Backend Ledger/i)).toBeTruthy();
      expect(screen.getAllByText('₹6,000.00').length).toBeGreaterThanOrEqual(1);
      expect(screen.getAllByText('₹0.00').length).toBeGreaterThanOrEqual(1);
      expect(screen.getByText('TXN-BACKEND-HISTORY')).toBeTruthy();
      const syncPanel = screen.getByLabelText(/Synchronization status/i);
      expect(within(syncPanel).getAllByText(/Not synced yet/i).length).toBeGreaterThan(0);
      expect(within(syncPanel).queryByText('Settled')).toBeNull();
    });

    const walletNavButtons = screen.getAllByRole('button', { name: /Offline Wallet/i });
    fireEvent.click(walletNavButtons[0]!);
    fireEvent.change(await screen.findByLabelText(/Total Allowance/i), {
      target: { value: '2000.00' },
    });
    fireEvent.change(screen.getByLabelText(/Max Per Transaction/i), {
      target: { value: '500.00' },
    });
    fireEvent.click(screen.getByRole('button', { name: /Reserve & Sign Allowance/i }));

    await waitFor(() => {
      expect(screen.getAllByText(/Insufficient available funds/i).length).toBeGreaterThan(0);
    });
    expect(screen.getAllByText('₹0.00').length).toBeGreaterThanOrEqual(1);
    expect(screen.getByText('₹6,000.00')).toBeTruthy();

    fireEvent.click(screen.getByRole('button', { name: /Reserve & Sign Allowance/i }));
    await waitFor(() => {
      expect(screen.getAllByText('₹2,000.00').length).toBeGreaterThanOrEqual(1);
      expect(screen.getByText('₹6,000.00')).toBeTruthy();
    });
    expect(reservationRequests[0]).toMatchObject({
      max_total_minor: 200000,
      max_tx_minor: 50000,
    });
    expect(reservationRequests[0]?.idempotency_key).toBe(firstFailedIdempotencyKey);
    expect(backendAvailableMinor).toBe(400000);
    expect(backendReservedMinor).toBe(200000);

    // Reinitializing the frontend must re-read the persisted allowance and backend balance.
    localSubmittedCount = 1;
    unmount();
    render(<App serviceOverride={adapter} />);
    await waitFor(() => {
      expect(screen.getByText(/Authoritative Backend Ledger/i)).toBeTruthy();
      expect(screen.getAllByText('₹6,000.00').length).toBeGreaterThanOrEqual(1);
      expect(screen.getAllByText('₹2,000.00').length).toBeGreaterThanOrEqual(1);
      expect(screen.getByText('Sync Pending')).toBeTruthy();
    });

    fireEvent.click(screen.getByRole('button', { name: /View All/i }));
    await waitFor(() => {
      expect(screen.getByText('Authoritative Backend History (1)')).toBeTruthy();
      expect(screen.getByText('TXN-BACKEND-HISTORY')).toBeTruthy();
    });
  }, 10000);
});
