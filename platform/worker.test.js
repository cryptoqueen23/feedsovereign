import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { DatabaseSync } from 'node:sqlite';
import { test } from 'node:test';
import { parseFeed } from './adapters.js';
import { identity, route, runCollection } from './worker.js';

function database() {
  const sqlite = new DatabaseSync(':memory:');
  for (const file of ['0001_collection.sql', '0002_bridge_and_entitlements.sql', '0003_paypal_checkout.sql']) {
    sqlite.exec(readFileSync(new URL('./migrations/' + file, import.meta.url), 'utf8'));
  }
  const db = {
    prepare(sql) {
      function bind(...args) {
        const statement = sqlite.prepare(sql);
        return {
          all: () => ({ results: statement.all(...args) }),
          first: () => statement.get(...args),
          run: () => ({ meta: { changes: statement.run(...args).changes } }),
          forBatch: () => statement.columns().length
            ? { results: statement.all(...args) } : { meta: { changes: statement.run(...args).changes } },
        };
      }
      return { ...bind(), bind };
    },
    async batch(queries) {
      sqlite.exec('BEGIN');
      try {
        const results = queries.map(query => query.forBatch());
        sqlite.exec('COMMIT');
        return results;
      } catch (error) {
        sqlite.exec('ROLLBACK');
        throw error;
      }
    },
  };
  return db;
}

const origin = 'https://platform.example';
const request = (path, body, requestOrigin = origin) => new Request(origin + path, body ? {
  method: 'POST', headers: { 'Content-Type': 'application/json', Origin: requestOrigin }, body: JSON.stringify(body),
} : {});
const owner = async () => ({ role: 'owner', email: 'owner@example.org' });
const staff = async () => ({ role: 'administrator', email: 'editor@example.org' });
const entry = {
  key: 'stable', title: 'Public record', summary: 'Official report', link: 'https://example.org/article',
  published: '2026-12-01T00:00:00.000Z',
};

test('RSS and Atom produce normalized records; unexpected URLs and invalid XML are rejected', () => {
  const rss = '<rss><channel><item><title>Example</title><link>https://example.org/a</link><guid>stable</guid></item></channel></rss>';
  assert.equal(parseFeed(rss, 'https://example.org')[0].key, 'stable');
  assert.deepEqual(parseFeed(rss, 'https://other.example'), []);
  const atom = '<feed><entry><title>Example</title><link href="/a"/><id>stable</id></entry></feed>';
  assert.equal(parseFeed(atom, 'https://example.org')[0].link, 'https://example.org/a');
  assert.throws(() => parseFeed('<!DOCTYPE feed><feed/>', 'https://example.org'), TypeError);
});

test('private routes fail closed and owner permissions cannot be used by an administrator', async () => {
  const env = { DB: database() };
  assert.equal((await route(request('/admin'), env)).status, 403);
  assert.equal((await route(request('/admin/data'), env)).status, 403);
  assert.equal((await route(request('/admin'), env, owner)).status, 200);
  const admin = { action: 'add_admin', target: 'editor@example.org' };
  assert.equal((await route(request('/admin/actions', admin), env, staff)).status, 403);
  assert.equal((await route(request('/admin/actions', admin, 'https://cross.example'), env, owner)).status, 403);
  assert.equal((await route(request('/admin/actions', admin), env, owner)).status, 200);
  const access = new Request(origin+'/admin', { headers: { 'Cf-Access-Jwt-Assertion': 'test' } });
  const config = { ...env, ACCESS_ISSUER: 'https://team.cloudflareaccess.com', ACCESS_AUDIENCE: 'app', OWNER_EMAIL: 'owner@example.org' };
  assert.equal(await identity(access, config, async () => { throw Error('invalid signature'); }), null);
  assert.equal((await identity(access, config, async () => ({ payload: { email: 'editor@example.org' } }))).role, 'administrator');
});

test('collector persists decisions; failed and empty sources stay distinct; private material never enters RSS', async () => {
  const env = { DB: database() };
  const collect = async source => {
    if (source.html) throw Error('temporary outage');
    return source.trustedPublication ? [entry] : [{ ...entry, title: 'Private candidate' }, { ...entry, title: 'Private candidate' }];
  };
  assert.equal(await runCollection(env.DB, collect), true);
  await env.DB.prepare("UPDATE articles SET available_since = '2026-01-01T00:00:00.000Z' WHERE state = 'published'").run();
  const publicRSS = async () => (await route(request('/feeds/platform.xml'), env)).text();
  assert.match(await publicRSS(), /<guid isPermaLink="false">stable<\/guid>/);
  assert.doesNotMatch(await publicRSS(), /Private candidate/);
  const data = async () => (await route(request('/admin/data'), env, owner)).json();
  const first = await data();
  assert.equal(first.review.length, 1);
  assert.equal(first.health.find(row => row.id === 'hays').item_count, 1);
  assert.equal(first.health.find(row => row.id === 'roundrock').status, 'unavailable');
  const apply = (action, target) => route(request('/admin/actions', { action, target }), env, owner);
  await apply('suppress', first.timeline[0].id);
  await runCollection(env.DB, collect);
  assert.doesNotMatch(await publicRSS(), /Public record/);
  await apply('restore', first.timeline[0].id);
  assert.match(await publicRSS(), /Public record/);
  await runCollection(env.DB, async () => []);
  assert.doesNotMatch(await publicRSS(), /Public record/);
  const snapshot = await data();
  assert.equal(snapshot.activity.length, 2);
  assert.equal(snapshot.health.find(row => row.id === 'regional').status, 'empty');
  assert.equal(snapshot.health.find(row => row.id === 'roundrock').succeeded_at, null);
});

