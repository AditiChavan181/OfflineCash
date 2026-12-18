import type { TransportChannel } from './transaction';
import type { DecimalString, IsoTimestamp } from './wallet';

/**
 * Transport-agnostic signed transaction envelope ready for QR/BLE/NFC/SMS
 * (offline_wallet.integrations.communication_interface.OutgoingTransportEnvelope).
 */
export interface OutgoingTransportEnvelope {
  transaction_id: string;
  sender_wallet_id: string;
  receiver_wallet_id: string;
  amount: DecimalString;
  currency: string;
  description: string | null;
  signature: string;
  signer_device_id: string | null;
  payload_hash: string;
  created_at: IsoTimestamp;
  signed_at: IsoTimestamp;
  expires_at: IsoTimestamp | null;
  channel: TransportChannel;
  metadata: Record<string, unknown>;
}

/**
 * Transaction payload imported from QR, Bluetooth, NFC, or SMS transport
 * (offline_wallet.integrations.communication_interface.IncomingTransportPayload).
 */
export interface IncomingTransportPayload {
  transaction_id: string;
  sender_wallet_id: string;
  receiver_wallet_id: string;
  amount: DecimalString;
  currency: string;
  description?: string | null;
  signature: string;
  signer_device_id?: string | null;
  payload_hash?: string | null;
  created_at: IsoTimestamp;
  signed_at?: IsoTimestamp | null;
  expires_at?: IsoTimestamp | null;
  channel?: TransportChannel;
  metadata?: Record<string, unknown>;
}

/**
 * Delivery outcome reported back by the communication module
 * (offline_wallet.integrations.communication_interface.DeliveryReceipt).
 */
export interface DeliveryReceipt {
  transaction_id: string;
  channel: TransportChannel;
  delivered: boolean;
  delivered_at: IsoTimestamp | null;
  failure_reason: string | null;
}
