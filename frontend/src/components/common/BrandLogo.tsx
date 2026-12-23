export type BrandLogoVariant = 'mark' | 'horizontal' | 'compact' | 'monochrome';
export type BrandLogoSurface = 'light' | 'dark';

interface BrandLogoProps {
  variant?: BrandLogoVariant;
  surface?: BrandLogoSurface;
  size?: number;
  subtitle?: string;
  className?: string;
}

/**
 * Refined OfflineCash geometric emblem.
 * Outer ring (local wallet enclosure) + open sage arc (offline peer transfer)
 * + warm sand node (provisional-to-settled verification).
 */
export function BrandLogoMark({
  size = 36,
  surface = 'light',
  monochrome = false,
  className,
}: {
  size?: number;
  surface?: BrandLogoSurface;
  monochrome?: boolean;
  className?: string;
}) {
  if (monochrome) {
    return (
      <svg
        width={size}
        height={size}
        viewBox="0 0 48 48"
        fill="none"
        xmlns="http://www.w3.org/2000/svg"
        className={className}
        aria-hidden="true"
      >
        <path
          d="M24 7C14.611 7 7 14.611 7 24c0 9.389 7.611 17 17 17 6.32 0 11.835-3.45 14.765-8.57"
          stroke="currentColor"
          strokeWidth="4.2"
          strokeLinecap="round"
        />
        <path
          d="M31.6 15.8A10.7 10.7 0 1 0 31.6 32.2"
          stroke="currentColor"
          strokeWidth="4"
          strokeLinecap="round"
        />
        <path
          d="M34.2 12.2l5.2-1.1-1.3 5.1"
          stroke="currentColor"
          strokeWidth="3.2"
          strokeLinecap="round"
          strokeLinejoin="round"
        />
        <circle cx="38.5" cy="24" r="3" fill="currentColor" />
      </svg>
    );
  }

  const isDark = surface === 'dark';

  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 48 48"
      fill="none"
      xmlns="http://www.w3.org/2000/svg"
      className={className}
      aria-hidden="true"
    >
      <rect
        x="1.5"
        y="1.5"
        width="45"
        height="45"
        rx="13.5"
        fill={isDark ? '#252925' : '#202321'}
        stroke={isDark ? 'rgba(184,201,181,0.34)' : 'rgba(184,201,181,0.28)'}
        strokeWidth="1"
      />
      <path
        d="M34.2 15.2A13.4 13.4 0 1 0 36.5 28.8"
        stroke="#F1F2EE"
        strokeWidth="3.5"
        strokeLinecap="round"
      />
      <path
        d="M28.6 19.3A6.5 6.5 0 1 0 28.6 28.7"
        stroke="#B8C9B5"
        strokeWidth="3.2"
        strokeLinecap="round"
      />
      <path
        d="M30.8 11.9h4.8v4.8"
        stroke="#F1F2EE"
        strokeWidth="2.6"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
      <circle cx="37.2" cy="24" r="3.1" fill="#D9C8B8" />
    </svg>
  );
}

export function BrandLogo({
  variant = 'horizontal',
  surface = 'light',
  size = 36,
  subtitle,
  className,
}: BrandLogoProps) {
  if (variant === 'mark' || variant === 'compact') {
    return (
      <BrandLogoMark
        size={variant === 'compact' ? 32 : size}
        surface={surface}
        className={className}
      />
    );
  }

  if (variant === 'monochrome') {
    return (
      <span className={`oc-brand-inline ${className ?? ''}`}>
        <BrandLogoMark size={size} monochrome />
        <span className="oc-brand-wordmark" style={{ color: 'currentColor' }}>
          OfflineCash
        </span>
      </span>
    );
  }

  const isDark = surface === 'dark';

  return (
    <span className={`oc-brand-inline ${className ?? ''}`}>
      <BrandLogoMark size={size} surface={surface} />
      <span className="oc-brand-text">
        <span className={`oc-brand-wordmark ${isDark ? 'dark' : ''}`}>
          Offline<span className="oc-brand-wordmark-accent">Cash</span>
        </span>
        {subtitle && (
          <span className={`oc-brand-subtitle ${isDark ? 'dark' : ''}`}>{subtitle}</span>
        )}
      </span>
    </span>
  );
}
