// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it } from 'vitest';
import { App } from '../App';
import { MockOfflineCashAdapter, type StorageLike } from '../services/mockAdapter';

function createMemoryStorage(): StorageLike {
  const map = new Map<string, string>();
  return {
    getItem: (k) => map.get(k) ?? null,
    setItem: (k, v) => {
      map.set(k, v);
    },
    removeItem: (k) => {
      map.delete(k);
    },
  };
}

describe('OfflineCash UI navigation and mock payment flows', () => {
  beforeEach(() => {
    Object.defineProperty(window.navigator, 'onLine', {
      configurable: true,
      value: true,
    });
  });

  afterEach(() => {
    cleanup();
  });

  it('navigates across screens and completes send, provisional confirm, and sync flows', async () => {
    const mock = new MockOfflineCashAdapter({ storage: createMemoryStorage(), seedDemo: true });
    render(<App serviceOverride={mock} />);

    // Home Dashboard loads initial simulated balances
    await waitFor(() => {
      expect(screen.getByText('₹1,750.00')).toBeTruthy();
    });
    expect(screen.getByText(/Simulated Prototype Data/i)).toBeTruthy();

    // Navigate to Send Money via sidebar button
    const sendNavButtons = screen.getAllByRole('button', { name: /Send Money/i });
    fireEvent.click(sendNavButtons[0]!);

    const recipientInput = await screen.findByLabelText(/Recipient Wallet ID/i);
    const amountInput = screen.getByLabelText(/Amount \(INR\)/i);

    fireEvent.change(recipientInput, { target: { value: 'WALLET_BOOKSTORE' } });
    fireEvent.change(amountInput, { target: { value: '100.00' } });
    fireEvent.click(screen.getByRole('button', { name: /Review Payment/i }));

    // Confirm step
    const confirmBtn = await screen.findByRole('button', { name: /Confirm & Sign Payment/i });
    fireEvent.click(confirmBtn);

    // Result step
    await waitFor(() => {
      expect(screen.getByText(/Offline Voucher Signed/i)).toBeTruthy();
    });

    // Navigate to Receive Money and confirm provisional incoming payment
    const receiveButtons = screen.getAllByRole('button', { name: /Receive Money/i });
    fireEvent.click(receiveButtons[0]!);

    const confirmIncomingBtn = await screen.findByRole('button', { name: /^Confirm$/i });
    fireEvent.click(confirmIncomingBtn);

    await waitFor(() => {
      expect(screen.getByText(/Offline Accepted/i)).toBeTruthy();
    });

    // Navigate to Offline Wallet and verify provisional funds did NOT become spendable
    const walletNavButtons = screen.getAllByRole('button', { name: /Offline Wallet/i });
    fireEvent.click(walletNavButtons[0]!);

    await waitFor(() => {
      // 1750.00 - 100.00 = 1650.00 (confirmed incoming 150.00 must remain provisional)
      expect(screen.getAllByText('₹1,650.00').length).toBeGreaterThanOrEqual(1);
    });

    // Navigate to Sync Centre and synchronize
    const syncNavButtons = screen.getAllByRole('button', { name: /Sync Centre/i });
    fireEvent.click(syncNavButtons[0]!);

    const syncNowBtn = await screen.findByRole('button', { name: /Manual Sync Now/i });
    fireEvent.click(syncNowBtn);

    await waitFor(() => {
      expect(screen.getByText(/processed 3 transaction\(s\)/i)).toBeTruthy();
    });

    // Navigate to Transaction History and verify settled items appear
    const historyNavButtons = screen.getAllByRole('button', { name: /History/i });
    fireEvent.click(historyNavButtons[0]!);

    await waitFor(() => {
      expect(screen.getAllByText(/WALLET_BOOKSTORE/i).length).toBeGreaterThan(0);
    });

    // Navigate to QR Scanner and test graceful fallback payload validation
    const scanNavButtons = screen.getAllByRole('button', { name: /Scan QR/i });
    fireEvent.click(scanNavButtons[0]!);

    const rawPayload = await screen.findByLabelText(/Paste QR JSON/i);
    fireEvent.change(rawPayload, {
      target: {
        value: JSON.stringify({
          type: 'OFFLINECASH_PAYMENT_REQUEST',
          wallet_id: 'WALLET_ADITI',
          currency: 'INR',
          amount: '180.00',
        }),
      },
    });
    fireEvent.click(screen.getByRole('button', { name: /Validate Payload/i }));
    await waitFor(() => {
      expect(screen.getByText(/Payment Request QR Detected/i)).toBeTruthy();
    });

    // Navigate to Profile & Settings and toggle offline simulation
    const profileNavButtons = screen.getAllByRole('button', { name: /Profile/i });
    fireEvent.click(profileNavButtons[0]!);

    const offlineSwitch = await screen.findByRole('switch');
    fireEvent.click(offlineSwitch);
    await waitFor(() => {
      expect(screen.getByText(/Offline Simulation ON/i)).toBeTruthy();
    });
  }, 10000);
});
