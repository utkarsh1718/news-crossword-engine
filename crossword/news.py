"""Collect one day's news and save it to data/news/YYYY-MM-DD.json.

  python -m crossword.news                      # RSS: whatever the feeds hold now
  python -m crossword.news 2026-12-26 2026-12-30  # also Guardian for this date range

Re-running is safe: articles are merged by URL. Dates are the publication date in IST.
"""
import json, os, sys, time
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit
from urllib.robotparser import RobotFileParser
from zoneinfo import ZoneInfo

import feedparser, requests, trafilatura
from dotenv import load_dotenv

IST = ZoneInfo("Asia/Kolkata")
OUT = Path("data/news")
UA = "crossword-assignment/0.1 (student project; low volume)"
TOPICS = ("sports", "entertainment", "current_affairs")
MIN_WORDS = 120          # shorter pages are usually photo captions or paywall stubs
MAX_PER_FEED = 25

HINDU = "https://www.thehindu.com/{}/feeder/default.rss"
HT = "https://www.hindustantimes.com/feeds/rss/{}/rssfeed.xml"
FEEDS = [
    ("The Hindu", "sports", HINDU.format("sport/cricket")),
    ("The Hindu", "sports", HINDU.format("sport/football")),
    ("The Hindu", "sports", HINDU.format("sport")),
    ("The Hindu", "entertainment", HINDU.format("entertainment/movies")),
    ("The Hindu", "entertainment", HINDU.format("entertainment")),
    ("The Hindu", "current_affairs", HINDU.format("news/national")),
    ("The Hindu", "current_affairs", HINDU.format("business")),
    ("The Hindu", "current_affairs", HINDU.format("sci-tech/technology")),
    ("Hindustan Times", "sports", HT.format("cricket")),
    ("Hindustan Times", "entertainment", HT.format("entertainment")),
    ("Hindustan Times", "current_affairs", HT.format("india-news")),
]
# Guardian section -> our topic
GUARDIAN = {"sport": "sports", "football": "sports", "film": "entertainment",
            "music": "entertainment", "tv-and-radio": "entertainment",
            "world": "current_affairs", "business": "current_affairs",
            "technology": "current_affairs", "politics": "current_affairs"}

session = requests.Session()
session.headers["User-Agent"] = UA
_robots = {}


def allowed(url):
    """Respect robots.txt. A site that refuses robots.txt itself is skipped."""
    p = urlsplit(url)
    base = f"{p.scheme}://{p.netloc}"
    if base not in _robots:
        rp = RobotFileParser()
        try:
            r = session.get(base + "/robots.txt", timeout=20)
            if r.status_code == 200: rp.parse(r.text.splitlines())
            elif r.status_code in (401, 403): rp.disallow_all = True
            else: rp.allow_all = True
        except requests.RequestException:
            rp.disallow_all = True
        _robots[base] = rp
    return _robots[base].can_fetch(UA, url)


def load(day):
    f = OUT / f"{day}.json"
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else []


def save(articles):
    """Merge articles into their day files. Returns how many were new."""
    OUT.mkdir(parents=True, exist_ok=True)
    new, by_day = 0, {}
    for a in articles: by_day.setdefault(a["published_date"], []).append(a)
    for day, items in by_day.items():
        have = {a["url"]: a for a in load(day)}
        for a in items:
            new += a["url"] not in have
            have.setdefault(a["url"], a)
        rows = sorted(have.values(), key=lambda a: (a["topic"], a["url"]))
        (OUT / f"{day}.json").write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    return new


def clean_url(u):
    return urlsplit(u)._replace(query="", fragment="").geturl()


