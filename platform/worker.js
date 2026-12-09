import { articleId } from './article_id.js';
import { createRemoteJWKSet, jwtVerify } from 'jose';
import { collectSource, SourceFormatError, sources } from './adapters.js';
import { billing } from './billing.js';
import { reader } from './reader.js';
import { receiveSnapshot } from './bridge.js';
import { dashboard } from './dashboard.js';

const issuerKeys = new Map();
const json = (value, status = 200) => Response.json(value, {
  status, headers: { 'Cache-Control': 'no-store' },
});
const delaySeconds = { owner: 30, administrator: 30, professional: 60, premium: 300, free: 900 };
export function availabilityCutoff(actor, at = Date.now()) {
  const seconds = delaySeconds[actor?.role] ?? delaySeconds[actor?.tier] ?? delaySeconds.free;
  return new Date(at - seconds * 1000).toISOString();
}
const now = () => new Date().toISOString();
const field = (value, size) => typeof value === 'string' ? value.trim().slice(0, size) : '';
const escape = value => String(value).replace(/[&<>"']/g, char => ({
  '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&apos;',
})[char]);

export async function identity(request, env, verify = jwtVerify) {
  const token = request.headers.get('Cf-Access-Jwt-Assertion');
  const issuer = env.ACCESS_ISSUER;
  if (!token || !issuer || !env.ACCESS_AUDIENCE || !env.OWNER_EMAIL ||
      !/^https:\/\/[a-z0-9-]+\.cloudflareaccess\.com$/.test(issuer)) return null;
  try {
    if (!issuerKeys.has(issuer)) {
      issuerKeys.set(issuer, createRemoteJWKSet(new URL('/cdn-cgi/access/certs', issuer)));
    }
    const { payload } = await verify(token, issuerKeys.get(issuer), {
      issuer, audience: env.ACCESS_AUDIENCE, algorithms: ['RS256'],
      requiredClaims: ['exp', 'iat', 'sub', 'email'],
    });
    const email = field(payload.email, 254).toLowerCase();
    if (!email) return null;
    if (email === env.OWNER_EMAIL.toLowerCase()) return { email, role: 'owner' };
    const admin = await env.DB.prepare('SELECT email FROM administrators WHERE email = ?').bind(email).first();
    if (admin) return { email, role: 'administrator' };
    const subscription = await env.DB.prepare('SELECT tier FROM subscriptions WHERE email = ? AND expires_at > ?')
      .bind(email, now()).first();
    return { email, role: 'reader', tier: subscription?.tier ?? 'free' };
  } catch {
    return null;
  }
}

