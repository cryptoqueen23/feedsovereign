#!/usr/bin/env python3
"""Build RSS 2.0 from trusted configured websites, never invent source details."""
import html,json,re,sys,urllib.parse,calendar
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime,timezone
from calendar import timegm
from email.utils import format_datetime,parsedate_to_datetime
from pathlib import Path
from time import sleep
from xml.etree import ElementTree as ET
import feedparser,requests
from placeholders import DISCLOSURE
from bs4 import BeautifulSoup

ROOT=Path(__file__).resolve().parents[1]
HEADERS={"User-Agent":"FeedSovereign/0.1 (+https://github.com/cryptoqueen23/feedsovereign)"}
ET.register_namespace("media","http://search.yahoo.com/mrss/")

def plain(s,n=3000):
    return re.sub(r"\s+"," ",BeautifulSoup(str(s or ""),"html.parser").get_text(" ",strip=True)).strip()[:n]

def summary(s):
    words=plain(s).split()
    return " ".join(words[:45])+("…" if len(words)>45 else "")

def link(s,base):
    url=urllib.parse.urljoin(base,s or "")
    p=urllib.parse.urlsplit(url)
    return url if p.scheme in ("http","https") and p.hostname else None

def fetch(url):
    for attempt in range(2):
        try:
            response = requests.get(url, headers=HEADERS, timeout=(5, 12))
            response.raise_for_status()
            if len(response.content) > 3_000_000:
                raise ValueError("Source too large")
            return response
        except requests.HTTPError as error:
            if attempt or error.response.status_code not in {500, 502, 503, 504}:
                raise
        except (requests.ConnectionError, requests.Timeout):
            if attempt:
                raise
        sleep(0.5)


def record_health(rows, previous):
    """Preserve observation times across failed builds without treating empty feeds as failures."""
    previous_by_slug = {row["slug"]: row for row in previous}
    for row in rows:
        old = previous_by_slug.get(row["slug"], {})
        failed = row["status"] == "error"
        row["retained"] = failed and row["count"] > 0
        row["last_successful_check"] = (
            old.get("last_successful_check") or (old.get("checked") if old.get("status") in {"ok", "no_items"} else None)
        ) if failed else row["checked"]
    return rows


def discover(site):
    r=fetch(site)
    if r.text.lstrip().startswith(("<?xml","<rss","<feed")): return r.url
    soup=BeautifulSoup(r.text,"html.parser")
    for a in soup.select('link[rel="alternate"][type]'):
        if "rss+xml" in a.get("type","") or "atom+xml" in a.get("type",""):
            return link(a.get("href"),r.url)
    return None

def extract_feed(url):
    r=fetch(url); parsed=feedparser.parse(r.content)
    if not parsed.version or parsed.bozo:
        raise ValueError("Unrecognized or malformed RSS/Atom response")
    result=[]
    for e in parsed.entries[:30]:
        url=link(e.get("link"),r.url); title=plain(e.get("title"),250)
        if not url or not title: continue
        desc=e.get("summary") or e.get("description") or ""
        if not desc and e.get("content"):desc=e.content[0].get("value","")
        result.append(dict(title=title,url=url,summary=summary(desc),date=format_datetime(datetime.fromtimestamp(calendar.timegm(e.published_parsed),timezone.utc)) if e.get("published_parsed") else None,image=None))
    return list({it["url"]:it for it in result}.values())

def extract_site(url):
    r=fetch(url);soup=BeautifulSoup(r.text,"html.parser")
    for bad in soup(["script","style","nav","footer","noscript"]):bad.decompose()
    result=[];seen=set()
    for a in soup.select('main a[href], article a[href], a[href*="articleID="], a[href*="/news/"]'):
        u=link(a.get("href"),r.url); title=plain(a.get_text(" ",strip=True),250)
        if not u or u in seen or len(title)<8 or title.lower() in ("see all news","view all news","read more","latest news"):continue
        if urllib.parse.urlsplit(u).hostname.removeprefix("www.") != urllib.parse.urlsplit(r.url).hostname.removeprefix("www."):continue
        if re.search(r"\b(?:staff login|sign in|log in|employee portal)\b",title,re.I):continue
        path=urllib.parse.urlsplit(u).path.lower()
        if title.lower() in ("see all news","view all news","read more","all news") or path.rstrip("/") in ("/news","/news/index.php"):continue
        if not (a.find_parent("article") or any(x in (path+"?"+urllib.parse.urlsplit(u).query).lower() for x in ("/news/","/article/","articleid=","/story/"))):continue
        seen.add(u)
        parent=a.find_parent("article") or a.parent
        p=parent.find("p") if parent else None
        result.append(dict(title=title,url=u,summary=summary(p.get_text(" ",strip=True)) if p else "",date=None,image=None))
        if len(result)>=30:break
    return result