test('RSS and API apply the same delay to direct requests for each tier', async () => {
  const env = { DB: database() };
  await runCollection(env.DB, async source => source.trustedPublication ? [entry] : []);
  const setAge = seconds => env.DB.prepare('UPDATE articles SET available_since = ?')
    .bind(new Date(Date.now() - seconds * 1000).toISOString()).run();
  const paths = ['/feeds/platform.xml', '/api/articles'];
  const contains = async (path, actor) => (await (await route(request(path), env, async () => actor)).text()).includes(entry.title);
  const tiers = [
    [null, 900], [{ role: 'reader', tier: 'premium' }, 300], [{ role: 'reader', tier: 'professional' }, 60],
    [{ role: 'administrator' }, 30], [{ role: 'owner' }, 30],
  ];
  for (const [actor, seconds] of tiers) {
    await setAge(seconds - 5);
    for (const path of paths) assert.equal(await contains(path, actor), false);
    await setAge(seconds + 5);
    for (const path of paths) assert.equal(await contains(path, actor), true);
  }
  assert.equal((await route(request('/account/api/articles'), env)).status, 403);
});

test('signed Python-compatible snapshots stay private and cannot be replaced by replay', async () => {
  const { createHmac } = await import('node:crypto');
  const env = { DB: database(), EDITORIAL_BRIDGE_SECRET: 'test-key-only'.repeat(4) };
  const stamp = Date.now();
  const content = JSON.stringify({ records: [{ article_id: 'a'.repeat(24), name_status: 'Private candidate' }] });
  const send = (at, body, sign = true) => route(new Request(origin + '/internal/editorial-snapshot', {
    method: 'POST', body,
    headers: {
      'X-Editorial-Timestamp': String(at),
      'X-Editorial-Signature': createHmac('sha256', sign ? env.EDITORIAL_BRIDGE_SECRET : 'wrong')
        .update(at + '.' + body).digest('hex'),
    },
  }), env);
  assert.equal((await send(stamp, content, false)).status, 403);
  assert.equal((await send(stamp - 400000, content)).status, 403);
  assert.equal((await (await send(stamp, content)).json()).accepted, true);
  assert.equal((await (await send(stamp - 1, '{"records":[]}')).json()).accepted, false);
  const privateData = await (await route(request('/admin/data'), env, owner)).json();
  assert.equal(privateData.editorial[0].name_status, 'Private candidate');
  assert.doesNotMatch(await (await route(request('/feeds/platform.xml'), env)).text(), /Private candidate/);
  assert.equal((await route(request('/admin/data'), env, async () => ({ role: 'reader' }))).status, 403);
});

