export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    if (request.method === 'GET' && url.pathname === '/auth/start') {
      const state = crypto.randomUUID();
      const authorize = new URL('https://github.com/login/oauth/authorize');
      authorize.searchParams.set('client_id', env.APP_CLIENT_ID);
      authorize.searchParams.set('redirect_uri', `${url.origin}/auth/callback`);
      authorize.searchParams.set('state', state);
      return new Response(null, {
        status: 302,
        headers: {
          Location: authorize.toString(),
          'Set-Cookie': `autotune_state=${state}; HttpOnly; Secure; SameSite=Lax; Path=/auth; Max-Age=600`
        }
      });
    }
    if (request.method === 'GET' && url.pathname === '/auth/callback') {
      const state = url.searchParams.get('state');
      const cookie = request.headers.get('Cookie') || '';
      if (!state || !cookie.split(';').some(value => value.trim() === `autotune_state=${state}`)) {
        return new Response('Invalid state', { status: 401 });
      }
      const exchange = await fetch('https://github.com/login/oauth/access_token', {
        method: 'POST',
        headers: { Accept: 'application/json', 'Content-Type': 'application/json' },
        body: JSON.stringify({ client_id: env.APP_CLIENT_ID, client_secret: env.APP_CLIENT_SECRET, code: url.searchParams.get('code') })
      });
      const token = await exchange.json();
      if (!exchange.ok || !token.access_token) return new Response('Authorization failed', { status: 502 });
      const identity = await fetch('https://api.github.com/user', {
        headers: { Authorization: `Bearer ${token.access_token}`, Accept: 'application/vnd.github+json', 'User-Agent': 'AutoTunePackages' }
      });
      if (!identity.ok) return new Response('Identity lookup failed', { status: 502 });
      return new Response(null, {
        status: 302,
        headers: {
          Location: `${env.DOCS_URL}#app`,
          'Set-Cookie': 'autotune_state=; HttpOnly; Secure; SameSite=Lax; Path=/auth; Max-Age=0'
        }
      });
    }
    if (request.method === 'GET' && /^\/status\/[0-9]+$/.test(url.pathname)) {
      if (!env.ADMIN_TOKEN || request.headers.get('Authorization') !== `Bearer ${env.ADMIN_TOKEN}`) {
        return new Response('Unauthorized', { status: 401 });
      }
      const accountId = url.pathname.split('/').pop();
      const state = await env.MARKETPLACE_STATE.get(accountId);
      return Response.json({ enabled: state !== 'cancelled' });
    }
    if (request.method !== 'POST' || url.pathname !== '/webhook') {
      return new Response('Not found', { status: 404 });
    }
    const body = await request.arrayBuffer();
    const signature = request.headers.get('X-Hub-Signature-256') || '';
    const key = await crypto.subtle.importKey(
      'raw', new TextEncoder().encode(env.WEBHOOK_SECRET),
      { name: 'HMAC', hash: 'SHA-256' }, false, ['sign']
    );
    const digest = new Uint8Array(await crypto.subtle.sign('HMAC', key, body));
    const expected = `sha256=${Array.from(digest, value => value.toString(16).padStart(2, '0')).join('')}`;
    if (signature.length !== expected.length ||
        [...signature].reduce((diff, char, i) => diff | (char.charCodeAt(0) ^ expected.charCodeAt(i)), 0) !== 0) {
      return new Response('Invalid signature', { status: 401 });
    }
    if (request.headers.get('X-GitHub-Event') === 'marketplace_purchase') {
      const payload = JSON.parse(new TextDecoder().decode(body));
      const accountId = payload.marketplace_purchase?.account?.id ?? payload.account?.id;
      if (!Number.isInteger(accountId)) {
        return new Response('Missing account', { status: 400 });
      }
      if (payload.action === 'cancelled') {
        await env.MARKETPLACE_STATE.put(String(accountId), 'cancelled');
      } else if (payload.action === 'purchased') {
        await env.MARKETPLACE_STATE.put(String(accountId), 'active');
      }
    }
    return new Response(null, { status: 204 });
  }
};
