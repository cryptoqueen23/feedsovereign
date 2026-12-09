export function dashboard() {
  return new Response(`<!doctype html>
<html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>FeedSovereign Administration</title>
<style>body{font:1rem/1.5 system-ui;max-width:52rem;margin:auto;padding:1rem;color:#182436;background:#f6f7fa}main section{margin-block:1.5rem}article{background:white;border:1px solid #aab5c3;border-radius:.5rem;padding:1rem;margin:.75rem 0}button,input,textarea{font:inherit;min-height:44px}input:not([type=checkbox]),textarea{display:block;width:min(100%,32rem);box-sizing:border-box}button{margin:.25rem}label{display:block}:focus-visible{outline:3px solid #005ba8;outline-offset:3px}a{color:#00487f}</style>
<header><h1>FeedSovereign Administration</h1><p>FeedSovereign by Phoenix Tech</p></header>
<button id="refresh" type="button">Collect sources</button>
<p id="status" role="status"></p><main id="content"></main>
<script>
const content = document.querySelector('#content');
const status = document.querySelector('#status');
function element(parent, tag, value) {
  const node = document.createElement(tag);
  if (value) node.textContent = value;
  parent.append(node);
  return node;
}
async function action(name, target, details = {}) {
  status.textContent = 'Saving…';
  try {
    const response = await fetch('/admin/actions', {
      method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({action: name, target, ...details})
    });
    const result = await response.json();
    if (!response.ok) throw Error(result.error);
    await load();
    status.textContent = result.started === false ? 'Collection already running.' :
      result.changed === false ? 'No change was needed.' : 'Done.';
  } catch (error) { status.textContent = error.message || 'Request failed.'; }
}
function button(parent, title, run) {
  const node = element(parent, 'button', title);
  node.type = 'button';
  node.onclick = run;
}
function section(title) {
  const node = element(content, 'section');
  element(node, 'h2', title);
  return node;
}
function label(parent, title, control) {
  const node = element(parent, 'label', title);
  return element(node, control);
}
function article(parent, item) {
  const card = element(parent, 'article');
  element(card, 'h3', item.title);
  element(card, 'p', item.summary);
  const link = element(card, 'a', 'Open official source or article');
  link.href = item.link;
  return card;
}
async function load() {
  const response = await fetch('/admin/data');
  if (!response.ok) throw Error('Administration is unavailable.');
  const data = await response.json();
  content.replaceChildren();
  const health = section('Source health');
  for (const row of data.health) {
    const card = element(health, 'article');
    element(card, 'h3', row.id);
    element(card, 'p', row.status + ' · ' + row.item_count + ' items');
    element(card, 'p', 'Checked ' + (row.checked_at || 'never') + ' · Last successful check ' + (row.succeeded_at || 'none'));
    button(card, row.enabled ? 'Disable source' : 'Enable source',
      () => action(row.enabled ? 'disable_source' : 'enable_source', row.id));
  }
  const timeline = section('Article timeline');
  for (const item of data.timeline) {
    const card = article(timeline, item);
    const removed = item.state === 'suppressed';
    button(card, removed ? 'Restore article' : 'Remove article',
      () => action(removed ? 'restore' : 'suppress', item.id));
  }
  const review = section('Private source review');
  for (const item of data.review) {
    const card = article(review, item);
    const title = label(card, 'Reviewed public notice title', 'input');
    const summary = label(card, 'Reviewed public notice summary', 'textarea');
    const check = label(card, 'I verified that this is a general public notice without private identities or booking imagery.', 'input');
    check.type = 'checkbox';
    button(card, 'Publish reviewed notice', () => action('publish_notice', item.id,
      {title: title.value, summary: summary.value, generalNotice: check.checked}));
  }
  const arrestReview = section('Private arrest verification snapshot');
  for (const record of data.editorial) {
    const card = element(arrestReview, 'article');
    element(card, 'h3', [record.agency, record.report_number].filter(Boolean).join(' · '));
    element(card, 'p', record.name_status);
    for (const candidate of record.candidates || []) {
      element(card, 'p', [candidate.name, candidate.adulthood, candidate.photo_status].filter(Boolean).join(' · '));
    }
  }
  if (data.actor.role === 'owner') {
    const subscriptions = section('Test subscription management');
    const address = label(subscriptions, 'Reader email', 'input');
    address.type = 'email';
    const tier = label(subscriptions, 'Tier', 'select');
    for (const name of ['premium','professional']) element(tier, 'option', name).value = name;
    button(subscriptions, 'Grant 30-day test access', () => action('set_subscription',
      address.value.trim().toLowerCase(), {tier: tier.value, days: 30}));
    for (const item of data.subscriptions) {
      const line = element(subscriptions, 'article', item.email+' · '+item.tier+' · '+item.expires_at);
      button(line, 'Revoke subscription', () => action('remove_subscription', item.email));
    }
    const permissions = section('Administrator access');
    const email = label(permissions, 'Administrator email', 'input');
    email.type = 'email';
    button(permissions, 'Authorize administrator', () => action('add_admin', email.value.trim().toLowerCase()));
    for (const admin of data.admins) {
      const card = element(permissions, 'article', admin.email);
      button(card, 'Revoke access', () => action('remove_admin', admin.email));
    }
  }
  const log = section('Activity');
  for (const event of data.activity) element(log, 'p', [event.at, event.actor, event.action, event.target].join(' · '));
}
document.querySelector('#refresh').onclick = () => action('refresh');
load().catch(error => { status.textContent = error.message; });
</script></html>`, {
    headers: {
      'Content-Type': 'text/html; charset=utf-8', 'Cache-Control': 'private, no-store',
      'X-Content-Type-Options': 'nosniff',
      'Content-Security-Policy': "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'",
      'Referrer-Policy': 'no-referrer',
    },
  });
}
