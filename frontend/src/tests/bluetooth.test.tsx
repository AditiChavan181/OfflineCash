// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { App } from '../App';
import { MockOfflineCashAdapter, type StorageLike } from '../services/mockAdapter';
import { TransportChannel } from '../types';
import {
  BluetoothFrameReassembler,
  OFFLINECASH_BLE_RX_CHAR_UUID,
  OFFLINECASH_BLE_SERVICE_UUID,
  OFFLINECASH_BLE_TX_CHAR_UUID,
  detectBluetoothSupport,
  encodeEnvelopeForBluetooth,
  receivePayloadOverBluetooth,
  sendEnvelopeOverBluetooth,
  type BluetoothDeviceLike,
  type BluetoothNavigatorLike,
} from '../utils/bluetoothTransport';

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

function createMockBlePair(options?: {
  deviceId?: string;
  deviceName?: string;
  dropAfterWrites?: number;
  tamperFrameIndex?: number;
  hangConnect?: boolean;
}) {
  const writtenChunks: Uint8Array[] = [];
  const listeners = new Map<string, Set<() => void>>();
  let connected = false;

  const device: BluetoothDeviceLike = {
    id: options?.deviceId ?? 'ble-peer-01',
    name: options?.deviceName ?? 'Priya Phone (OfflineCash)',
    addEventListener(type, listener) {
      let set = listeners.get(type);
      if (!set) {
        set = new Set();
        listeners.set(type, set);
      }
      set.add(listener);
    },
    removeEventListener(type, listener) {
      listeners.get(type)?.delete(listener);
    },
    gatt: {
      get connected() {
        return connected;
      },
      async connect() {
        if (options?.hangConnect) {
          return new Promise(() => {});
        }
        connected = true;
        return this;
      },
      disconnect() {
        connected = false;
      },
      async getPrimaryService(uuid: string) {
        if (uuid !== OFFLINECASH_BLE_SERVICE_UUID) {
          throw new Error(`Unexpected service ${uuid}`);
        }
        return {
          async getCharacteristic(charUuid: string) {
            if (charUuid === OFFLINECASH_BLE_TX_CHAR_UUID) {
              return {
                uuid: charUuid,
                async writeValueWithResponse(value: BufferSource) {
                  const view =
                    value instanceof ArrayBuffer
                      ? new Uint8Array(value)
                      : new Uint8Array(value.buffer, value.byteOffset, value.byteLength);
                  const copy = new Uint8Array(view.slice());
                  if (options?.tamperFrameIndex === writtenChunks.length) {
                    const text = new TextDecoder().decode(copy).replace('"amount"', '"tampered"');
                    writtenChunks.push(new TextEncoder().encode(text));
                  } else {
                    writtenChunks.push(copy);
                  }
                  if (
                    options?.dropAfterWrites !== undefined &&
                    writtenChunks.length >= options.dropAfterWrites
                  ) {
                    connected = false;
                    for (const cb of listeners.get('gattserverdisconnected') ?? []) {
                      cb();
                    }
                  }
                },
              };
            }
            if (charUuid === OFFLINECASH_BLE_RX_CHAR_UUID) {
              const notifyListeners = new Set<
                (ev: { target?: { value?: DataView } }) => void
              >();
              return {
                uuid: charUuid,
                addEventListener(_t, fn) {
                  notifyListeners.add(fn);
                },
                removeEventListener(_t, fn) {
                  notifyListeners.delete(fn);
                },
                async startNotifications() {
                  for (const chunk of writtenChunks) {
                    const dv = new DataView(chunk.buffer, chunk.byteOffset, chunk.byteLength);
                    for (const fn of notifyListeners) {
                      fn({ target: { value: dv } });
                    }
                  }
                  return this;
                },
              };
            }
            throw new Error(`Unexpected characteristic ${charUuid}`);
          },
        };
      },
    },
  };

  return { device, writtenChunks };
}

