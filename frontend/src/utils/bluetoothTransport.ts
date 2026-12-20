import {
  TransportChannel,
  type IncomingTransportPayload,
  type OutgoingTransportEnvelope,
} from '../types';
import { parseAndValidateQrPayload } from './payloadValidation';

export const OFFLINECASH_BLE_SERVICE_UUID = '7c3e0001-8b4a-4e2d-9f1c-4a6b8c0d2e10';
export const OFFLINECASH_BLE_TX_CHAR_UUID = '7c3e0002-8b4a-4e2d-9f1c-4a6b8c0d2e10';
export const OFFLINECASH_BLE_RX_CHAR_UUID = '7c3e0003-8b4a-4e2d-9f1c-4a6b8c0d2e10';

export const DEFAULT_BLE_CHUNK_BYTES = 180;
export const DEFAULT_BLE_TIMEOUT_MS = 15_000;

export type BluetoothConnectionStatus =
  | 'idle'
  | 'unsupported'
  | 'scanning'
  | 'connecting'
  | 'connected'
  | 'transferring'
  | 'completed'
  | 'interrupted'
  | 'timeout'
  | 'cancelled'
  | 'failed';

export interface BluetoothRemoteGATTCharacteristicLike {
  uuid?: string;
  writeValueWithResponse?: (value: BufferSource) => Promise<void>;
  writeValue?: (value: BufferSource) => Promise<void>;
  readValue?: () => Promise<DataView>;
  startNotifications?: () => Promise<BluetoothRemoteGATTCharacteristicLike>;
  stopNotifications?: () => Promise<BluetoothRemoteGATTCharacteristicLike>;
  addEventListener?: (type: string, listener: (event: { target?: { value?: DataView } }) => void) => void;
  removeEventListener?: (
    type: string,
    listener: (event: { target?: { value?: DataView } }) => void
  ) => void;
}

export interface BluetoothRemoteGATTServiceLike {
  getCharacteristic: (uuid: string) => Promise<BluetoothRemoteGATTCharacteristicLike>;
}

export interface BluetoothRemoteGATTServerLike {
  connected?: boolean;
  connect: () => Promise<BluetoothRemoteGATTServerLike>;
  disconnect?: () => void;
  getPrimaryService: (uuid: string) => Promise<BluetoothRemoteGATTServiceLike>;
}

export interface BluetoothDeviceLike {
  id: string;
  name?: string | null;
  gatt?: BluetoothRemoteGATTServerLike;
  addEventListener?: (type: string, listener: () => void) => void;
  removeEventListener?: (type: string, listener: () => void) => void;
}

export interface BluetoothNavigatorLike {
  getAvailability?: () => Promise<boolean>;
  requestDevice: (options: {
    filters?: Array<{ services?: string[]; namePrefix?: string }>;
    acceptAllDevices?: boolean;
    optionalServices?: string[];
  }) => Promise<BluetoothDeviceLike>;
}

export interface BluetoothCapabilityReport {
  apiSupported: boolean;
  adapterAvailable: boolean | null;
  secureContext: boolean;
  canActAsCentral: boolean;
  canActAsGattServer: boolean;
  reason: string;
}

export interface BluetoothFrame {
  v: 1;
  txId: string;
  seq: number;
  total: number;
  digest: string;
  data: string;
}

export interface BluetoothTransferProgress {
  status: BluetoothConnectionStatus;
  sentChunks: number;
  totalChunks: number;
  percent: number;
  deviceName: string;
}

export interface BluetoothTransferResult {
  ok: boolean;
  status: BluetoothConnectionStatus;
  deviceId?: string;
  deviceName?: string;
  framesSent: number;
  totalFrames: number;
  error?: string;
}

export function getWebBluetoothApi(): BluetoothNavigatorLike | null {
  if (typeof navigator === 'undefined') return null;
  const nav = navigator as unknown as { bluetooth?: BluetoothNavigatorLike };
  if (!nav.bluetooth || typeof nav.bluetooth.requestDevice !== 'function') {
    return null;
  }
  return nav.bluetooth;
}

