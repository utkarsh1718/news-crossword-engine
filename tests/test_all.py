"""Offline tests: python -m tests.test_all"""
import json, os, random, statistics as st, stat, sys, tempfile, time
from datetime import date
from pathlib import Path
from unittest import mock
from check_puzzle import check
from crossword import grid, llm, news

POOL = ("WICKET MEDAL BUDGET MERGER ACTOR SINGER ALBUM TRAILER STRIKER KOHLI BUMRAH ARSENAL TARIFF RUPEE SENATE "
        "CHIPS OSCAR NETFLIX CONCERT DEBUT KEEPER INNINGS PENALTY INFLATION ELECTION STARTUP SEQUEL NOVEL DERBY "
        "COACH TREATY STRIKE VACCINE LAWSUIT SATELLITE CENTURY TROPHY REMAKE UNION BOYCOTT").split()

def puzzle(built):
    words = [{**{k: w[k] for k in ("id", "direction", "row", "col", "answer")}, "clue": "x", "topic": "other",
              "source": {"title": "t", "url": "http://x", "published_date": "2026-12-30"}} for w in built["words"]]
    plays = [{"persona": p, "attempts": [], "gave_up": False, "words_solved": 0}
             for p in ("sports_fan", "entertainment_fan", "current_affairs_fan")]
    return dict(puzzle_id="t", news_date="2026-12-30", grid=built["grid"], words=words, plays=plays)

