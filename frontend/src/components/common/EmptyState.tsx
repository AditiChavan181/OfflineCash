import type { ReactNode } from 'react';
import { Loader2 } from 'lucide-react';

export function LoadingState({ message = 'Loading wallet data...' }: { message?: string }) {
  return (
    <div className="oc-card oc-stack" style={{ padding: '26px 24px', gap: 18 }}>
      <div style={{ display: 'flex', alignItems: 'center', gap: 12, color: 'var(--oc-text-secondary)', fontSize: '0.88rem', fontWeight: 500 }}>
        <Loader2 size={16} color="var(--oc-accent-strong)" style={{ animation: 'spin 0.9s linear infinite', flexShrink: 0 }} />
        <span>{message}</span>
      </div>
      <div style={{ display: 'grid', gap: 10 }}>
        <div className="oc-skeleton" style={{ height: 42, width: '62%' }} />
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(3, minmax(0, 1fr))', gap: 10 }}>
          <div className="oc-skeleton" style={{ height: 64 }} />
          <div className="oc-skeleton" style={{ height: 64 }} />
          <div className="oc-skeleton" style={{ height: 64 }} />
        </div>
      </div>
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
      className="oc-subcard"
      style={{
        textAlign: 'center',
        padding: '32px 20px',
        display: 'flex',
        flexDirection: 'column',
        alignItems: 'center',
        gap: 10,
      }}
    >
      <div className="oc-quick-icon sage" style={{ width: 48, height: 48, borderRadius: 15 }}>
        {icon}
      </div>
      <div
        style={{
          fontFamily: 'var(--oc-font-display)',
          fontWeight: 700,
          fontSize: '0.96rem',
          color: 'var(--oc-text)',
        }}
      >
        {title}
      </div>
      <div style={{ fontSize: '0.83rem', color: 'var(--oc-text-muted)', maxWidth: 380, lineHeight: 1.55 }}>
        {description}
      </div>
      {action}
    </div>
  );
}
