export function reader(account) {
  return new Response(`<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>FeedSovereign Reader</title>
<style>body{font:1rem/1.5 system-ui;margin:auto;max-width:48rem;padding:1rem;color:#182436}button,a,input{font:inherit}button{min-height:44px}article{border-bottom:1px solid #aab5c3;padding:1rem 0}a{color:#00487f}:focus-visible{outline:3px solid #005ba8;outline-offset:3px}</style>
<main><h1>FeedSovereign Reader</h1><p>FeedSovereign by Phoenix Tech</p>
<nav><a href="/reader">Public reader</a> · <a href="/account/reader">Subscriber sign-in</a> · <a href="${account ? '/account/feed.xml' : '/feeds/platform.xml'}">RSS feed</a></nav>
${account ? '<p>PayPal Sandbox subscriptions only</p><button data-tier="professional">Test Professional · $19.99/month</button> <button data-tier="premium">Test Premium · $4.99/month</button>' : ''}
<p role="status" id="status"></p><label>Search <input id="search" type="search"></label><div id="articles"></div></main>
<script>
const articles = document.querySelector('#articles');
const search = document.querySelector('#search');
const status = document.querySelector('#status');
let rows = [];
function render() {
  articles.replaceChildren();
  for (const item of rows.filter(article => (article.title+' '+article.summary).toLowerCase().includes(search.value.toLowerCase()))) {
    const card = document.createElement('article');
    const heading = document.createElement('h2');
    const link = document.createElement('a');
    link.href = item.link;
    link.textContent = item.title;
    heading.append(link);
    const summary = document.createElement('p');
    summary.textContent = item.summary;
    card.append(heading, summary);
    articles.append(card);
  }
}
async function load() {
  const result = await fetch('${account ? '/account/api/articles' : '/api/articles'}');
  if (!result.ok) throw Error('Reader unavailable');
  rows = (await result.json()).articles;
  render();
}
async function payment(path, payload) {
  const response = await fetch('/account/billing/'+path, {
    method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload),
  });
  const data = await response.json();
  if (!response.ok) throw Error(data.error);
  return data;
}
for (const button of document.querySelectorAll('[data-tier]')) button.onclick = async () => {
  try { location.assign((await payment('test-checkout', {tier:button.dataset.tier})).url); }
  catch (error) { status.textContent = error.message; }
};
const session = new URLSearchParams(location.search).get('checkout');
if (session && ${account}) {
  payment('test-confirm', {session}).then(result => {
    history.replaceState(null, '', '/account/reader');
    status.textContent = 'Verified test subscription: '+result.tier;
    return load();
  }).catch(error => { status.textContent = error.message; });
}
search.oninput = render;
load().catch(error => { status.textContent = error.message; });
setInterval(() => { if (!document.hidden) load().catch(error => { status.textContent = error.message; }); }, 30000);
</script></html>`, { headers: {
    'Content-Type': 'text/html; charset=utf-8', 'Cache-Control': 'private, no-store',
    'Referrer-Policy': 'no-referrer', 'X-Content-Type-Options': 'nosniff',
    'Content-Security-Policy': "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'",
  } });
}
