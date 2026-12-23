import { Wifi, WifiOff } from 'lucide-react';
import type { AdapterMode } from '../../services';

export function ConnectivityPill({
  isOnline,
  mode,
  light = false,
}: {
  isOnline: boolean;
  mode: AdapterMode;
  light?: boolean;
}) {
  if (light) {
    return (
      <span className={`oc-pill ${isOnline ? 'oc-pill-online' : 'oc-pill-offline'}`}>
        {isOnline ? <Wifi size={12} /> : <WifiOff size={12} />}
        <span>{isOnline ? 'Online' : 'Offline'}</span>
        <span className="oc-hide-xs">· {mode === 'mock' ? 'Simulated' : 'HTTP'}</span>
      </span>
    );
  }

  return (
    <div className="oc-row-wrap" style={{ gap: 8 }}>
      <span className={`oc-pill ${isOnline ? 'oc-pill-online' : 'oc-pill-offline'}`}>
        <span className="oc-dot" aria-hidden="true" />
        {isOnline ? <Wifi size={13} /> : <WifiOff size={13} />}
        <span>{isOnline ? 'Online' : 'Offline Mode'}</span>
      </span>
      <span className="oc-pill oc-pill-proto">
        {mode === 'mock' ? 'Simulated Adapter' : 'FastAPI HTTP'}
      </span>
    </div>
  );
}
