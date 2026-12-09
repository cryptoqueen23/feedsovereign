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
  // Older snapshots cannot replace a newer review queue. Replays are idempotent.
  const result = await env.DB.prepare(`
    INSERT INTO editorial_snapshot VALUES (1, ?, ?)
    ON CONFLICT(id) DO UPDATE SET received_at = excluded.received_at, records_json = excluded.records_json
    WHERE editorial_snapshot.received_at < excluded.received_at
  `).bind(Number(sent), JSON.stringify(snapshot.records)).run();
  return Response.json({ accepted: Boolean(result.meta.changes) }, { headers: { 'Cache-Control': 'no-store' } });
}
