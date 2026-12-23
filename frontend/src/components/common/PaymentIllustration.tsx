export function PaymentIllustration() {
  return (
    <svg
      width="136"
      height="92"
      viewBox="0 0 136 92"
      fill="none"
      xmlns="http://www.w3.org/2000/svg"
      aria-hidden="true"
      style={{ flexShrink: 0 }}
    >
      {/* Subtle layered architectural card */}
      <rect
        x="22"
        y="8"
        width="90"
        height="54"
        rx="13"
        fill="#B8C9B5"
        fillOpacity="0.16"
        stroke="#B8C9B5"
        strokeOpacity="0.32"
      />
      <rect
        x="10"
        y="18"
        width="92"
        height="56"
        rx="14"
        fill="#2C312D"
        stroke="#B8C9B5"
        strokeOpacity="0.45"
      />
      {/* Metallic chip */}
      <rect x="22" y="30" width="16" height="12" rx="3" fill="#D9C8B8" fillOpacity="0.9" />
      <path d="M27 30v12M33 30v12M22 36h16" stroke="#6E5A47" strokeWidth="0.9" strokeOpacity="0.55" />
      {/* Card detail bars */}
      <path d="M22 55h34" stroke="#F1F2EE" strokeOpacity="0.7" strokeWidth="2.8" strokeLinecap="round" />
      <path d="M62 55h20" stroke="#B8C9B5" strokeOpacity="0.78" strokeWidth="2.8" strokeLinecap="round" />
      {/* Contactless arcs */}
      <path d="M78 32a5.5 5.5 0 0 1 0 8" stroke="#F1F2EE" strokeOpacity="0.55" strokeWidth="1.7" strokeLinecap="round" />
      <path d="M82.5 29a9.5 9.5 0 0 1 0 14" stroke="#B8C9B5" strokeOpacity="0.75" strokeWidth="1.7" strokeLinecap="round" />
      {/* Verified badge */}
      <circle cx="104" cy="58" r="18" fill="#B8C9B5" />
      <circle cx="104" cy="58" r="13.5" fill="#202321" />
      <path
        d="M98.5 58.2l3.8 3.9 7.8-8"
        stroke="#B8C9B5"
        strokeWidth="2.6"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </svg>
  );
}