export async function detectBluetoothSupport(
  overrideApi?: BluetoothNavigatorLike | null
): Promise<BluetoothCapabilityReport> {
  const api = overrideApi === undefined ? getWebBluetoothApi() : overrideApi;
  const secureContext =
    typeof window === 'undefined'
      ? true
      : typeof window.isSecureContext === 'boolean'
        ? window.isSecureContext
        : true;

  if (!api) {
    return {
      apiSupported: false,
      adapterAvailable: false,
      secureContext,
      canActAsCentral: false,
      canActAsGattServer: false,
      reason: secureContext
        ? 'This browser does not expose the Web Bluetooth API (available on Chromium-based browsers on desktop/Android). Use QR Code or Offline SMS instead.'
        : 'Web Bluetooth requires a secure HTTPS or localhost origin. Use QR Code or Offline SMS fallback.',
    };
  }

  let adapterAvailable: boolean | null = null;
  if (typeof api.getAvailability === 'function') {
    try {
      adapterAvailable = await api.getAvailability();
    } catch {
      adapterAvailable = null;
    }
  }

  if (adapterAvailable === false) {
    return {
      apiSupported: true,
      adapterAvailable: false,
      secureContext,
      canActAsCentral: false,
      canActAsGattServer: false,
      reason:
        'Web Bluetooth API is present, but no active Bluetooth radio/adapter was detected. Enable Bluetooth or use QR Code fallback.',
    };
  }

  return {
    apiSupported: true,
    adapterAvailable: adapterAvailable ?? true,
    secureContext,
    canActAsCentral: true,
    canActAsGattServer: false,
    reason:
      'Web Bluetooth GATT Client is ready to connect to a nearby OfflineCash BLE GATT receiver (note: browsers cannot advertise as a GATT Server directly).',
  };
}

/**
 * Computes a deterministic 64-char hex digest of UTF-8 text using Web Crypto when available,
 * with a synchronous pure-TS SHA-256 fallback for insecure test/dev contexts.
 */
export async function computePayloadDigestHex(text: string): Promise<string> {
  const bytes = new TextEncoder().encode(text);
  if (typeof globalThis.crypto !== 'undefined' && globalThis.crypto.subtle) {
    const hashBuf = await globalThis.crypto.subtle.digest('SHA-256', bytes);
    return Array.from(new Uint8Array(hashBuf))
      .map((b) => b.toString(16).padStart(2, '0'))
      .join('');
  }
  return sha256FallbackHex(bytes);
}

function sha256FallbackHex(message: Uint8Array): string {
  const K = new Uint32Array([
    0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5,
    0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174,
    0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da,
    0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967,
    0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85,
    0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
    0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3,
    0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208, 0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2,
  ]);
  const H = new Uint32Array([
    0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a, 0x510e527f, 0x9b05688c, 0x1f83d9ab, 0x5be0cd19,
  ]);
  const bitLen = message.length * 8;
  const withOne = message.length + 1;
  const padLen = (64 - ((withOne + 8) % 64)) % 64;
  const padded = new Uint8Array(withOne + padLen + 8);
  padded.set(message, 0);
  padded[message.length] = 0x80;
  const view = new DataView(padded.buffer);
  view.setUint32(padded.length - 4, bitLen >>> 0, false);
  view.setUint32(padded.length - 8, Math.floor(bitLen / 0x100000000) >>> 0, false);

  const w = new Uint32Array(64);
  const rotr = (n: number, c: number) => (n >>> c) | (n << (32 - c));

  for (let offset = 0; offset < padded.length; offset += 64) {
    for (let i = 0; i < 16; i += 1) {
      w[i] = view.getUint32(offset + i * 4, false);
    }
    for (let i = 16; i < 64; i += 1) {
      const s0 = rotr(w[i - 15]!, 7) ^ rotr(w[i - 15]!, 18) ^ (w[i - 15]! >>> 3);
      const s1 = rotr(w[i - 2]!, 17) ^ rotr(w[i - 2]!, 19) ^ (w[i - 2]! >>> 10);
      w[i] = (w[i - 16]! + s0 + w[i - 7]! + s1) >>> 0;
    }
    let [a, b, c, d, e, f, g, h] = H;
    for (let i = 0; i < 64; i += 1) {
      const S1 = rotr(e!, 6) ^ rotr(e!, 11) ^ rotr(e!, 25);
      const ch = (e! & f!) ^ (~e! & g!);
      const temp1 = (h! + S1 + ch + K[i]! + w[i]!) >>> 0;
      const S0 = rotr(a!, 2) ^ rotr(a!, 13) ^ rotr(a!, 22);
      const maj = (a! & b!) ^ (a! & c!) ^ (b! & c!);
      const temp2 = (S0 + maj) >>> 0;
      h = g;
      g = f;
      f = e;
      e = (d! + temp1) >>> 0;
      d = c;
      c = b;
      b = a;
      a = (temp1 + temp2) >>> 0;
    }
    H[0] = (H[0]! + a!) >>> 0;
    H[1] = (H[1]! + b!) >>> 0;
    H[2] = (H[2]! + c!) >>> 0;
    H[3] = (H[3]! + d!) >>> 0;
    H[4] = (H[4]! + e!) >>> 0;
    H[5] = (H[5]! + f!) >>> 0;
    H[6] = (H[6]! + g!) >>> 0;
    H[7] = (H[7]! + h!) >>> 0;
  }

  return Array.from(H)
    .map((word) => word.toString(16).padStart(8, '0'))
    .join('');
}