def from_rss():
    known = {a["url"] for f in OUT.glob("*.json") for a in json.loads(f.read_text(encoding="utf-8"))}
    for source, topic, feed in FEEDS:
        got, skipped = [], Counter()
        try:
            r = session.get(feed, timeout=20); r.raise_for_status()
            entries = feedparser.parse(r.content).entries[:MAX_PER_FEED]
        except requests.RequestException as x:
            print(f"  FAILED {source:16} {topic:16} {type(x).__name__}: {x}"); continue
        for e in entries:
            url, stamp = clean_url(e.get("link", "")), e.get("published_parsed")
            if not url or not stamp: skipped["no date"] += 1; continue
            if url in known: skipped["already saved"] += 1; continue
            known.add(url)
            if not allowed(url): skipped["robots.txt"] += 1; continue
            try: page = session.get(url, timeout=20)
            except requests.RequestException: skipped["fetch error"] += 1; continue
            time.sleep(1)  # be polite
            text = (trafilatura.extract(page.text, include_comments=False) or "") if page.ok else ""
            if len(text.split()) < MIN_WORDS: skipped["too short/blocked"] += 1; continue
            day = datetime(*stamp[:6], tzinfo=timezone.utc).astimezone(IST).date().isoformat()
            got.append(dict(title=e.title.strip(), url=url, source=source, topic=topic,
                            published_date=day, text=text))
        save(got)
        print(f"  {source:16} {topic:16} +{len(got):<3} skipped {dict(skipped)}")


def from_guardian(start, end, key):
    """Dated archive, so it also works for past days."""
    day = start
    while day <= end:
        # the IST day runs from 18:30 UTC the day before
        lo = datetime(day.year, day.month, day.day, tzinfo=IST).astimezone(timezone.utc)
        hi = lo + timedelta(days=1, seconds=-1)
        for topic in TOPICS:
            sections = "|".join(s for s, t in GUARDIAN.items() if t == topic)
            try:
                r = session.get("https://content.guardianapis.com/search", timeout=30, params={
                    "api-key": key, "section": sections, "type": "article",
                    "from-date": lo.isoformat().replace("+00:00", "Z"),
                    "to-date": hi.isoformat().replace("+00:00", "Z"),
                    "show-fields": "bodyText,headline", "page-size": 30, "order-by": "relevance"})
            except requests.RequestException as x:  # its message holds the key: show only the type
                print(f"  FAILED Guardian {day} {topic}: {type(x).__name__}"); continue
            if not r.ok:  # never print r.url: it holds the key
                print(f"  FAILED Guardian {day} {topic}: HTTP {r.status_code}"); continue
            rows = []
            for a in r.json()["response"]["results"]:
                text = a.get("fields", {}).get("bodyText", "")
                if len(text.split()) < MIN_WORDS: continue
                when = datetime.fromisoformat(a["webPublicationDate"].replace("Z", "+00:00"))
                rows.append(dict(title=a["webTitle"].strip(), url=a["webUrl"], source="The Guardian",
                                 topic=topic, published_date=when.astimezone(IST).date().isoformat(), text=text))
            print(f"  Guardian {day} {topic:16} +{save(rows)}")
            time.sleep(1.1)  # free key: 1 call per second
        day += timedelta(days=1)


def report():
    print(f"\n{'day':12}" + "".join(f"{t:>17}" for t in TOPICS) + "   sources")
    for f in sorted(OUT.glob("*.json")):
        rows = json.loads(f.read_text(encoding="utf-8"))
        n = Counter(a["topic"] for a in rows)
        flag = "" if all(n[t] >= 8 for t in TOPICS) else "   <- thin"
        print(f"{f.stem:12}" + "".join(f"{n[t]:>17}" for t in TOPICS) + f"   {dict(Counter(a['source'] for a in rows))}{flag}")


def main(argv):
    load_dotenv()
    print("RSS feeds"); from_rss()
    if argv:
        key = os.getenv("GUARDIAN_API_KEY")
        if not key: print("\nGUARDIAN_API_KEY is empty, so past dates were not collected")
        else:
            print("\nGuardian archive")
            from_guardian(date.fromisoformat(argv[0]), date.fromisoformat(argv[-1]), key)
    report()


if __name__ == "__main__":
    main(sys.argv[1:])
