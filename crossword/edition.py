"""The day's 'newspaper': a fixed set of articles that both agents work from.

It is chosen by code before the creator starts, so the player's reading never
hints at which stories were used."""
import hashlib, json, re
from datetime import datetime
from . import news

TOPICS = news.TOPICS
PER_TOPIC, WORDS = 14, 450
SKIP = re.compile(r"\b(crossword|quiz|podcast|horoscope|cartoon|wordle|sudoku|brief letters|letters?:|\| ?letters|as it happened|"
                  r"live updates?|in pictures|newsletter)\b|[-–—|] ?live\b", re.I)


def tokens(text):
    return re.findall(r"[A-Z]+", text.upper())


def load(day):
    """Fixed the first time it is used, so later news collection cannot change a finished day."""
    f = news.OUT.parent / "editions" / f"{day}.json"
    if f.exists(): return json.loads(f.read_text(encoding="utf-8"))
    if day >= today(): raise SystemExit(f"{day} is not over yet. Collect its news and run it tomorrow.")
    out = _choose(day)
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    return out


def today():
    return datetime.now(news.IST).date().isoformat()


def _choose(day):
    rows = [a for a in news.load(day) if not SKIP.search(a["title"])]
    out = []
    for t in TOPICS:
        by_source = {}
        for a in sorted((a for a in rows if a["topic"] == t), key=lambda a: hashlib.md5(a["url"].encode()).hexdigest()):
            by_source.setdefault(a["source"], []).append(a)
        picked, titles = [], set()
        while by_source and len(picked) < PER_TOPIC:       # round-robin over newspapers
            for s in sorted(by_source):
                a = by_source[s].pop(0)
                if not by_source[s]: del by_source[s]
                if a["title"].lower() not in titles and len(picked) < PER_TOPIC:
                    titles.add(a["title"].lower())
                    picked.append({**a, "text": " ".join(a["text"].split()[:WORDS])})
        out += [{**a, "ref": f"{t[0].upper()}{i + 1}"} for i, a in enumerate(picked)]
    if len(out) < 15: raise SystemExit(f"Not enough news for {day}: {len(out)} articles. Run the collector first.")
    return out
