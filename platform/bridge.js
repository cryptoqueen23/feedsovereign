import { articleId } from './article_id.js';
import { parseFeed, sources } from './adapters.js';
const encoder = new TextEncoder();
const MAX_BYTES = 524288;
const reject = status => Response.json({ error: 'Snapshot rejected' }, {
  status, headers: { 'Cache-Control': 'no-store' },
});

export async function receiveSnapshot(request, env, timestamp = Date.now()) {
  if (!env.EDITORIAL_BRIDGE_SECRET || env.EDITORIAL_BRIDGE_SECRET.length < 32) return reject(503);
  const sent = request.headers.get('X-Editorial-Timestamp') || '';
  const signature = request.headers.get('X-Editorial-Signature') || '';
  if (!/^\d{13}$/.test(sent) || Math.abs(timestamp - Number(sent)) > 300000 ||
      !/^[a-f0-9]{64}$/.test(signature) || !request.body) return reject(403);
  const chunks = [];
  const reader = request.body.getReader();
  let total = 0;
  try {
    for (let part = await reader.read(); !part.done; part = await reader.read()) {
      total += part.value.byteLength;
      if (total > MAX_BYTES) return reject(413);
      chunks.push(part.value);
    }
  } finally {
    await reader.cancel();
  }
  const prefix = encoder.encode(sent + '.');
  const signed = new Uint8Array(prefix.length + total);
  signed.set(prefix);
  let offset = prefix.length;
  for (const chunk of chunks) {
    signed.set(chunk, offset);
    offset += chunk.byteLength;
  }
  const key = await crypto.subtle.importKey('raw', encoder.encode(env.EDITORIAL_BRIDGE_SECRET),
    { name: 'HMAC', hash: 'SHA-256' }, false, ['verify']);
  const bytes = Uint8Array.from(signature.match(/../g), hex => Number.parseInt(hex, 16));
  if (!await crypto.subtle.verify('HMAC', key, bytes, signed)) return reject(403);
  let snapshot;
  try {
    snapshot = JSON.parse(new TextDecoder('utf-8', { fatal: true }).decode(signed.subarray(prefix.length)));
  } catch {
    return reject(400);
  }
  if (!Array.isArray(snapshot?.records) || !snapshot.records.every(record =>
    record && typeof record === 'object' && /^[a-f0-9]{24}$/.test(record.article_id))) return reject(400);
  const isCutover = Object.hasOwn(snapshot, 'publication');
  if (isCutover && (env.REGIONAL_INPUT !== 'bridge' || typeof snapshot.publication !== 'string')) {
    return reject(409);
  }
  const store = env.DB.prepare(`
    INSERT INTO editorial_snapshot VALUES (1, ?, ?)
    ON CONFLICT(id) DO UPDATE SET received_at = excluded.received_at, records_json = excluded.records_json
    WHERE editorial_snapshot.received_at < excluded.received_at
  `).bind(Number(sent), JSON.stringify(snapshot.records));
  if (!isCutover) {
    const result = await store.run();
    return Response.json({ accepted: Boolean(result.meta.changes) }, { headers: { 'Cache-Control': 'no-store' } });
  }
  let records;
  try {
    records = parseFeed(snapshot.publication, sources.regional.url, true);
  } catch {
    return reject(400);
  }
  const stamp = new Date(Number(sent)).toISOString();
  const rows = await Promise.all([...new Map(records.map(row => [row.key, row])).values()]
    .map(async row => ({ ...row, id: await articleId('regional', row.key) })));
  // SQLite changes() connects the replay check, source checkpoint and article writes
  // within the same D1 batch. Preserve availability dates and editorial suppression.
  const [result] = await env.DB.batch([
    store,
    env.DB.prepare(`
      INSERT INTO sources (id, status, checked_at, succeeded_at, item_count)
      SELECT 'regional', ?, ?, ?, ? WHERE changes() > 0
      ON CONFLICT(id) DO UPDATE SET status = excluded.status, checked_at = excluded.checked_at,
        succeeded_at = excluded.succeeded_at, item_count = excluded.item_count, failures = 0, retry_at = NULL
    `).bind(rows.length ? 'ok' : 'empty', stamp, stamp, rows.length),
    env.DB.prepare(`
      INSERT INTO articles (id, source_id, original_guid, title, summary, link, published_at,
                            state, collected_at, available_since)
      SELECT json_extract(value, '$.id'), 'regional', json_extract(value, '$.key'),
             json_extract(value, '$.title'), json_extract(value, '$.summary'), json_extract(value, '$.link'),
             json_extract(value, '$.published'), 'published', ?, ?
      FROM json_each(?) WHERE changes() > 0
      ON CONFLICT(id) DO UPDATE SET title = excluded.title, summary = excluded.summary,
        link = excluded.link, published_at = excluded.published_at, collected_at = excluded.collected_at
    `).bind(stamp, stamp, JSON.stringify(rows)),
  ]);
  return Response.json({ accepted: Boolean(result.meta.changes) }, { headers: { 'Cache-Control': 'no-store' } });
}