export async function runCollection(db, collect = collectSource, regionalInput = "pages") {
  const started = now();
  const owner = crypto.randomUUID();
  const lease = await db.prepare(
    'UPDATE collector_lease SET owner = ?, expires = ? WHERE id = 1 AND (expires IS NULL OR expires <= ?)'
  ).bind(owner, new Date(Date.now() + 120_000).toISOString(), started).run();
  if (!lease.meta.changes) return false;
  try {
    await db.batch(Object.keys(sources).map(id => db.prepare(
      'INSERT OR IGNORE INTO sources (id) VALUES (?)'
    ).bind(id)));
    const { results } = await db.prepare(
      'SELECT id, failures FROM sources WHERE enabled = 1 AND (retry_at IS NULL OR retry_at <= ?) ORDER BY id'
    ).bind(started).all();
    for (const row of results) {
      const source = sources[row.id];
      if (!source || (row.id === "regional" && regionalInput === "bridge")) continue;
      let items;
      try {
        const records = await collect(source);
        items = [...new Map(records.map(record => [record.key, record])).values()];
      } catch (error) {
        const checked = now();
        const failures = Math.min(row.failures + 1, 8);
        const nextAttempt = new Date(Date.now() + Math.min(2 ** failures, 60) * 60_000).toISOString();
        const status = error instanceof SourceFormatError ? 'extraction_error' : 'unavailable';
        await db.prepare(
          'UPDATE sources SET status = ?, checked_at = ?, retry_at = ?, failures = ? WHERE id = ?'
        ).bind(status, checked, nextAttempt, failures, row.id).run();
        continue;
      }
      const checked = now();
      const writes = [];
      for (const item of items) {
        writes.push(db.prepare(`
          INSERT INTO articles (id, source_id, original_guid, title, summary, link, published_at, state, collected_at, available_since)
          VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
          ON CONFLICT(id) DO UPDATE SET
            title = excluded.title, summary = excluded.summary, link = excluded.link,
            published_at = excluded.published_at, collected_at = excluded.collected_at
          WHERE articles.source_id = 'regional' OR articles.state = 'review'
        `).bind(await articleId(row.id, item.key), row.id, source.trustedPublication ? item.key : null, item.title, item.summary, item.link,
          item.published, source.trustedPublication ? 'published' : 'review', checked, source.trustedPublication ? checked : null));
      }
      writes.push(db.prepare(`
        UPDATE sources SET status = ?, checked_at = ?, succeeded_at = ?, item_count = ?,
        retry_at = NULL, failures = 0 WHERE id = ?
      `).bind(items.length ? 'ok' : 'empty', checked, checked, items.length, row.id));
      await db.batch(writes);
    }
    return true;
  } finally {
    await db.prepare('UPDATE collector_lease SET owner = NULL, expires = NULL WHERE id = 1 AND owner = ?')
      .bind(owner).run();
  }
}

export function renderFeed(rows, origin) {
  const items = rows.map(row =>
    `<item><title>${escape(row.title)}</title><description>${escape(row.summary)}</description>` +
    `<link>${escape(row.link)}</link><guid isPermaLink="false">${escape(row.original_guid || row.id)}</guid>` +
    (row.published_at ? `<pubDate>${new Date(row.published_at).toUTCString()}</pubDate>` : '') + '</item>'
  ).join('');
  return `<?xml version="1.0" encoding="utf-8"?><rss version="2.0"><channel><title>FeedSovereign</title><link>${escape(origin)}</link><description>Official source updates</description>${items}</channel></rss>`;
}

