import { HttpOfflineCashAdapter } from './httpAdapter';
import { MockOfflineCashAdapter } from './mockAdapter';
import type { AdapterMode, OfflineCashService } from './offlineCashService';

export * from './offlineCashService';
export { MockOfflineCashAdapter } from './mockAdapter';
export { HttpOfflineCashAdapter } from './httpAdapter';

export function resolveAdapterMode(): AdapterMode {
  const configured = import.meta.env.VITE_API_MODE;
  return configured === 'http' ? 'http' : 'mock';
}

export function createOfflineCashService(mode: AdapterMode = resolveAdapterMode()): OfflineCashService {
  if (mode === 'http') {
    const apiBaseUrl = import.meta.env.VITE_API_BASE_URL ?? 'http://127.0.0.1:8000';
    const walletBaseUrl = import.meta.env.VITE_WALLET_BASE_URL ?? 'http://127.0.0.1:8001';
    return new HttpOfflineCashAdapter(apiBaseUrl, walletBaseUrl);
  }
  return new MockOfflineCashAdapter();
}
