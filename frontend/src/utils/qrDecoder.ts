import jsQR from 'jsqr';

export function decodeQrImageData(
  data: Uint8ClampedArray,
  width: number,
  height: number
): string | null {
  return jsQR(data, width, height)?.data ?? null;
}
