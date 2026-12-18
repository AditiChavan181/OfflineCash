const zlib = require('node:zlib');

// jsdom@31 depends on undici@8, which calls zlib.createZstdDecompress.bind(...) at import time.
// Node v22.14.0 does not expose createZstdDecompress (added in v22.15+), so provide a stub for Vitest.
if (typeof zlib.createZstdDecompress !== 'function') {
  zlib.createZstdDecompress = () => {
    throw new Error('zstd decompression requires Node.js >= 22.15.0');
  };
}