test('PayPal Sandbox verifies the approved plan, owner and first payment before granting access', async () => {
  const { billing } = await import('./billing.js');
  const env = { DB: database(), PAYPAL_PRO_SANDBOX_PLAN: 'P-PRO' };
  const actor = { role: 'reader', tier: 'free', email: 'reader@example.org' };
  const checkout = request('/account/billing/test-checkout', { tier: 'professional' });
  assert.equal((await billing(checkout.clone(), env, actor)).status, 503);
  env.PAYPAL_SANDBOX_CLIENT_ID = 'mock-client';
  env.PAYPAL_SANDBOX_SECRET = 'mock-secret';
  let create;
  let status = 'ACTIVE';
  let paid = '19.99';
  let planAmount = '19.99';
  let approvalOrigin = 'https://www.sandbox.paypal.com';
  const sandbox = async (address, options) => {
    const url = new URL(address);
    assert.equal(url.origin, 'https://api-m.sandbox.paypal.com');
    assert.equal(options.redirect, 'error');
    if (url.pathname.endsWith('/token')) return Response.json({ access_token: 'mock' });
    if (url.pathname.endsWith('/P-PRO')) return Response.json({
      status: 'ACTIVE', billing_cycles: [{ tenure_type: 'REGULAR', total_cycles: 0,
        frequency: { interval_unit: 'MONTH', interval_count: 1 },
        pricing_scheme: { fixed_price: { currency_code: 'USD', value: planAmount } } }],
    });
    if (url.pathname.endsWith('/subscriptions')) {
      create = JSON.parse(options.body);
      return Response.json({ id: 'I-TEST', links: [{ rel: 'approve', href: approvalOrigin + '/checkout' }] });
    }
    assert.equal(url.pathname, '/v1/billing/subscriptions/I-TEST');
    return Response.json({ id: 'I-TEST', custom_id: create.custom_id, status, plan_id: 'P-PRO', quantity: '1',
      billing_info: { last_payment: { amount: { currency_code: 'USD', value: paid }, time: new Date(Date.now()-60000).toISOString() },
        next_billing_time: new Date(Date.now()+86400000).toISOString() } });
  };
  planAmount = '4.99';
  assert.equal((await billing(checkout.clone(), env, actor, sandbox)).status, 503);
  planAmount = '19.99';
  approvalOrigin = 'https://www.paypal.com';
  assert.equal((await billing(checkout.clone(), env, actor, sandbox)).status, 503);
  approvalOrigin = 'https://www.sandbox.paypal.com';
  assert.equal((await billing(checkout.clone(), env, actor, sandbox)).status, 200);
  const session = new URL(create.application_context.return_url).searchParams.get('checkout');
  const confirmation = request('/account/billing/test-confirm', { session });
  assert.equal((await billing(confirmation.clone(), env, { ...actor, email: 'other@example.org' }, sandbox)).status, 403);
  status = 'APPROVAL_PENDING';
  assert.equal((await billing(confirmation.clone(), env, actor, sandbox)).status, 403);
  status = 'ACTIVE';
  paid = '4.99';
  assert.equal((await billing(confirmation.clone(), env, actor, sandbox)).status, 403);
  paid = '19.99';
  assert.equal((await billing(confirmation.clone(), env, actor, sandbox)).status, 200);
  assert.equal((await env.DB.prepare('SELECT tier FROM subscriptions WHERE email = ?').bind(actor.email).first()).tier, 'professional');
  await env.DB.prepare('DELETE FROM subscriptions WHERE email = ?').bind(actor.email).run();
  assert.equal((await billing(confirmation.clone(), env, actor, sandbox)).status, 409);
  assert.equal(await env.DB.prepare('SELECT tier FROM subscriptions WHERE email = ?').bind(actor.email).first(), undefined);
});

test('cutover admits a signed Python projection and gates direct article URLs', async () => {
  const { createHmac } = await import('node:crypto');
  const env = { DB: database(), EDITORIAL_BRIDGE_SECRET: 'test-key-only'.repeat(4), REGIONAL_INPUT: 'bridge' };
  const stamp = Date.now();
  const xml = '<rss><channel><item><title>Cutover story</title><link>https://police.example.gov/news</link><guid>stable-cutover</guid></item></channel></rss>';
  const send = (at, feed) => {
    const body = JSON.stringify({ records: [], publication: feed });
    return route(new Request(origin + '/internal/editorial-snapshot', {
      method: 'POST', body,
      headers: {
        'X-Editorial-Timestamp': String(at),
        'X-Editorial-Signature': createHmac('sha256', env.EDITORIAL_BRIDGE_SECRET)
          .update(at + '.' + body).digest('hex'),
      },
    }), env);
  };
  assert.equal((await (await send(stamp, xml)).json()).accepted, true);
  const story = await env.DB.prepare('SELECT id, title FROM articles').first();
  assert.equal(story.title, 'Cutover story');
  const publicArticle = '/articles/'+story.id;
  assert.equal((await route(request(publicArticle), env)).status, 404);
  const feed = async () => (await route(request('/feeds/platform.xml'), env)).text();
  assert.doesNotMatch(await feed(), /Cutover story/);
  await env.DB.prepare('UPDATE articles SET available_since = ?')
    .bind(new Date(stamp - 901000).toISOString()).run();
  assert.match(await feed(), new RegExp(story.id));
  assert.equal((await route(request(publicArticle), env)).status, 200);
  assert.equal((await (await send(stamp - 1, xml.replace('Cutover story', 'Stale replay'))).json()).accepted, false);
  assert.doesNotMatch(await feed(), /Stale replay/);
  await route(request('/admin/actions', { action: 'suppress', target: story.id }), env, owner);
  assert.equal((await (await send(stamp + 1, xml.replace('Cutover story', 'Corrected story'))).json()).accepted, true);
  assert.doesNotMatch(await feed(), /Corrected story/);
  assert.equal((await route(request(publicArticle), env)).status, 404);
  await route(request('/admin/actions', { action: 'restore', target: story.id }), env, owner);
  assert.match(await feed(), /Corrected story/);
  await runCollection(env.DB, async source => {
    assert.equal(Boolean(source.trustedPublication), false);
    return [];
  }, env.REGIONAL_INPUT);
  assert.match(await feed(), /Corrected story/);
});
