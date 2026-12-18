import type { ReactNode } from 'react';
import { Loader2 } from 'lucide-react';

export function LoadingState({ message = 'Loading wallet data...' }: { message?: string }) {
  return (
    <div
      className="oc-card"
      style={{
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'center',
        gap: 10,
        padding: 32,
        color: 'var(--oc-text-muted)',
      }}
    >
      <Loader2 size={20} style={{ animation: 'spin 1s linear infinite' }} />
      <span>{message}</span>
    </div>
  );
}

export function EmptyState({
  icon,
  title,
  description,
  action,
}: {
  icon: ReactNode;
  title: string;
  description: string;
  action?: ReactNode;
}) {
  return (
    <div
      className="oc-card"
      style={{
        textAlign: 'center',
        padding: '32px 20px',
        display: 'flex',
        flexDirection: 'column',
        alignItems: 'center',
        gap: 10,
      }}
    >
      <div className="oc-quick-icon" style={{ width: 52, height: 52, borderRadius: 16 }}>
        {icon}
      </div>
      <div style={{ fontWeight: 700, fontSize: '1rem' }}>{title}</div>
      <div style={{ fontSize: '0.85rem', color: 'var(--oc-text-muted)', maxWidth: 380 }}>
        {description}
      </div>
      {action}
    </div>
  );
}