def extract_gatesville():
    pages=[
        ("https://www.gatesvilletx.com/government/city_council/agendas_minutes.php",r"\bCC\s+(Agenda|Packet|Minutes)\s+(20\d{2})\s+(\d{1,2})\s+(\d{1,2})\b"),
        ("https://www.gatesvilletx.com/government/city_administration/city_manager/city_manager_monthly_reports.php",r"\b(?:City Manager Report|CM Report)\s+(January|February|March|April|May|June|July|August|September|October|November|December)\s+(20\d{2})\b")
    ]
    items={}
    for url,pattern in pages:
        try:
            response=fetch(url)
            soup=BeautifulSoup(response.text,"html.parser")
            for a in soup.select("a[href]"):
                href=link(a.get("href"),response.url)
                if not href or urllib.parse.urlsplit(href).hostname.removeprefix("www.")!="gatesvilletx.com":continue
                if not urllib.parse.urlsplit(href).path.lower().endswith(".pdf"):continue
                label=plain(a.get_text(" ",strip=True))
                if not re.search(pattern,label,re.I):
                    label=plain(a.parent.get_text(" ",strip=True))
                match=re.search(pattern,label,re.I)
                filename=urllib.parse.unquote(urllib.parse.urlsplit(href).path.rsplit('/',1)[-1])
                fallback=re.search(r'\bCC\s+(?:Formal\s+)?(Agenda|Packet|Minutes)\s+(20\d{2})[-_ ](\d{1,2})[-_ ](\d{1,2})',filename,re.I)
                if not match and not fallback:continue
                title=match.group(0) if match else 'CC '+ ' '.join(fallback.groups())
                items[href]=dict(title="Gatesville | "+title,url=href,summary="Official City of Gatesville document: "+title+". The document date is not necessarily its publication date.",date=None,image=None)
                if len(items)>=12:break
        except (requests.RequestException,ValueError) as exc:
            print("Gatesville source unavailable:",exc)
    return list(items.values())


def enrich(it):
    try:
        r=fetch(it["url"])
        soup=BeautifulSoup(r.text,"html.parser")
        def meta(*keys):
            for k in keys:
                tag=soup.find("meta",attrs={"property":k}) or soup.find("meta",attrs={"name":k})
                if tag and tag.get("content"):return tag["content"]
            return ""
        desc=meta("og:description","twitter:description","description")
        for node in soup(["script","style","nav","footer","header","noscript"]):node.decompose()
        article=soup.select_one("article, [itemprop=articleBody], .article-body, .post-content")
        if article:
            body=" ".join(p.get_text(" ",strip=True) for p in article.select("p"))
            if len(body)>len(desc):desc=body
        if not it["summary"] and desc and article:it["summary"]=summary(desc)
        it["image"]=None  # Image republication requires source-specific permission.
        raw=meta("article:published_time","datePublished")
        if raw and not it.get("date"):
            try:
                dt=datetime.fromisoformat(raw.replace("Z","+00:00"))
                if dt.tzinfo:it["date"]=format_datetime(dt)
            except ValueError:pass
    except (requests.RequestException,ValueError):pass
    return it

def rss(name,home,items, *, channel_description=None):
    root=ET.Element("rss",version="2.0")
    channel=ET.SubElement(root,"channel")
    for tag,val in (("title",name),("link",home),("description",channel_description or "Source-attributed updates from "+name),("language","en-us"),("lastBuildDate",format_datetime(datetime.now(timezone.utc)))):
        ET.SubElement(channel,tag).text=val
    from exclusions import excluded
    for it in items:
        if excluded(it["url"], it.get("guid")): continue
        item=ET.SubElement(channel,"item")
        description = it["summary"] or "Read the original announcement for details."
        if it.get("image_placeholder"):
            description = f"{DISCLOSURE} {description}"
        for tag,val in (("title",it["title"]),("link",it["url"]),("guid",it.get("guid",it["url"])),("description",description)):
            ET.SubElement(item,tag).text=val
        if it.get("date"):ET.SubElement(item,"pubDate").text=it["date"]
        original = it.get("official_release") or it.get("bulletin_source")
        if original and original != it["url"]:
            source = ET.SubElement(item, "{http://purl.org/dc/elements/1.1/}source")
            source.text = original
        if it.get("category"):
            ET.SubElement(item, "category").text = it["category"]
        if it.get("arrest_article") or it.get("arrest_confirmed"):
            ET.SubElement(item, "category").text = "Arrest report"
        if it.get("image"):
            media = ET.SubElement(item, "{http://search.yahoo.com/mrss/}content", url=it["image"], medium="image")
            if it.get("image_length"):
                length = str(it["image_length"])
                media.attrib.update(type="image/jpeg", fileSize=length)
                ET.SubElement(item, "enclosure", url=it["image"], type="image/jpeg", length=length)
            if it.get("image_source"):
                ET.SubElement(media, "{http://search.yahoo.com/mrss/}copyright", url=it["image_source"]).text = "Official booking photo source"
    ET.indent(root)
    return ET.tostring(root,encoding="unicode",xml_declaration=True)

