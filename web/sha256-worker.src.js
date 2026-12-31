/* Build: esbuild sha256-worker.src.js --bundle --platform=browser --target=es2020
 * @noble/hashes 1.8.0 (MIT), esbuild 0.25.0. See NOBLE-LICENSE.txt.
 * No networking: the worker reads one bounded local slice at a time.
 */
import { sha256 } from '@noble/hashes/sha256';
import { bytesToHex } from '@noble/hashes/utils';

const MAX_FILE = 4 * 1024 ** 3;
const CHUNK = 4 * 1024 ** 2;
self.onmessage = async ({ data }) => {
  const file = data?.file;
  if (!(file instanceof Blob) || !Number.isSafeInteger(file.size) || file.size < 0 || file.size > MAX_FILE) {
    self.postMessage({ error: 'Неверный размер файла.' });
    return;
  }
  const hash = sha256.create();
  let lastProgress = -1;
  try {
    for (let offset = 0; offset < file.size; offset += CHUNK) {
      const expected = Math.min(CHUNK, file.size - offset);
      const chunk = new Uint8Array(await file.slice(offset, offset + expected).arrayBuffer());
      if (chunk.length !== expected) throw new Error('partial read');
      hash.update(chunk);
      const progress = Math.floor((offset + chunk.length) / file.size * 100);
      if (progress !== lastProgress) {
        self.postMessage({ progress });
        lastProgress = progress;
      }
    }
    self.postMessage({ sha256: bytesToHex(hash.digest()), progress: 100 });
  } catch {
    self.postMessage({ error: 'Не удалось прочитать файл полностью.' });
  } finally {
    hash.destroy();
  }
};