export async function encodeEnvelopeForBluetooth(
  envelope: OutgoingTransportEnvelope,
  chunkSizeChars = DEFAULT_BLE_CHUNK_BYTES
): Promise<{ canonicalJson: string; digest: string; frames: BluetoothFrame[] }> {
  const canonicalJson = JSON.stringify({
    ...envelope,
    channel: TransportChannel.BLUETOOTH,
  });
  const digest = await computePayloadDigestHex(canonicalJson);
  const step = Math.max(32, chunkSizeChars);
  const slices: string[] = [];
  for (let i = 0; i < canonicalJson.length; i += step) {
    slices.push(canonicalJson.slice(i, i + step));
  }
  const total = slices.length;
  const frames: BluetoothFrame[] = slices.map((data, seq) => ({
    v: 1,
    txId: envelope.transaction_id,
    seq,
    total,
    digest,
    data,
  }));
  return { canonicalJson, digest, frames };
}

export class BluetoothFrameReassembler {
  private readonly expectedChunksByTx = new Map<
    string,
    { total: number; digest: string; chunks: Map<number, string> }
  >();

  public pushFrame(
    rawFrame: string | Uint8Array | DataView
  ):
    | { complete: false; txId: string; received: number; total: number }
    | { complete: true; txId: string; rawJson: string; digest: string } {
    const text = decodeFrameText(rawFrame);
    let frame: Partial<BluetoothFrame>;
    try {
      frame = JSON.parse(text) as Partial<BluetoothFrame>;
    } catch {
      throw new Error('Malformed Bluetooth payment frame (invalid JSON).');
    }

    if (
      frame.v !== 1 ||
      typeof frame.txId !== 'string' ||
      !frame.txId.trim() ||
      typeof frame.seq !== 'number' ||
      typeof frame.total !== 'number' ||
      typeof frame.digest !== 'string' ||
      typeof frame.data !== 'string' ||
      frame.total <= 0 ||
      frame.seq < 0 ||
      frame.seq >= frame.total
    ) {
      throw new Error('Invalid Bluetooth payment frame header fields.');
    }

    let bucket = this.expectedChunksByTx.get(frame.txId);
    if (!bucket) {
      bucket = { total: frame.total, digest: frame.digest, chunks: new Map<number, string>() };
      this.expectedChunksByTx.set(frame.txId, bucket);
    } else if (bucket.total !== frame.total || bucket.digest !== frame.digest) {
      throw new Error('Conflicting Bluetooth frame metadata for active transaction.');
    }

    // Idempotent duplicate chunk handling: identical seq with identical data is safely ignored.
    const prev = bucket.chunks.get(frame.seq);
    if (prev !== undefined && prev !== frame.data) {
      throw new Error(`Conflicting chunk data for sequence ${frame.seq}.`);
    }
    bucket.chunks.set(frame.seq, frame.data);

    if (bucket.chunks.size < bucket.total) {
      return {
        complete: false,
        txId: frame.txId,
        received: bucket.chunks.size,
        total: bucket.total,
      };
    }

    const parts: string[] = [];
    for (let i = 0; i < bucket.total; i += 1) {
      const part = bucket.chunks.get(i);
      if (part === undefined) {
        throw new Error(`Missing Bluetooth frame sequence ${i}.`);
      }
      parts.push(part);
    }
    this.expectedChunksByTx.delete(frame.txId);
    return {
      complete: true,
      txId: frame.txId,
      rawJson: parts.join(''),
      digest: bucket.digest,
    };
  }

