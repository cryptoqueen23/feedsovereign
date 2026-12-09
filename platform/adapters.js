import { XMLParser, XMLValidator } from 'fast-xml-parser';

export const sources = {
  regional: {
    name: 'Published Central Texas Public Safety',
    url: 'https://cryptoqueen23.github.io/feedsovereign/feeds/mugshots-gone-wild.xml',
    trustedPublication: true,
  },
  hays: {
    name: 'Hays County Sheriff’s Office',
    url: 'https://www.hayscountytx.gov/RSSFeed.aspx?ModID=1&CID=Sheriffs-Office-News-8',
  },
  roundrock: {
    name: 'Round Rock Police Department',
    url: 'https://www.roundrocktexas.gov/news/?_department=police',
    html: {
      card: '.facetwp-template article.department-category-police',
      title: '.elementor-post__title a',
      date: '.elementor-post-date',
    },
  },
};

export class SourceFormatError extends TypeError {}

const xml = new XMLParser({ ignoreAttributes: false, parseTagValue: false, trimValues: true });

function list(value) {
  return value == null ? [] : Array.isArray(value) ? value : [value];
}

function text(value) {
  return (typeof value === 'string' ? value : value?.['#text'] ?? '')
    .replace(/<[^>]*>/g, ' ').replace(/\s+/g, ' ').trim();
}

function article(raw, origin, allowExternal = false) {
  const title = text(raw.title).slice(0, 300);
  const date = Date.parse(raw.date);
  if (!title || !raw.link) return null;
  let link;
  try {
    link = new URL(raw.link, origin);
  } catch {
    return null;
  }
  if (link.protocol !== 'https:' || (!allowExternal && link.origin !== new URL(origin).origin) || link.username || link.password) return null;
  return {
    key: text(raw.key).slice(0, 800) || link.href,
    title,
    summary: text(raw.summary).slice(0, 1600),
    link: link.href,
    published: Number.isFinite(date) ? new Date(date).toISOString() : null,
  };
}

export function parseFeed(content, origin, allowExternal = false) {
  if (/<!DOCTYPE|<!ENTITY/i.test(content) || XMLValidator.validate(content) !== true) {
    throw new SourceFormatError('Invalid RSS or Atom');
  }
  const root = xml.parse(content);
  if (root.rss?.channel) {
    return list(root.rss.channel.item).slice(0, 40).map(item => article({
      title: item.title, link: text(item.link), key: item.guid,
      summary: item.description, date: item.pubDate,
    }, origin, allowExternal)).filter(Boolean);
  }
  if (Object.hasOwn(root, 'feed')) {
    return list(root.feed.entry).slice(0, 40).map(item => article({
      title: item.title,
      link: list(item.link).find(link => !link['@_rel'] || link['@_rel'] === 'alternate')?.['@_href'],
      key: item.id, summary: item.summary, date: item.published || item.updated,
    }, origin, allowExternal)).filter(Boolean);
  }
  throw new SourceFormatError('Expected RSS or Atom');
}

export async function parseNewsroom(content, source) {
  const rows = [];
  let current;
  const rewriter = new HTMLRewriter()
    .on(source.html.card, { element() { current = {}; rows.push(current); } })
    .on(`${source.html.card} ${source.html.title}`, {
      element(link) { if (current) current.link = link.getAttribute('href'); },
      text(chunk) { if (current) current.title = (current.title ?? '') + chunk.text; },
    })
    .on(`${source.html.card} ${source.html.date}`, {
      text(chunk) { if (current) current.date = (current.date ?? '') + chunk.text; },
    });
  await rewriter.transform(new Response(content, { headers: { 'Content-Type': 'text/html' } })).text();
  if (!rows.length) throw new SourceFormatError('Newsroom layout was not recognized');
  return rows.slice(0, 40).map(row => article(row, source.url)).filter(Boolean);
}

export async function collectSource(source) {
  const response = await fetch(source.url, {
    redirect: 'error', signal: AbortSignal.timeout(8000),
    headers: { 'User-Agent': 'FeedSovereign (+https://github.com/cryptoqueen23/feedsovereign)' },
  });
  if (!response.ok || !response.body) throw new Error('Source unavailable');
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let length = 0;
  let content = '';
  try {
    for (let chunk = await reader.read(); !chunk.done; chunk = await reader.read()) {
      length += chunk.value.byteLength;
      if (length > 1_500_000) throw new Error('Source response too large');
      content += decoder.decode(chunk.value, { stream: true });
    }
    content += decoder.decode();
  } finally {
    await reader.cancel();
  }
  return source.html ? parseNewsroom(content, source) : parseFeed(content, source.url, source.trustedPublication === true);
}