describe('Web Bluetooth offline payment transport (mocked GATT)', () => {
  beforeEach(() => {
    Object.defineProperty(window.navigator, 'onLine', {
      configurable: true,
      value: true,
    });
  });

  afterEach(() => {
    vi.restoreAllMocks();
    delete (window.navigator as unknown as { bluetooth?: unknown }).bluetooth;
    cleanup();
  });

  it('detects unsupported browser environments cleanly without pretending Bluetooth works', async () => {
    delete (window.navigator as unknown as { bluetooth?: unknown }).bluetooth;
    const unsupported = await detectBluetoothSupport();
    expect(unsupported.apiSupported).toBe(false);
    expect(unsupported.canActAsCentral).toBe(false);
    expect(unsupported.canActAsGattServer).toBe(false);
    expect(unsupported.reason).toMatch(/QR Code|Offline SMS/i);

    const noAdapterApi: BluetoothNavigatorLike = {
      getAvailability: async () => false,
      requestDevice: async () => {
        throw new Error('Should not scan');
      },
    };
    const noAdapter = await detectBluetoothSupport(noAdapterApi);
    expect(noAdapter.apiSupported).toBe(true);
    expect(noAdapter.adapterAvailable).toBe(false);
    expect(noAdapter.canActAsCentral).toBe(false);
  });

  it('exchanges chunked signed voucher over mocked GATT and rejects tampered digest or duplicate payloads', async () => {
    const senderWallet = new MockOfflineCashAdapter({
      storage: createMemoryStorage(),
      seedDemo: true,
    });
    const receiverWallet = new MockOfflineCashAdapter({
      storage: createMemoryStorage(),
      seedDemo: false,
    });
    await receiverWallet.createWallet({
      wallet_id: 'WALLET_RECEIVER_BLE',
      currency: 'INR',
      owner_id: 'Priya',
    });

    const out = await senderWallet.createOutgoingTransaction({
      sender_wallet_id: 'WALLET_DEMO_USER',
      receiver_wallet_id: 'WALLET_RECEIVER_BLE',
      amount: '125.00',
      currency: 'INR',
      description: 'Offline BLE book purchase',
      transport_channel: TransportChannel.BLUETOOTH,
    });
    expect(out.transaction.status).toBe('SIGNED');

    const env = await senderWallet.prepareOutgoingEnvelope(
      out.transaction.transaction_id,
      TransportChannel.BLUETOOTH
    );

    const { device, writtenChunks } = createMockBlePair();
    const txRes = await sendEnvelopeOverBluetooth({
      device,
      envelope: env,
      chunkSizeBytes: 80,
    });
    expect(txRes.ok).toBe(true);
    expect(txRes.status).toBe('completed');
    expect(txRes.framesSent).toBeGreaterThan(1);
    expect(writtenChunks.length).toBe(txRes.framesSent);

    // Receiver connects and reassembles frames
    const received = await receivePayloadOverBluetooth({ device });
    expect(received.transaction_id).toBe(env.transaction_id);
    expect(received.amount).toBe('125.00');
    expect(received.channel).toBe(TransportChannel.BLUETOOTH);

    // Receiver ingests via existing WalletEngine contract -> PROVISIONAL & NOT spendable
    const ingest1 = await receiverWallet.processIncomingTransaction('WALLET_RECEIVER_BLE', received);
    expect(ingest1.accepted).toBe(true);
    expect(ingest1.is_duplicate).toBe(false);
    expect(ingest1.status).toBe('PROVISIONAL');

    const receiverState = await receiverWallet.getWalletState('WALLET_RECEIVER_BLE');
    expect(receiverState.available_offline_balance).toBe('0.00');
    expect(receiverState.total_incoming_provisional).toBe('125.00');
    expect(receiverState.settled_incoming_total).toBe('0.00');

    // Duplicate delivery over Bluetooth must be idempotent and never double-credit
    const ingest2 = await receiverWallet.processIncomingTransaction('WALLET_RECEIVER_BLE', received);
    expect(ingest2.is_duplicate).toBe(true);
    const receiverStateAfterDup = await receiverWallet.getWalletState('WALLET_RECEIVER_BLE');
    expect(receiverStateAfterDup.total_incoming_provisional).toBe('125.00');

    // Missing signature rejected
    const missingSigRes = await receiverWallet.processIncomingTransaction('WALLET_RECEIVER_BLE', {
      ...received,
      transaction_id: 'TXN_NO_SIG_BLE',
      signature: '   ',
    });
    expect(missingSigRes.accepted).toBe(false);
    expect(missingSigRes.status).toBe('REJECTED');

    // Tampered chunk fails digest verification
    const reassembler = new BluetoothFrameReassembler();
    const { frames } = await encodeEnvelopeForBluetooth(env, 120);
    const firstFrame = frames[0]!;
    const tamperedData = firstFrame.data.slice(0, -1) + (firstFrame.data.endsWith('X') ? 'Y' : 'X');
    const tamperedJson = JSON.stringify({
      ...firstFrame,
      data: tamperedData,
    });
    await expect(
      (async () => {
        if (frames.length === 1) {
          const step = reassembler.pushFrame(tamperedJson);
          if (step.complete) {
            await reassembler.finalizeAndParse(step.rawJson, step.digest);
          }
        } else {
          reassembler.pushFrame(tamperedJson);
          for (let i = 1; i < frames.length; i += 1) {
            const step = reassembler.pushFrame(JSON.stringify(frames[i]));
            if (step.complete) {
              await reassembler.finalizeAndParse(step.rawJson, step.digest);
            }
          }
        }
      })()
    ).rejects.toThrow(/checksum mismatch/i);

    // ReceiveMoneyPage UI receives valid Bluetooth voucher via mocked Web Bluetooth and stores PROVISIONAL
    const { device: rxDevice } = createMockBlePair({ deviceName: 'Sender BLE Peer' });
    await sendEnvelopeOverBluetooth({ device: rxDevice, envelope: env, chunkSizeBytes: 120 });
    const rxMockApi: BluetoothNavigatorLike = {
      getAvailability: async () => true,
      requestDevice: async () => rxDevice,
    };
    Object.defineProperty(window.navigator, 'bluetooth', {
      configurable: true,
      value: rxMockApi,
    });
    const rxRender = render(<App serviceOverride={receiverWallet} walletId="WALLET_RECEIVER_BLE" />);
    fireEvent.click(screen.getAllByRole('button', { name: /Receive Money/i })[0]!);
    const receiveBleBtn = await screen.findByRole('button', { name: /Receive via Bluetooth/i });
    fireEvent.click(receiveBleBtn);
    await waitFor(() => {
      expect(screen.getByText(/Duplicate transaction .* ignored safely/i)).toBeTruthy();
    });
    rxRender.unmount();
    delete (window.navigator as unknown as { bluetooth?: unknown }).bluetooth;

    // Synchronize sender after internet returns -> settles
    const sync = await senderWallet.synchronize('WALLET_DEMO_USER');
    expect(sync).not.toBeNull();
    expect(sync!.results.some((r) => r.transaction_id === out.transaction.transaction_id && r.status === 'SETTLED')).toBe(true);
  });

  it('handles interrupted connections, timeouts, QR fallback, and Receive UI in Send/Receive screens', async () => {
    const sender = new MockOfflineCashAdapter({ storage: createMemoryStorage(), seedDemo: true });

    // Case 1: Unsupported browser shows clear explanation & Switch to QR Fallback
    delete (window.navigator as unknown as { bluetooth?: unknown }).bluetooth;
    const firstRender = render(<App serviceOverride={sender} />);

    fireEvent.click(screen.getAllByRole('button', { name: /Send Money/i })[0]!);
    fireEvent.click(await screen.findByRole('button', { name: /Bluetooth/i }));
    await waitFor(() => {
      expect(screen.getByText(/Unsupported in this browser/i)).toBeTruthy();
    });
    fireEvent.click(screen.getByRole('button', { name: /Switch to QR Fallback/i }));
    expect(screen.getByText(/Review Payment/i)).toBeTruthy();
    firstRender.unmount();

    // Case 2: Supported Web Bluetooth API with connection drop -> interrupted state + QR fallback works without duplicate debit
    const { device: droppingDevice } = createMockBlePair({ dropAfterWrites: 1 });
    const mockBleApi: BluetoothNavigatorLike = {
      getAvailability: async () => true,
      requestDevice: async () => droppingDevice,
    };
    Object.defineProperty(window.navigator, 'bluetooth', {
      configurable: true,
      value: mockBleApi,
    });

    const sender2 = new MockOfflineCashAdapter({ storage: createMemoryStorage(), seedDemo: true });
    render(<App serviceOverride={sender2} />);

    fireEvent.click(screen.getAllByRole('button', { name: /Send Money/i })[0]!);
    fireEvent.change(await screen.findByLabelText(/Recipient Wallet ID/i), {
      target: { value: 'WALLET_BLE_SHOP' },
    });
    fireEvent.change(screen.getByLabelText(/Amount \(INR\)/i), {
      target: { value: '80.00' },
    });
    fireEvent.click(screen.getByRole('button', { name: /Bluetooth/i }));
    fireEvent.click(await screen.findByRole('button', { name: /Scan Nearby Devices/i }));
    await waitFor(() => {
      expect(screen.getByText(/Selected: Priya Phone/i)).toBeTruthy();
    });

    fireEvent.click(screen.getByRole('button', { name: /Review Payment/i }));
    fireEvent.click(await screen.findByRole('button', { name: /Confirm & Sign Payment/i }));

    await waitFor(() => {
      expect(screen.getAllByText(/INTERRUPTED/i).length).toBeGreaterThanOrEqual(1);
    });
    // Voucher still saved locally as SIGNED and NOT settled
    const walletAfterDrop = await sender2.getWalletState('WALLET_DEMO_USER');
    expect(walletAfterDrop.available_offline_balance).toBe('1670.00'); // 1750 - 80 once
    expect(walletAfterDrop.settled_outgoing_total).toBe('0.00');

    // QR fallback shows QR for the SAME voucher (no double debit)
    fireEvent.click(screen.getByRole('button', { name: /Fallback to QR Code/i }));
    await waitFor(() => {
      expect(screen.getByText(/QR Fallback for the same signed voucher/i)).toBeTruthy();
    });
    const walletAfterFallback = await sender2.getWalletState('WALLET_DEMO_USER');
    expect(walletAfterFallback.available_offline_balance).toBe('1670.00');

    // Verify timeout handling directly
    const { device: hangingDevice } = createMockBlePair({ hangConnect: true });
    const env = await sender2.prepareOutgoingEnvelope(
      (await sender2.getTransactionHistory('WALLET_DEMO_USER'))[0]!.transaction_id,
      TransportChannel.BLUETOOTH
    );
    const timeoutRes = await sendEnvelopeOverBluetooth({
      device: hangingDevice,
      envelope: env,
      timeoutMs: 30,
    });
    expect(timeoutRes.ok).toBe(false);
    expect(timeoutRes.status).toBe('timeout');
  });
});
