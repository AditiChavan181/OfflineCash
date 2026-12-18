import {
  AllowanceStatus,
  DeviceStatus,
  TransactionStatus,
  TransportChannel,
} from '../types';
import type { IsoTimestamp } from '../types/wallet';

export function formatDateTime(iso: IsoTimestamp | null | undefined): string {
  if (!iso) return 'Never';
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return 'Invalid date';
  return new Intl.DateTimeFormat('en-IN', {
    day: '2-digit',
    month: 'short',
    year: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  }).format(date);
}

export function formatRelativeTime(iso: IsoTimestamp | null | undefined): string {
  if (!iso) return 'Not synced yet';
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return 'Unknown';
  const diffSec = Math.round((Date.now() - date.getTime()) / 1000);
  if (Math.abs(diffSec) < 60) return 'Just now';
  if (diffSec > 0 && diffSec < 3600) return `${Math.floor(diffSec / 60)}m ago`;
  if (diffSec > 0 && diffSec < 86400) return `${Math.floor(diffSec / 3600)}h ago`;
  return formatDateTime(iso);
}

export function formatStatusLabel(status: TransactionStatus | AllowanceStatus | DeviceStatus | string): string {
  return status
    .toLowerCase()
    .split('_')
    .map((word) => word.charAt(0).toUpperCase() + word.slice(1))
    .join(' ');
}

export function formatTransportLabel(channel: TransportChannel): string {
  switch (channel) {
    case TransportChannel.QR:
      return 'QR Code';
    case TransportChannel.BLUETOOTH:
      return 'Bluetooth (BLE)';
    case TransportChannel.NFC:
      return 'NFC Tap';
    case TransportChannel.SMS:
      return 'Offline SMS';
    default:
      return 'Standard';
  }
}

export function getGreeting(date = new Date()): string {
  const hour = date.getHours();
  if (hour < 12) return 'Good morning';
  if (hour < 17) return 'Good afternoon';
  return 'Good evening';
}

export function isTransactionStatusWarning(status: TransactionStatus): boolean {
  return (
    status === TransactionStatus.REJECTED ||
    status === TransactionStatus.EXPIRED ||
    status === TransactionStatus.DISPUTED
  );
}