  public async finalizeAndParse(
    rawJson: string,
    expectedDigest?: string
  ): Promise<IncomingTransportPayload> {
    if (expectedDigest) {
      const actualDigest = await computePayloadDigestHex(rawJson);
      if (actualDigest !== expectedDigest) {
        throw new Error('Bluetooth payload checksum mismatch (possible corruption or tampering).');
      }
    }
    const parsed = parseAndValidateQrPayload(rawJson);
    if (!parsed.ok || parsed.data.kind !== 'INCOMING_TRANSACTION') {
      throw new Error(parsed.ok ? 'Expected incoming payment voucher, got payment request.' : parsed.error);
    }
    return {
      ...parsed.data.payload,
      channel: TransportChannel.BLUETOOTH,
    };
  }
}

function decodeFrameText(raw: string | Uint8Array | DataView): string {
  if (typeof raw === 'string') return raw;
  if (raw instanceof DataView) {
    return new TextDecoder().decode(
      new Uint8Array(raw.buffer, raw.byteOffset, raw.byteLength)
    );
  }
  return new TextDecoder().decode(raw);
}

async function runWithTimeout<T>(
  promise: Promise<T>,
  timeoutMs: number,
  timeoutMessage: string,
  signal?: AbortSignal
): Promise<T> {
  if (signal?.aborted) {
    throw new DOMException('Cancelled', 'AbortError');
  }
  return new Promise<T>((resolve, reject) => {
    let settled = false;
    const onAbort = () => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      reject(new DOMException('Cancelled', 'AbortError'));
    };
    signal?.addEventListener('abort', onAbort, { once: true });

    const timer = setTimeout(() => {
      if (settled) return;
      settled = true;
      signal?.removeEventListener('abort', onAbort);
      reject(new BluetoothTimeoutError(timeoutMessage));
    }, timeoutMs);

    promise.then(
      (val) => {
        if (settled) return;
        settled = true;
        clearTimeout(timer);
        signal?.removeEventListener('abort', onAbort);
        resolve(val);
      },
      (err) => {
        if (settled) return;
        settled = true;
        clearTimeout(timer);
        signal?.removeEventListener('abort', onAbort);
        reject(err);
      }
    );
  });
}

export class BluetoothTimeoutError extends Error {
  constructor(message: string) {
    super(message);
    this.name = 'BluetoothTimeoutError';
  }
}

export async function discoverBluetoothDevice(options?: {
  bluetoothApi?: BluetoothNavigatorLike | null;
  timeoutMs?: number;
  signal?: AbortSignal;
}): Promise<BluetoothDeviceLike> {
  const api = options?.bluetoothApi === undefined ? getWebBluetoothApi() : options.bluetoothApi;
  if (!api) {
    throw new Error('Web Bluetooth API is not supported in this browser.');
  }

  return runWithTimeout(
    api.requestDevice({
      filters: [{ services: [OFFLINECASH_BLE_SERVICE_UUID] }],
      optionalServices: [OFFLINECASH_BLE_SERVICE_UUID],
    }),
    options?.timeoutMs ?? 20_000,
    'Bluetooth device scan timed out.',
    options?.signal
  );
}

