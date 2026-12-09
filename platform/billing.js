const cents = { professional: 1999, premium: 499 };
const response = (data, status = 200) => Response.json(data, {
  status, headers: { 'Cache-Control': 'no-store' },
});

export async function billing(request, env, actor, call = fetch) {
  if (!actor || actor.role !== 'reader') return response({ error: 'Reader sign-in required' }, 403);
  const url = new URL(request.url);
  if (request.method !== 'POST' || request.headers.get('Origin') !== url.origin ||
      request.headers.get('Content-Type')?.split(';')[0] !== 'application/json') {
    return response({ error: 'Invalid billing request' }, 403);
  }
  if (!/^sk_test_[A-Za-z0-9]+$/.test(env.STRIPE_TEST_SECRET || '')) {
    return response({ error: 'Test checkout is unavailable' }, 503);
  }
  let input;
  try { input = await request.json(); } catch { return response({ error: 'Invalid billing request' }, 400); }
  const stripe = async (path, form) => {
    const upstream = await call('https://api.stripe.com/v1/' + path, {
      method: form ? 'POST' : 'GET', redirect: 'error',
      headers: { Authorization: 'Bearer ' + env.STRIPE_TEST_SECRET,
        ...(form ? { 'Content-Type': 'application/x-www-form-urlencoded' } : {}) },
      body: form, signal: AbortSignal.timeout(8000),
    });
    if (!upstream.ok) throw new Error('Stripe test request failed');
    const data = await upstream.json();
    if (data.livemode !== false) throw new Error('Non-test Stripe response');
    return data;
  };
  const priceFor = tier => tier === 'professional' ? env.STRIPE_PRO_TEST_PRICE : env.STRIPE_PREMIUM_TEST_PRICE;
  if (url.pathname === '/account/billing/test-checkout') {
    const tier = input?.tier;
    if (!Object.hasOwn(cents, tier)) return response({ error: 'Unknown subscription tier' }, 400);
    if (actor.tier !== 'free') return response({ error: 'A subscription is already active' }, 409);
    const priceId = priceFor(tier);
    if (!/^price_[A-Za-z0-9]+$/.test(priceId || '')) return response({ error: 'Test price unavailable' }, 503);
    const price = await stripe('prices/' + priceId);
    if (!price.active || price.currency !== 'usd' || price.unit_amount !== cents[tier] ||
        price.recurring?.interval !== 'month' || price.recurring?.interval_count !== 1) {
      return response({ error: 'Test price does not match the configured tier' }, 503);
    }
    const session = await stripe('checkout/sessions', new URLSearchParams({
      mode: 'subscription', client_reference_id: actor.email, customer_email: actor.email,
      'line_items[0][price]': priceId, 'line_items[0][quantity]': '1',
      success_url: url.origin + '/account/reader?checkout={CHECKOUT_SESSION_ID}', cancel_url: url.origin + '/account/reader',
    }));
    if (!session.url || new URL(session.url).origin !== 'https://checkout.stripe.com') {
      return response({ error: 'Test checkout was not created' }, 503);
    }
    return response({ url: session.url });
  }
  // Exchange only the signed-in reader's completed test checkout for a time-limited entitlement.
  if (!/^cs_test_[A-Za-z0-9]+$/.test(input?.session || '')) return response({ error: 'Invalid test session' }, 400);
  const query = new URLSearchParams([['expand[]', 'subscription']]);
  const session = await stripe('checkout/sessions/' + input.session + '?' + query);
  const subscription = session.subscription;
  const items = subscription?.items?.data;
  const item = items?.length === 1 ? items[0] : null;
  const tier = Object.keys(cents).find(name => priceFor(name) && priceFor(name) === item?.price?.id);
  const end = item?.current_period_end ?? subscription?.current_period_end;
  const valid = session.client_reference_id === actor.email && session.mode === 'subscription' &&
    session.status === 'complete' && session.payment_status === 'paid' && subscription?.livemode === false &&
    subscription.status === 'active' && item?.quantity === 1 && tier &&
    Number.isSafeInteger(end) && end * 1000 > Date.now() && end * 1000 <= Date.now() + 32 * 86400000;
  if (!valid) return response({ error: 'Test subscription could not be verified' }, 403);
  const expire = new Date(end * 1000).toISOString();
  const [consumed] = await env.DB.batch([
    env.DB.prepare('INSERT OR IGNORE INTO consumed_checkout VALUES (?)').bind(input.session),
    env.DB.prepare(`INSERT INTO subscriptions SELECT ?, ?, ? WHERE changes() > 0
      ON CONFLICT(email) DO UPDATE SET tier = excluded.tier, expires_at = excluded.expires_at
      WHERE subscriptions.expires_at < excluded.expires_at`).bind(actor.email, tier, expire),
  ]);
  if (!consumed.meta.changes) return response({ error: 'Test checkout was already confirmed' }, 409);
  return response({ tier, expires: expire });
}
