import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { DatabaseSync } from 'node:sqlite';
import { test } from 'node:test';
import { parseFeed } from './adapters.js';
import { identity, route, runCollection } from './worker.js';

function database() {
  const sqlite = new DatabaseSync(':memory:');
  sqlite.exec(readFileSync(new URL('./migrations/0001_collection.sql', import.meta.url), 'utf8'));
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
