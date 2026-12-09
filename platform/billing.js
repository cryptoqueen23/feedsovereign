const prices = { professional: '19.99', premium: '4.99' };
const sandbox = 'https://api-m.sandbox.paypal.com';
const response = (data, status = 200) => Response.json(data, {
  status, headers: { 'Cache-Control': 'no-store' },
});
const subscriptionId = /^I-[A-Z0-9]+$/;

export async function billing(request, env, actor, call = fetch) {
  if (!actor || actor.role !== 'reader') return response({ error: 'Reader sign-in required' }, 403);
  const url = new URL(request.url);
  if (request.method !== 'POST' || request.headers.get('Origin') !== url.origin ||
      request.headers.get('Content-Type')?.split(';')[0] !== 'application/json') {
    return response({ error: 'Invalid billing request' }, 403);
  }
  if (!env.PAYPAL_SANDBOX_CLIENT_ID || !env.PAYPAL_SANDBOX_SECRET) {
    return response({ error: 'PayPal Sandbox checkout is unavailable' }, 503);
  }
  let input;
  try { input = await request.json(); } catch { return response({ error: 'Invalid billing request' }, 400); }
  const plans = { professional: env.PAYPAL_PRO_SANDBOX_PLAN, premium: env.PAYPAL_PREMIUM_SANDBOX_PLAN };
  const checkout = url.pathname === '/account/billing/test-checkout';
  if (checkout && !Object.hasOwn(prices, input?.tier)) return response({ error: 'Unknown subscription tier' }, 400);
  if (checkout && actor.tier !== 'free') return response({ error: 'A subscription is already active' }, 409);
  let pending;
  if (!checkout) {
    if (!/^[a-f0-9-]{36}$/.test(input?.session || '')) return response({ error: 'Invalid checkout reference' }, 400);
    pending = await env.DB.prepare('SELECT * FROM paypal_checkout WHERE reference = ? AND email = ?')
      .bind(input.session, actor.email).first();
    if (!pending) return response({ error: 'Checkout could not be verified' }, 403);
  }
  const tier = checkout ? input.tier : pending.tier;
  const plan = plans[tier];
  if (!/^P-[A-Z0-9]+$/.test(plan || '')) return response({ error: 'Sandbox plan unavailable' }, 503);
  const token = await call(sandbox + '/v1/oauth2/token', {
    method: 'POST', redirect: 'error', signal: AbortSignal.timeout(8000),
    headers: { Authorization: 'Basic ' + btoa(env.PAYPAL_SANDBOX_CLIENT_ID + ':' + env.PAYPAL_SANDBOX_SECRET),
      'Content-Type': 'application/x-www-form-urlencoded' },
    body: 'grant_type=client_credentials',
  });
  if (!token.ok) return response({ error: 'PayPal Sandbox authorization failed' }, 503);
  const { access_token: accessToken } = await token.json();
  if (!accessToken) return response({ error: 'PayPal Sandbox authorization failed' }, 503);
  const paypal = async (path, body) => {
    const result = await call(sandbox + '/v1/billing/' + path, {
      method: body ? 'POST' : 'GET', redirect: 'error', signal: AbortSignal.timeout(8000),
      headers: { Authorization: 'Bearer ' + accessToken, 'Content-Type': 'application/json' },
      body: body ? JSON.stringify(body) : undefined,
    });
    if (!result.ok) throw new Error('PayPal Sandbox request failed');
    return result.json();
  };
  if (checkout) {
    const details = await paypal('plans/' + plan);
    const cycle = details.billing_cycles?.length === 1 ? details.billing_cycles[0] : null;
    const fixedPrice = cycle?.pricing_scheme?.fixed_price;
    const setupFee = details.payment_preferences?.setup_fee?.value ?? '0';
    if (details.status !== 'ACTIVE' || cycle?.tenure_type !== 'REGULAR' || cycle.total_cycles !== 0 ||
        cycle.frequency?.interval_unit !== 'MONTH' || cycle.frequency.interval_count !== 1 ||
        fixedPrice?.currency_code !== 'USD' || fixedPrice.value !== prices[tier] || !/^0(?:\.0+)?$/.test(setupFee)) {
      return response({ error: 'PayPal Sandbox plan does not match this tier' }, 503);
    }
    const reference = crypto.randomUUID();
    const subscription = await paypal('subscriptions', {
      plan_id: plan, quantity: '1', custom_id: reference,
      application_context: {
        user_action: 'SUBSCRIBE_NOW',
        return_url: url.origin + '/account/reader?checkout=' + reference,
        cancel_url: url.origin + '/account/reader',
      },
    });
    const approval = subscription.links?.find(link => link.rel === 'approve')?.href;
    if (!subscriptionId.test(subscription.id) || !approval || new URL(approval).origin !== 'https://www.sandbox.paypal.com') {
      return response({ error: 'PayPal Sandbox approval was not created' }, 503);
    }
    await env.DB.prepare('INSERT INTO paypal_checkout VALUES (?, ?, ?, ?)')
      .bind(reference, subscription.id, actor.email, tier).run();
    return response({ url: approval });
  }
  const subscription = await paypal('subscriptions/' + pending.subscription_id);
  const last = subscription.billing_info?.last_payment;
  const end = Date.parse(subscription.billing_info?.next_billing_time);
  const paidAt = Date.parse(last?.time);
  if (subscription.id !== pending.subscription_id || subscription.custom_id !== pending.reference ||
      subscription.plan_id !== plan || subscription.plan_overridden === true || subscription.status !== 'ACTIVE' ||
      subscription.quantity !== '1' || last?.amount?.currency_code !== 'USD' ||
      last.amount.value !== prices[tier] || !Number.isFinite(paidAt) || paidAt > Date.now() ||
      end <= Date.now() || end <= paidAt || end > Date.now() + 32 * 86400000 || !Number.isFinite(end)) {
    return response({ error: 'Paid PayPal Sandbox period could not be verified' }, 403);
  }
  const expire = new Date(end).toISOString();
  const [consumed] = await env.DB.batch([
    env.DB.prepare('INSERT OR IGNORE INTO consumed_checkout VALUES (?)').bind(pending.subscription_id),
    env.DB.prepare(`INSERT INTO subscriptions SELECT ?, ?, ? WHERE changes() > 0
      ON CONFLICT(email) DO UPDATE SET tier = excluded.tier, expires_at = excluded.expires_at
      WHERE subscriptions.expires_at < excluded.expires_at`).bind(actor.email, tier, expire),
  ]);
  if (!consumed.meta.changes) return response({ error: 'Test checkout was already confirmed' }, 409);
  return response({ tier, expires: expire });
}
