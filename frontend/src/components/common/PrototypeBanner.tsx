import { Info } from 'lucide-react';
import type { AdapterMode } from '../../services';

export function PrototypeBanner({ mode }: { mode: AdapterMode }) {
  if (mode !== 'mock') return null;

  return (
    <div className="oc-banner oc-banner-proto" role="note">
      <Info size={16} style={{ flexShrink: 0, marginTop: 2 }} />
      <div>
        <strong>Simulated Prototype Data:</strong> Using <code>MockOfflineCashAdapter</code> for
        frontend development. Shown balances and transactions are <strong>not real bank funds</strong>
        , and browser <code>localStorage</code> does not provide cryptographic offline spending
        protection.
      </div>
    </div>
  );
}