def main():
    sources=json.loads((ROOT/"sources.json").read_text())
    directory=ROOT/"public"/"feeds";directory.mkdir(parents=True,exist_ok=True)
    cards=[]
    health=[]
    health_file = ROOT / "public" / "health.json"
    previous_health = json.loads(health_file.read_text(encoding="utf-8")) if health_file.exists() else []
    for src in sources:
        name,slug,url=src["name"],src["slug"],src["url"]
        target=directory/(slug+".xml");cards.append((name,slug))
        status="no_items"
        try:
            if slug=="gatesville":
                items=extract_gatesville()
            elif src.get("directory"):
                response=fetch(src["directory"])
                soup=BeautifulSoup(response.text,"html.parser")
                urls=[]
                for anchor in soup.select("a[href]"):
                    u=link(anchor.get("href"),response.url)
                    if u and urllib.parse.urlsplit(u).hostname == urllib.parse.urlsplit(response.url).hostname and re.search(r"/rss(?:feed)?\.aspx$", urllib.parse.urlsplit(u).path, re.I) and urllib.parse.urlsplit(u).query and u not in urls:
                        urls.append(u)
                items=[]
                def safe_feed(u):
                    try:return extract_feed(u)
                    except (requests.RequestException,ValueError):return []
                with ThreadPoolExecutor(max_workers=4) as pool:
                    for batch in pool.map(safe_feed,urls[:8]):items.extend(batch)
                if not items:
                    items=extract_site(url)
                items=list({it["url"]:it for it in items}.values())
                items.sort(key=lambda it: parsedate_to_datetime(it["date"]).timestamp() if it.get("date") else 0,reverse=True)
            else:
                f=discover(url)
                items=extract_feed(f) if f else extract_site(url)
            if items:
                with ThreadPoolExecutor(max_workers=4) as pool:
                    items=list(pool.map(enrich,items[:8]))
                target.write_text(rss(name,url,items),encoding="utf-8")
                status="ok"
                print("OK",name,len(items),"items")
            else:
                print("WARNING",name,"no items verified",file=sys.stderr)
                target.write_text(rss(name,url,[]),encoding="utf-8")
        except (requests.RequestException,ValueError) as err:
            status="error"
            print("ERROR",name,str(err),file=sys.stderr)
            if not target.exists():target.write_text(rss(name,url,[]),encoding="utf-8")
        from exclusions import excluded
        tree=ET.parse(target)
        channel=tree.getroot().find("channel")
        for entry in channel.findall("item"):
            if excluded(entry.findtext("link"), entry.findtext("guid")): channel.remove(entry)
        tree.write(target,encoding="utf-8",xml_declaration=True)
        entries=channel.findall("item")
        health.append(dict(name=name,slug=slug,status=status,checked=datetime.now(timezone.utc).isoformat(),count=len(entries),latest=entries[0].findtext("title") if entries else None,latest_date=entries[0].findtext("pubDate") if entries else None,summaries=sum(bool(e.findtext("description") and e.findtext("description")!="Read the original announcement for details.") for e in entries)))
    from public_safety import build_public_safety
    category_health = []
    health.append(build_public_safety(directory, rss, category_health=category_health))
    health.extend(category_health)
    from austin_arrests import build_austin_arrests
    health.append(build_austin_arrests(directory, rss))
    from county_notices import build_county_alerts
    health.append(build_county_alerts(directory, rss))
    health_file.write_text(json.dumps(record_health(health, previous_health),indent=2),encoding="utf-8")
    listing="".join('<li><a href="feeds/'+html.escape(slug)+'.xml">'+html.escape(name)+"</a></li>" for name,slug in cards)
    page='<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>FeedSovereign</title><style>body{font:18px system-ui;max-width:700px;margin:5rem auto;padding:1rem;background:#fff9f2;color:#242424}a{color:#ba500f}li{margin:1rem 0}</style><h1>🟠 FeedSovereign</h1><p>Your sources. Your feeds. Your freedom.</p><h2>RSS Feeds</h2><ul>'+listing+'</ul><p>Prototype. Original source links included. Refreshes are best-effort; some sites may not expose content. Spanish translations are not yet supported.</p></html>'
    (ROOT/"public"/"index.html").write_text((ROOT/"dashboard.html").read_text(encoding="utf-8"),encoding="utf-8")
    (ROOT/"public"/"source-health.html").write_text((ROOT/"source-health.html").read_text(encoding="utf-8"),encoding="utf-8")
    (ROOT/"public"/"reader.html").write_text((ROOT/"reader.html").read_text(encoding="utf-8"),encoding="utf-8")
    (ROOT/"public"/".nojekyll").touch()

if __name__=="__main__":main()