async function mutate(env, actor, body) {
  const target = field(body.target, 254);
  const audit = (action) => env.DB.prepare('INSERT INTO activity (at, actor, action, target) VALUES (?, ?, ?, ?)')
    .bind(now(), actor.email, action, target);
  let statement;
  if (body.action === 'suppress' || body.action === 'restore') {
    if (!/^[a-f0-9]{64}$/.test(target)) return json({ error: 'Unknown article' }, 400);
    const suppress = body.action === 'suppress';
    statement = env.DB.prepare('UPDATE articles SET state = ? WHERE id = ? AND state = ?')
      .bind(suppress ? 'suppressed' : 'published', target, suppress ? 'published' : 'suppressed');
  } else if (body.action === 'publish_notice') {
    const title = field(body.title, 300);
    const summary = field(body.summary, 1600);
    if (!/^[a-f0-9]{64}$/.test(target) || !title || !summary || body.generalNotice !== true) {
      return json({ error: 'Enter a reviewed general public notice' }, 400);
    }
    statement = env.DB.prepare(
      "UPDATE articles SET state = 'published', title = ?, summary = ?, available_since = ? WHERE id = ? AND state = 'review'"
    ).bind(title, summary, now(), target);
  } else if (body.action === 'enable_source' || body.action === 'disable_source') {
    if (!Object.hasOwn(sources, target)) return json({ error: 'Unknown source' }, 400);
    statement = env.DB.prepare('UPDATE sources SET enabled = ?, retry_at = NULL WHERE id = ?')
      .bind(body.action === 'enable_source' ? 1 : 0, target);
  } else if (body.action === 'add_admin' || body.action === 'remove_admin') {
    if (actor.role !== 'owner') return json({ error: 'Owner role required' }, 403);
    if (target !== target.toLowerCase() || !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(target) || target === actor.email) {
      return json({ error: 'Invalid administrator address' }, 400);
    }
    statement = body.action === 'add_admin'
      ? env.DB.prepare('INSERT OR IGNORE INTO administrators VALUES (?)').bind(target)
      : env.DB.prepare('DELETE FROM administrators WHERE email = ?').bind(target);
  } else if (body.action === 'set_subscription' || body.action === 'remove_subscription') {
    if (actor.role !== 'owner') return json({ error: 'Owner role required' }, 403);
    if (target !== target.toLowerCase() || !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(target)) {
      return json({ error: 'Invalid reader address' }, 400);
    }
    if (body.action === 'remove_subscription') {
      statement = env.DB.prepare('DELETE FROM subscriptions WHERE email = ?').bind(target);
    } else {
      if (!['professional', 'premium'].includes(body.tier) || !Number.isInteger(body.days) ||
          body.days < 1 || body.days > 31) return json({ error: 'Invalid test subscription' }, 400);
      const expires = new Date(Date.now() + body.days * 86400000).toISOString();
      statement = env.DB.prepare(`INSERT INTO subscriptions VALUES (?, ?, ?)
        ON CONFLICT(email) DO UPDATE SET tier = excluded.tier, expires_at = excluded.expires_at`)
        .bind(target, body.tier, expires);
    }
  } else if (body.action === 'refresh') {
    await audit('requested_refresh').run();
    return json({ started: await runCollection(env.DB, collectSource, env.REGIONAL_INPUT) });
  } else {
    return json({ error: 'Unknown action' }, 400);
  }
  const log = env.DB.prepare(
    'INSERT INTO activity (at, actor, action, target) SELECT ?, ?, ?, ? WHERE changes() > 0'
  ).bind(now(), actor.email, body.action, target);
  const [result] = await env.DB.batch([statement, log]);
  return json({ changed: Boolean(result.meta.changes) });
}