export async function sendEnvelopeOverBluetooth(options: {
  device: BluetoothDeviceLike;
  envelope: OutgoingTransportEnvelope;
  timeoutMs?: number;
  chunkSizeBytes?: number;
  signal?: AbortSignal;
  onProgress?: (progress: BluetoothTransferProgress) => void;
}): Promise<BluetoothTransferResult> {
  const { device, envelope, timeoutMs = DEFAULT_BLE_TIMEOUT_MS, signal, onProgress } = options;
  const deviceName = device.name?.trim() || device.id;

  if (!device.gatt) {
    return {
      ok: false,
      status: 'failed',
      deviceId: device.id,
      deviceName,
      framesSent: 0,
      totalFrames: 0,
      error: 'Selected Bluetooth device does not expose a GATT server interface.',
    };
  }

  const { frames } = await encodeEnvelopeForBluetooth(envelope, options.chunkSizeBytes);
  let disconnectedMidTransfer = false;
  const onDisconnect = () => {
    disconnectedMidTransfer = true;
  };
  device.addEventListener?.('gattserverdisconnected', onDisconnect);

  const report = (status: BluetoothConnectionStatus, sentChunks: number) => {
    const percent = frames.length > 0 ? Math.round((sentChunks / frames.length) * 100) : 0;
    onProgress?.({ status, sentChunks, totalChunks: frames.length, percent, deviceName });
  };

  try {
    if (signal?.aborted) {
      return {
        ok: false,
        status: 'cancelled',
        deviceId: device.id,
        deviceName,
        framesSent: 0,
        totalFrames: frames.length,
        error: 'Bluetooth transfer cancelled before connecting.',
      };
    }

    report('connecting', 0);
    const server = await runWithTimeout(
      device.gatt.connect(),
      timeoutMs,
      'Bluetooth connection timed out.',
      signal
    );
    report('connected', 0);

    const service = await runWithTimeout(
      server.getPrimaryService(OFFLINECASH_BLE_SERVICE_UUID),
      timeoutMs,
      'OfflineCash GATT service discovery timed out.',
      signal
    );
    const txChar = await runWithTimeout(
      service.getCharacteristic(OFFLINECASH_BLE_TX_CHAR_UUID),
      timeoutMs,
      'OfflineCash GATT characteristic discovery timed out.',
      signal
    );

    const writeFn = txChar.writeValueWithResponse ?? txChar.writeValue;
    if (!writeFn) {
      return {
        ok: false,
        status: 'failed',
        deviceId: device.id,
        deviceName,
        framesSent: 0,
        totalFrames: frames.length,
        error: 'Bluetooth characteristic is not writable.',
      };
    }

    const isDisconnected = () => disconnectedMidTransfer || device.gatt?.connected === false;
    let sent = 0;
    for (const frame of frames) {
      if (signal?.aborted) {
        return {
          ok: false,
          status: 'cancelled',
          deviceId: device.id,
          deviceName,
          framesSent: sent,
          totalFrames: frames.length,
          error: 'Bluetooth transfer cancelled by user.',
        };
      }
      if (isDisconnected()) {
        return {
          ok: false,
          status: 'interrupted',
          deviceId: device.id,
          deviceName,
          framesSent: sent,
          totalFrames: frames.length,
          error:
            'Bluetooth connection dropped during transmission. The signed voucher remains saved locally; retry Bluetooth or use QR fallback.',
        };
      }

      const encoded = new TextEncoder().encode(JSON.stringify(frame));
      await runWithTimeout(
        writeFn.call(txChar, encoded),
        timeoutMs,
        'Bluetooth frame transmission timed out.',
        signal
      );

      if (isDisconnected()) {
        return {
          ok: false,
          status: 'interrupted',
          deviceId: device.id,
          deviceName,
          framesSent: sent,
          totalFrames: frames.length,
          error:
            'Bluetooth connection interrupted after frame write. Retry Bluetooth or switch to QR fallback.',
        };
      }

      sent += 1;
      report('transferring', sent);
    }

    report('completed', frames.length);
    return {
      ok: true,
      status: 'completed',
      deviceId: device.id,
      deviceName,
      framesSent: frames.length,
      totalFrames: frames.length,
    };
  } catch (err) {
    if (disconnectedMidTransfer) {
      return {
        ok: false,
        status: 'interrupted',
        deviceId: device.id,
        deviceName,
        framesSent: 0,
        totalFrames: frames.length,
        error:
          'Bluetooth link disconnected unexpectedly. Voucher remains safe locally; retry or fall back to QR.',
      };
    }
    if (err instanceof BluetoothTimeoutError) {
      return {
        ok: false,
        status: 'timeout',
        deviceId: device.id,
        deviceName,
        framesSent: 0,
        totalFrames: frames.length,
        error: err.message,
      };
    }
    if (err instanceof DOMException && (err.name === 'AbortError' || err.name === 'NotFoundError')) {
      return {
        ok: false,
        status: 'cancelled',
        deviceId: device.id,
        deviceName,
        framesSent: 0,
        totalFrames: frames.length,
        error: 'Bluetooth operation cancelled.',
      };
    }
    return {
      ok: false,
      status: 'failed',
      deviceId: device.id,
      deviceName,
      framesSent: 0,
      totalFrames: frames.length,
      error: err instanceof Error ? err.message : 'Bluetooth transfer failed.',
    };
  } finally {
    device.removeEventListener?.('gattserverdisconnected', onDisconnect);
    try {
      device.gatt.disconnect?.();
    } catch {
      // Ignore cleanup disconnect errors
    }
  }
}