def test_grid():
    quotas = [{"H": 5, "S": 1, "E": 1, "C": 1}, {"H": 4, "S": 2, "E": 1, "C": 1}, {"H": 6, "N": 2}]
    for size in (18, 24, 30):
        ok, times, cross = 0, [], []
        for s in range(60):
            rng = random.Random(s); q = quotas[s % 3]
            names = list(q); k = size // len(names)
            ws = rng.sample(POOL, size)
            c = [{"answer": w, "group": names[min(i // k, len(names) - 1)]} for i, w in enumerate(ws)]
            t = time.time(); b = grid.build(c, q, seed=s); times.append(time.time() - t)
            if b:
                errs = check(puzzle(b)); assert not errs, errs
                got = {g: sum(w["group"] == g for w in b["words"]) for g in q}; assert got == q, got
                ok += 1; cross.append(sum(len(w["answer"]) for w in b["words"]) - sum(ch != "#" for r in b["grid"] for ch in r))
        print(f"grid: {size} candidates -> {ok}/60 built, all pass the checker; avg {st.mean(times):.2f}s max {max(times):.2f}s, crossings {st.mean(cross):.1f}")

class R:
    def __init__(s, body="", code=200): s.text, s.status_code, s.ok = body, code, code < 400; s.content = body.encode()
    def json(s): return json.loads(s.text)
    def raise_for_status(s):
        if not s.ok: raise news.requests.HTTPError(str(s.status_code))

def test_news():
    para = "<p>" + "India won the match by one run after a late wicket in the final over. " * 20 + "</p>"
    calls = []
    def get(url, **k):
        calls.append((url, k.get("params")))
        if url.endswith("robots.txt"): return R("User-agent: *\nDisallow: /private/")
        if "guardianapis" in url:
            return R(json.dumps({"response": {"results": [{"webTitle": "Late night", "webUrl": "https://g/" + k["params"]["section"][:4] + k["params"]["from-date"],
                "webPublicationDate": "2026-12-28T19:00:00Z", "fields": {"bodyText": "word " * 200}}]}}))
        if "hindustantimes" in url: return R("", 403)
        if url.endswith(".rss"):
            tag = url.split("/")[-3]
            return R(f"<rss><channel>" + "".join(f"<item><title>T{i}</title><link>https://www.thehindu.com/{p}{tag}{i}.ece?utm=1</link><pubDate>Tue, 29 Dec 2026 {h}:30:00 GMT</pubDate></item>"
                     for i, (p, h) in enumerate((("a/", "10"), ("a/", "20"), ("private/", "10")))) + "</channel></rss>")
        return R(f"<html><body><article><h1>Hi</h1>{para}</article></body></html>")
    with tempfile.TemporaryDirectory() as d, mock.patch.object(news, "OUT", Path(d)), \
         mock.patch.object(news.session, "get", get), mock.patch.object(news.time, "sleep", lambda s: None):
        news.from_rss(); one = {f.stem: len(news.load(f.stem)) for f in Path(d).glob("*.json")}
        assert set(one) == {"2026-12-29", "2026-12-30"}, one         # 20:30 GMT is the next day in IST
        assert not any("/private/" in a["url"] or "?" in a["url"] for day in one for a in news.load(day))
        news.from_rss(); assert one == {f.stem: len(news.load(f.stem)) for f in Path(d).glob("*.json")}
        news.from_guardian(date(2026, 12, 29), date(2026, 12, 29), "k")
        p = calls[-1][1]; assert p["from-date"] == "2026-12-28T18:30:00Z" and p["to-date"] == "2026-12-29T18:29:59Z", p
        assert any(a["source"] == "The Guardian" for a in news.load("2026-12-29"))
        news.report()
    print("news: IST dates, merge, robots.txt, blocked feed all OK")

def test_llm():
    assert llm.parse_json('Sure!\n```json\n{"a": [1]}\n```') == {"a": [1]}
    assert llm.parse_json('Set {x}: {"a": 2} done') == {"a": 2}
    row = [{"ref": "S1", "facts": ["a"]}, {"ref": "S2", "facts": ["b"]}]
    for reply in ({"memory": row}, [{"memory": row}], row): assert llm.parse_json(json.dumps(reply), "memory")["memory"] == row
    for broken in ('{"memory": [{"ref": "S1", "facts": ["a", "b"]}, {"ref": "S2", "fac', "[]", '{"other": 1}', '["a", "b"]'):
        try: got = llm.parse_json(broken, "memory"); raise AssertionError(got)
        except llm.LLMError: pass
    with tempfile.TemporaryDirectory() as d:                # wrong shape already in the cache, then a bad reply, then a good one
        replies = ['["half"]', json.dumps([{"memory": row}])]
        with mock.patch.object(llm, "CACHE", Path(d)), mock.patch.object(llm, "CALLS", Path(d) / "log"), \
             mock.patch.dict(llm.BACKENDS, {"gemini": (lambda p, m: replies.pop(0), "NOPE", "x")}):
            import hashlib
            h = hashlib.sha256(json.dumps(["gemini", "x", 0, "q"]).encode()).hexdigest()[:24]
            (Path(d) / f"{h}.json").write_text('["bad"]')
            assert llm.ask("q", "gemini", "read")["memory"] == row and not replies
            assert llm.ask("q", "gemini", "read")["memory"] == row
    with tempfile.TemporaryDirectory() as d:
        b = Path(d) / "bin"; b.mkdir()
        fake = {"claude": "import sys,os,json;p=sys.stdin.read();print(json.dumps({'result':json.dumps({'len':len(p),'key':'ANTHROPIC_API_KEY' in os.environ,'tools':sys.argv[sys.argv.index('--tools')+1],'files':os.listdir('.')})}))",
                "codex": "import sys,json;p=sys.stdin.read();open(sys.argv[sys.argv.index('--output-last-message')+1],'w').write(json.dumps({'hi':'\u20b9' in p}))"}
        for n, src in fake.items():
            f = b / n; f.write_text(f"#!{sys.executable}\n{src}\n", encoding="utf-8"); f.chmod(f.stat().st_mode | stat.S_IEXEC)
        env = {"PATH": f"{b}{os.pathsep}{os.environ['PATH']}", "ANTHROPIC_API_KEY": "paid"}
        with mock.patch.dict(os.environ, env), mock.patch.object(llm, "CACHE", Path(d) / "c"), mock.patch.object(llm, "CALLS", Path(d) / "l"):
            r = llm.ask("₹" * 60000, "claude"); assert r == {"len": 60000, "key": False, "tools": "", "files": []}, r
            assert llm.ask("₹ test", "codex") == {"hi": True}
            seq = [R("busy", 429), R(json.dumps({"candidates": [{"content": {"parts": [{"text": '{"ok":1}'}]}}]}))]; n = []
            with mock.patch.dict(os.environ, {"GEMINI_API_KEY": "k"}), mock.patch.object(llm.time, "sleep", lambda s: None), \
                 mock.patch.object(llm.requests, "post", lambda *a, **k: (n.append(1), seq.pop(0))[1]):
                assert llm.ask("q", "gemini") == {"ok": 1}; assert llm.ask("q", "gemini") == {"ok": 1}; assert len(n) == 2
    print("llm: JSON parsing, no paid keys, no tools, retry, cache all OK")

if __name__ == "__main__":
    test_grid(); test_news(); test_llm()
