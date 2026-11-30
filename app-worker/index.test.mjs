import test from 'node:test';
import assert from 'node:assert/strict';
import worker from './index.js';

const stored = new Map();
const env = {
  WEBHOOK_SECRET: 'test-secret',
  ADMIN_TOKEN: 'admin-secret',
  MARKETPLACE_STATE: {
    get: async key => stored.get(key) ?? null,
    put: async (key, value) => stored.set(key, value)
  }
};

async function signedRequest(action, signatureValid = true) {
  const body = JSON.stringify({ action, marketplace_purchase: { account: { id: 123 } } });
  const key = await crypto.subtle.importKey('raw', new TextEncoder().encode(env.WEBHOOK_SECRET), { name: 'HMAC', hash: 'SHA-256' }, false, ['sign']);
  const bytes = new Uint8Array(await crypto.subtle.sign('HMAC', key, new TextEncoder().encode(body)));
  const signature = signatureValid ? `sha256=${Array.from(bytes, byte => byte.toString(16).padStart(2, '0')).join('')}` : 'sha256=invalid';
  return new Request('https://example.workers.dev/webhook', { method: 'POST', headers: { 'X-Hub-Signature-256': signature, 'X-GitHub-Event': 'marketplace_purchase' }, body });
}

test('rejects invalid webhook signatures', async () => {
  const response = await worker.fetch(await signedRequest('cancelled', false), env);
  assert.equal(response.status, 401);
  assert.equal(stored.size, 0);
});

test('cancellation disables and purchase reenables an account', async () => {
  assert.equal((await worker.fetch(await signedRequest('cancelled'), env)).status, 204);
  const statusRequest = () => new Request('https://example.workers.dev/status/123', { headers: { Authorization: 'Bearer admin-secret' } });
  assert.deepEqual(await (await worker.fetch(statusRequest(), env)).json(), { enabled: false });
  assert.equal((await worker.fetch(await signedRequest('purchased'), env)).status, 204);
  assert.deepEqual(await (await worker.fetch(statusRequest(), env)).json(), { enabled: true });
  assert.equal((await worker.fetch(new Request('https://example.workers.dev/status/123'), env)).status, 401);
});

test('OAuth callback rejects requests without a matching state cookie', async () => {
  const response = await worker.fetch(new Request('https://example.workers.dev/auth/callback?code=abc&state=wrong'), env);
  assert.equal(response.status, 401);
});