export async function receivePayloadOverBluetooth(options: {
  device: BluetoothDeviceLike;
  timeoutMs?: number;
  signal?: AbortSignal;
}): Promise<IncomingTransportPayload> {
  const { device, timeoutMs = DEFAULT_BLE_TIMEOUT_MS, signal } = options;
  if (!device.gatt) {
    throw new Error('Selected Bluetooth device does not expose a GATT server.');
  }

  let disconnected = false;
  const onDisconnect = () => {
    disconnected = true;
  };
  device.addEventListener?.('gattserverdisconnected', onDisconnect);

  try {
    const server = await runWithTimeout(
      device.gatt.connect(),
      timeoutMs,
      'Bluetooth connection timed out while receiving.',
      signal
    );
    const service = await runWithTimeout(
      server.getPrimaryService(OFFLINECASH_BLE_SERVICE_UUID),
      timeoutMs,
      'OfflineCash GATT service not found on peer.',
      signal
    );
    const rxChar = await runWithTimeout(
      service.getCharacteristic(OFFLINECASH_BLE_RX_CHAR_UUID),
      timeoutMs,
      'OfflineCash RX characteristic not found on peer.',
      signal
    );

    const reassembler = new BluetoothFrameReassembler();

    if (rxChar.startNotifications && rxChar.addEventListener) {
      const assembled = await new Promise<{ rawJson: string; digest: string }>((resolve, reject) => {
        const timer = setTimeout(() => {
          cleanup();
          reject(new BluetoothTimeoutError('Timed out waiting for Bluetooth voucher chunks.'));
        }, timeoutMs);

        const onAbort = () => {
          cleanup();
          reject(new DOMException('Cancelled', 'AbortError'));
        };

        const onNotify = (event: { target?: { value?: DataView } }) => {
          try {
            const dv = event.target?.value;
            if (!dv) return;
            const step = reassembler.pushFrame(dv);
            if (step.complete) {
              cleanup();
              resolve({ rawJson: step.rawJson, digest: step.digest });
            }
          } catch (err) {
            cleanup();
            reject(err);
          }
        };

        const cleanup = () => {
          clearTimeout(timer);
          signal?.removeEventListener('abort', onAbort);
          rxChar.removeEventListener?.('characteristicvaluechanged', onNotify);
        };

        signal?.addEventListener('abort', onAbort, { once: true });
        rxChar.addEventListener?.('characteristicvaluechanged', onNotify);
        void rxChar.startNotifications!().catch((err) => {
          cleanup();
          reject(err);
        });
      });

      if (disconnected) {
        throw new Error('Bluetooth connection interrupted during receive.');
      }
      return reassembler.finalizeAndParse(assembled.rawJson, assembled.digest);
    }

    if (rxChar.readValue) {
      const dv = await runWithTimeout(
        rxChar.readValue(),
        timeoutMs,
        'Timed out reading Bluetooth payment payload.',
        signal
      );
      const rawText = decodeFrameText(dv);
      if (rawText.trim().startsWith('{')) {
        try {
          const maybeFrame = JSON.parse(rawText) as Partial<BluetoothFrame>;
          if (maybeFrame.v === 1 && typeof maybeFrame.total === 'number') {
            const step = reassembler.pushFrame(dv);
            if (step.complete) {
              return reassembler.finalizeAndParse(step.rawJson, step.digest);
            }
            throw new Error('Incomplete multi-frame Bluetooth read; notifications required for multi-chunk receive.');
          }
        } catch (err) {
          if (err instanceof Error && err.message.includes('Incomplete')) {
            throw err;
          }
        }
      }
      return reassembler.finalizeAndParse(rawText);
    }

    throw new Error('Peer Bluetooth characteristic supports neither notifications nor readValue.');
  } finally {
    device.removeEventListener?.('gattserverdisconnected', onDisconnect);
    try {
      device.gatt.disconnect?.();
    } catch {
      // Ignore cleanup errors
    }
  }
}