export async function route(request, env, authenticate = identity) {
  const url = new URL(request.url);
  if (url.pathname === '/internal/editorial-snapshot' && request.method === 'POST') {
    return receiveSnapshot(request, env);
  }
  const account = url.pathname.startsWith('/account/');
  const accountPath = account ? url.pathname.slice('/account'.length) : url.pathname;
  const subscriber = account ? await authenticate(request, env) : null;
  if (account && !subscriber) return json({ error: 'Reader sign-in required' }, 403);
  if (account && ['/billing/test-checkout', '/billing/test-confirm'].includes(accountPath)) {
    return billing(request, env, subscriber);
  }
  if (accountPath === '/reader' && request.method === 'GET') return reader(account);
  const articlePath = /^\/articles\/([a-f0-9]{64})$/.exec(accountPath);
  if (articlePath && request.method === 'GET' && env.REGIONAL_INPUT === 'bridge') {
    const actor = account ? subscriber : await authenticate(request, env);
    const story = await env.DB.prepare(`SELECT a.title, a.summary, a.link
      FROM articles a JOIN sources s ON a.source_id = s.id
      WHERE a.id = ? AND a.state = 'published' AND a.available_since <= ?
      AND (a.source_id != 'regional' OR a.collected_at = s.succeeded_at)`)
      .bind(articlePath[1], availabilityCutoff(actor)).first();
    if (!story) return json({ error: 'Article unavailable' }, 404);
    const attribution = new URL(story.link).origin === 'https://cryptoqueen23.github.io' ? '' :
      `<p><a href="${escape(story.link)}">Official source</a></p>`;
    return new Response(`<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>${escape(story.title)}</title><main style="font:1.1rem/1.6 system-ui;max-width:48rem;margin:auto;padding:1rem"><h1>${escape(story.title)}</h1><p>${escape(story.summary)}</p>${attribution}</main></html>`, { headers: {
      'Content-Type': 'text/html; charset=utf-8', 'Cache-Control': 'private, no-store',
      'Content-Security-Policy': "default-src 'none'; style-src 'unsafe-inline'; frame-ancestors 'none'",
    } });
  }
  if ((accountPath === '/api/articles' || url.pathname === '/feeds/platform.xml' ||
       url.pathname === '/account/feed.xml') && request.method === 'GET') {
    const actor = account ? subscriber : await authenticate(request, env);
    const { results } = await env.DB.prepare(
      `SELECT a.id, a.original_guid, a.title, a.summary, a.link, a.published_at
      FROM articles a JOIN sources s ON a.source_id = s.id
      WHERE a.state = 'published' AND (a.source_id != 'regional' OR a.collected_at = s.succeeded_at)
        AND a.available_since <= ?
      ORDER BY a.published_at DESC, a.id LIMIT 60`
    ).bind(availabilityCutoff(actor)).all();
    if (env.REGIONAL_INPUT === 'bridge') {
      for (const item of results) item.link = url.origin + (account ? '/account' : '') + '/articles/' + item.id;
    }
    if (accountPath === '/api/articles') return json({ articles: results });
    return new Response(renderFeed(results, url.origin), {
      headers: { 'Content-Type': 'application/rss+xml; charset=utf-8', 'Cache-Control': 'private, no-store' },
    });
  }
  if (!['/admin', '/admin/data', '/admin/actions'].includes(url.pathname)) return json({ error: 'Not found' }, 404);
  const actor = await authenticate(request, env);
  if (!actor || !['owner', 'administrator'].includes(actor.role)) return json({ error: 'Authorization required' }, 403);
  if (url.pathname === '/admin' && request.method === 'GET') {
    return dashboard();
  }
  if (url.pathname === '/admin/data' && request.method === 'GET') {
    const [timeline, review, health, activity, admins, snapshot, subscriptions] = await env.DB.batch([
      env.DB.prepare("SELECT * FROM articles WHERE state != 'review' ORDER BY published_at DESC, id LIMIT 100"),
      env.DB.prepare("SELECT * FROM articles WHERE state = 'review' ORDER BY collected_at DESC, id LIMIT 100"),
      env.DB.prepare('SELECT * FROM sources ORDER BY id'),
      env.DB.prepare('SELECT * FROM activity ORDER BY id DESC LIMIT 50'),
      env.DB.prepare(actor.role === 'owner' ? 'SELECT email FROM administrators ORDER BY email' :
        'SELECT email FROM administrators WHERE 0'),
      env.DB.prepare('SELECT received_at, records_json FROM editorial_snapshot WHERE id = 1'),
      env.DB.prepare(actor.role === 'owner' ? 'SELECT * FROM subscriptions ORDER BY email' :
        'SELECT * FROM subscriptions WHERE 0'),
    ]);
    return json({ actor, timeline: timeline.results, review: review.results, health: health.results,
      activity: activity.results, admins: admins.results, subscriptions: subscriptions.results,
      editorial: snapshot.results[0] ? JSON.parse(snapshot.results[0].records_json) : [] });
  }
  if (url.pathname === '/admin/actions' && request.method === 'POST') {
    if (request.headers.get('Origin') !== url.origin ||
        request.headers.get('Content-Type')?.split(';')[0] !== 'application/json') {
      return json({ error: 'Invalid request origin or content type' }, 403);
    }
    let body;
    try { body = await request.json(); } catch { return json({ error: 'Invalid JSON' }, 400); }
    if (!body || typeof body !== 'object' || Array.isArray(body)) return json({ error: 'Invalid action' }, 400);
    return mutate(env, actor, body);
  }
  return json({ error: 'Method not allowed' }, 405);
}

export default {
  async fetch(request, env) {
    try { return await route(request, env); }
    catch { return json({ error: 'Service unavailable' }, 503); }
  },
  scheduled(_event, env, context) { context.waitUntil(runCollection(env.DB, collectSource, env.REGIONAL_INPUT)); },
};
