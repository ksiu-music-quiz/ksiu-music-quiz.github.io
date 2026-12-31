#!/usr/bin/env python3
"""Helper for the music quiz. Needs only Python 3.8+. Run from the repo folder. See AGENTS.md.

  python3 tools/quiz.py pull                  download the newest cards.json (keeps your unpublished changes)
  python3 tools/quiz.py todo                  new songs without a question + cards with a note
  python3 tools/quiz.py add LINK [LINK...]    add songs: YouTube / YouTube Music video or playlist links
  python3 tools/quiz.py add LINK --block NAME the same, and put all these songs (also those already in the game) into an own block
  python3 tools/quiz.py info ID [ID...]       timed lyrics, year candidates, earlier questions
  python3 tools/quiz.py set FILE.json         write questions: [{"id","q","a","line","start","end","artist","title","year","ua"}]
  python3 tools/quiz.py check                 check every card that is not approved yet
  python3 tools/quiz.py times                 set the clip times of questions that have none (GitHub runs this after every save)
  python3 tools/quiz.py publish               check, then send the changes to GitHub (needs key.txt)
"""
import base64, collections, difflib, itertools, json, os, re, sys, time, urllib.error, urllib.parse, urllib.request
from concurrent.futures import ThreadPoolExecutor

REPO = "ksiu-music-quiz/ksiu-music-quiz.github.io"
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CARDS, CACHE = os.path.join(ROOT, "cards.json"), os.path.join(ROOT, ".cache")
BASE = os.path.join(CACHE, "base.json")
AUTHOR = {"name": "Ksiu Music Quiz", "email": "quiz@ksiu-music-quiz.invalid"}  # keeps personal accounts out of the history
for s in (sys.stdout, sys.stderr):
    if hasattr(s, "reconfigure"): s.reconfigure(encoding="utf-8")

# ---------- files ----------
def load(p):
    with open(p, encoding="utf-8") as f: return json.load(f)
def dump(cards): return "[\n" + ",\n".join(json.dumps(c, ensure_ascii=False, separators=(",", ":")) for c in cards) + "\n]\n"
def write(p, text):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p + ".tmp", "w", encoding="utf-8", newline="\n") as f: f.write(text)
    os.replace(p + ".tmp", p)
def merge(base, ours, theirs):
    """theirs + every field we changed since base; nothing the other side did is lost"""
    b, out = {c["id"]: c for c in base}, {c["id"]: dict(c) for c in theirs}
    for c in ours:
        old = b.get(c["id"], {})
        ch = {k: c.get(k) for k in set(c) | set(old) if c.get(k) != old.get(k)}
        if not ch: continue
        t = out.setdefault(c["id"], {})
        if t.get("ok") and not old.get("ok"): continue  # approved in the admin page meanwhile: keep that version
        if "note" in ch and t.get("note") != old.get("note"): del ch["note"]  # a new note was written meanwhile: keep it
        t.update(ch)
        for k in [k for k, v in t.items() if v is None]: del t[k]
    return list(out.values())

# ---------- GitHub ----------
def key(need=False):
    p = os.path.join(ROOT, "key.txt")
    k = os.environ.get("QUIZ_KEY") or (open(p, encoding="utf-8-sig").read().strip() if os.path.exists(p) else "")
    if need and not k: sys.exit("No key: put the GitHub key into key.txt in the repo folder (the file is git-ignored).")
    return k
def github(method="GET", body=None):
    h = {"User-Agent": "music-quiz", "Accept": "application/vnd.github+json"}
    if key(): h["Authorization"] = "Bearer " + key()
    r = urllib.request.Request(f"https://api.github.com/repos/{REPO}/contents/cards.json", json.dumps(body).encode() if body else None, h, method=method)
    return json.load(urllib.request.urlopen(r, timeout=30))
def remote():
    r = github(); return json.loads(base64.b64decode(r["content"]).decode("utf-8")), r["sha"]
def pull():
    theirs, sha = remote()
    ours = load(CARDS) if os.path.exists(CARDS) else theirs
    base = load(BASE) if os.path.exists(BASE) else ours
    new = merge(base, ours, theirs)
    write(CARDS, dump(new)); write(BASE, dump(theirs))
    return theirs, new, sha
def publish():
    key(True)
    for attempt in range(4):
        theirs, new, sha = pull()
        if new == theirs: return print("Nothing to publish: GitHub already has everything.")
        if check(new): sys.exit("Not published: fix the errors above first.")
        n = sum(1 for c in new if c not in theirs)
        try:
            github("PUT", {"message": f"Update {n} cards", "content": base64.b64encode(dump(new).encode()).decode(), "sha": sha, "author": AUTHOR, "committer": AUTHOR})
            write(BASE, dump(new)); return print(f"Published {n} changed cards. They appear in the admin page now, on the site in 1-2 minutes.")
        except urllib.error.HTTPError as e:
            if e.code == 409 and attempt < 3: time.sleep(1); continue
            if e.code in (401, 403, 404): sys.exit("GitHub refused the key: it is wrong, expired, or has no write access to this repo.")
            raise

# ---------- YouTube, lyrics, years ----------
UA = {"User-Agent": "Mozilla/5.0", "Accept-Language": "en-US,en;q=0.9"}
def get(url, body=None, h=None):
    for a in range(3):
        try: return urllib.request.urlopen(urllib.request.Request(url, json.dumps(body).encode() if body else None, {**UA, **({"Content-Type": "application/json"} if body else {}), **(h or {})}), timeout=25).read().decode()
        except urllib.error.HTTPError as e:
            if e.code in (400, 401, 403, 404): return ""
            time.sleep(4 if e.code == 429 else 1)
        except Exception: time.sleep(1)
    return ""
def jget(*a, **k):
    try: return json.loads(get(*a, **k) or "{}")
    except ValueError: return {}
def find(o, k):
    if isinstance(o, dict):
        for a, b in o.items():
            if a == k: yield b
            yield from find(b, k)
    elif isinstance(o, list):
        for b in o: yield from find(b, k)
def client(name, ver): return {"context": {"client": {"clientName": name, "clientVersion": ver, "hl": "en"}}}
def timed_ytm(v):
    n = jget("https://music.youtube.com/youtubei/v1/next?prettyPrint=false", {**client("WEB_REMIX", "1.20241111.01.00"), "videoId": v})
    ids = [b["browseId"] for b in find(n, "browseEndpoint") if str(b.get("browseId", "")).startswith("MPLYt")]
    if not ids: return []
    r = jget("https://music.youtube.com/youtubei/v1/browse?prettyPrint=false", {**client("ANDROID_MUSIC", "7.21.50"), "browseId": ids[0]})
    for t in find(r, "timedLyricsData"):
        L = [[int(x["cueRange"]["startTimeMilliseconds"]) / 1000, x["lyricLine"].replace("♪", "").strip()] for x in t if "cueRange" in x]
        if L: return L
    return []
def length(v):
    r = jget("https://www.youtube.com/youtubei/v1/player?prettyPrint=false", {**client("ANDROID", "20.10.38"), "videoId": v})
    n = int(r.get("videoDetails", {}).get("lengthSeconds", 0) or 0)
    if n: return n
    # the player refuses servers; YouTube Music still tells the length
    r = jget("https://music.youtube.com/youtubei/v1/next?prettyPrint=false", {**client("WEB_REMIX", "1.20241111.01.00"), "videoId": v})
    for x in find(r, "playlistPanelVideoRenderer"):
        if x.get("videoId") == v:
            t = "".join(y.get("text", "") for y in x.get("lengthText", {}).get("runs", []))
            if re.fullmatch(r"[\d:]+", t): return sum(int(y) * 60 ** i for i, y in enumerate(reversed(t.split(":"))))
    return 0
def lrc(s): return [[int(m[1]) * 60 + float(m[2]), m[3].strip()] for m in re.finditer(r"\[(\d+):([\d.]+)\](.*)", s or "")]
def same_text(a, b):
    A, B = set(" ".join(x for _, x in a).lower().split()), set(" ".join(x for _, x in b).lower().split())
    return len(A & B) / max(1, min(len(A), len(B)))
def lrclib(c, L=None):
    """LRCLIB entry of this very recording; the admin page shows the lyrics by its number"""
    dur, out = length(c["v"]), []; title = re.sub(r"\(.*?\)|\[.*?\]", "", c.get("title", "")).strip()
    for q in (f'{c.get("artist","")} {title}', title):
        hits = jget("https://lrclib.net/api/search?" + urllib.parse.urlencode({"q": q}))
        out += [h for h in hits if isinstance(h, dict)] if isinstance(hits, list) else []
        good = [h for h in out if h.get("syncedLyrics") and (not dur or abs(h["duration"] - dur) <= 3) and (dur if L is None else same_text(lrc(h["syncedLyrics"]), L) > .6)]
        if good: return min(good, key=lambda h: abs(h["duration"] - dur)), out
        if L is None: break  # a title alone may be another song
    return None, out
def lyrics(c, fresh=False):
    p = os.path.join(CACHE, "lyrics", c["id"] + ".json")
    if os.path.exists(p) and not fresh: return load(p)
    L, src, plain = timed_ytm(c["v"]), "YouTube Music (exact for this video)", ""
    hit, hits = lrclib(c, L or None)
    if not L:
        if hit: L, src = lrc(hit["syncedLyrics"]), "LRCLIB, same length as the video"
        else: plain, src = next((h["plainLyrics"] for h in hits if h.get("plainLyrics")), ""), "NO TIMING: find another video of the song or set start/end by hand and say so"
    d = {"src": src, "lines": L, "plain": plain, "l": hit["id"] if hit else None}; write(p, json.dumps(d, ensure_ascii=False)); return d
def years(c):
    q = urllib.parse.quote(f'{c.get("artist","")} {c.get("title","")}'); out = []
    for x in jget(f"https://itunes.apple.com/search?entity=song&limit=15&term={q}").get("results", []):
        out.append((x.get("releaseDate", "")[:4], x["artistName"], x["trackName"], x.get("collectionName", "")))
    return sorted(set(out))[:8]
def video_id(u):
    m = re.search(r"(?:v=|youtu\.be/|/shorts/|/embed/)([\w-]{11})", u); return m[1] if m else None
def playlist(pid):
    html = get(f"https://www.youtube.com/playlist?list={pid}"); m = re.search(r"var ytInitialData = (\{.*?\});</script>", html)
    if not m: return []
    data, key_, ver = json.loads(m[1]), re.search(r'"INNERTUBE_API_KEY":"([^"]+)"', html), re.search(r'"INNERTUBE_CLIENT_VERSION":"([^"]+)"', html)
    ids, seen = [], set()
    def walk(o, toks):
        if isinstance(o, dict):
            if "lockupViewModel" in o: ids.append(o["lockupViewModel"].get("contentId")); return
            if "playlistVideoRenderer" in o: ids.append(o["playlistVideoRenderer"].get("videoId")); return
            if isinstance(o.get("continuationCommand"), dict) and o["continuationCommand"].get("token"): toks.append(o["continuationCommand"]["token"])
            for x in o.values(): walk(x, toks)
        elif isinstance(o, list):
            for x in o: walk(x, toks)
    toks = []; walk(data, toks)
    while toks and key_ and ver:
        t = toks.pop()
        if t in seen: continue
        seen.add(t); walk(jget(f"https://www.youtube.com/youtubei/v1/browse?key={key_[1]}", {**client("WEB", ver[1]), "continuation": t}), toks)
    return [i for i in dict.fromkeys(ids) if i and len(i) == 11]
def oembed(v):
    r = jget("https://www.youtube.com/oembed?format=json&url=https://www.youtube.com/watch?v=" + v)
    return r.get("title", ""), re.sub(r"\s*- Topic$", "", r.get("author_name", ""))

# ---------- checks ----------
W = lambda s: re.findall(r"[\w'’]+", str(s or "").lower().replace("’", "'"))
def norm(s): return "".join(W(re.sub(r"\(.*?\)|\[.*?\]", "", str(s or ""))))
def bare(s):
    """a text that is one whole quote loses its outer quotation marks; quotes inside a phrase stay"""
    m = re.fullmatch(r'[«“„"]([^«»“”„"]*)[»”"]([?.!…]*)', s.strip()); return m[1] + m[2] if m else s.strip()
STOP = set("the a an of to in on at his her my your i you he she it and that this is was be with for from by as so because they we me на в у з із та і й що як він вона я ти мене тебе його її не бо до від за по це мій твій".split())
def problems(c, cards):
    """(errors, warnings) of one unapproved card"""
    e, w = [], []
    for f in ("artist", "title", "year", "v", "q", "a"):
        if not c.get(f): e.append("no " + f)
    if c.get("start") is None or c.get("end") is None: return e + ["no clip"], w
    n = c["end"] - c["start"]
    if n <= 0 or n > 40: e.append(f"clip is {n} s")
    elif not 10 <= n <= 30: w.append(f"clip is {n} s, 15-28 is best")
    if re.search("[ыэъё]", f'{c.get("title")} {c.get("q")} {c.get("a")}', re.I): e.append("Russian letters: Russian-language songs are not allowed")
    if norm(c.get("a")) and norm(c.get("a")) in (norm(c.get("title")), norm(c.get("artist"))): e.append("the answer is the song title or the artist")
    twin = [x for x in cards if x["id"] != c["id"] and not x.get("off") and norm(x.get("title")) == norm(c.get("title")) and norm(x.get("artist")) == norm(c.get("artist"))]
    if twin: e.append("the song is already in the game: " + twin[0]["id"])
    if any(norm(t.split("→")[0]) == norm(c.get("q")) for t in c.get("tried", [])): e.append("this question was already rejected")
    p = os.path.join(CACHE, "lyrics", c["id"] + ".json"); L = load(p)["lines"] if os.path.exists(p) else []
    if L:
        inside = [s for t, s in L if c["start"] - .5 <= t < c["end"] and s]
        key_ = [x for x in W(re.sub(r"\(.*?\)", "", str(c.get("a")))) if x not in STOP]
        leak = [s for s in inside[:-1] if key_ and all(x in W(s) for x in key_)]
        if leak: w.append("the answer may be heard in the clip: " + leak[0])
        if len(inside) < 2: w.append(f"only {len(inside)} sung line(s) in the clip")
    return e, w
def check(cards):
    bad = 0
    for c in cards:
        if c.get("ok") or c.get("off") or not c.get("q"): continue
        e, w = problems(c, cards); bad += len(e)
        for x in e: print(f'ERROR   {c["id"]} {c.get("title")}: {x}')
        for x in w: print(f'warning {c["id"]} {c.get("title")}: {x}')
    print(f"Checked. Errors: {bad}"); return bad
def predict(L, line, answer):
    """the second right before the answer word is sung"""
    n = min(range(len(L)), key=lambda i: abs(L[i][0] - line)); t, s = L[n]
    if abs(t - line) > 2: return None
    st = lambda x: x[:5] if len(x) > 5 else x[:4]; w, ans = W(s), {st(x) for x in W(re.sub(r"\(.*?\)", "", answer)) if x not in STOP}
    p = next((i for i, x in enumerate(w) if st(x) in ans), None)
    if p is None: return None
    while p and w[p - 1] in {"the", "a", "an", "my", "your", "his", "her"}: p -= 1
    if p == 0: return int(t)
    syl = lambda q: sum(max(1, len(re.findall(r"[aeiouyаеиіоуяюєї]+", x))) for x in q)
    nxt = next((x for x, _ in L[n + 1:] if x > t + .5), t + 4)
    return max(round(t), round(t + min(nxt - t, syl(w) * .42 + .6) * syl(w[:p]) / syl(w) - .6))

# ---------- clip times for questions made in a plain chat ----------
def has(words, text):
    t = set(W(text)); return sum(1 for x in words if x in t) / max(1, len(words))
def clip(L, c):
    """(start, end) of the best place where the question's line is sung, or None"""
    L = [[t, s] for t, s in L if s]; want = set(W(c.get("line") or c["q"])); ans = [x for x in W(re.sub(r"\(.*?\)", "", c["a"])) if x not in STOP] or W(c["a"])
    if not want or not ans: return None
    best = []
    for n, (t, s) in enumerate(L):
        two = s + " " + (L[n + 1][1] if n + 1 < len(L) and L[n + 1][0] - t < 12 else "")
        if has(ans, two) < .6: continue
        fit = max(difflib.SequenceMatcher(None, W(c.get("line") or c["q"]), W(x)).ratio() for x in (s, two))
        if has(ans, s) >= .6: at = n
        elif has(ans, L[n + 1][1]) >= .6: at = n + 1
        else: at = n   # the answer runs over the line break
        end = predict(L, L[at][0], c["a"]) or int(L[at][0])
        if end < 5: continue
        starts = [int(x) for x, _ in L if 15 <= end - x <= 28]
        start = min(starts, key=lambda x: abs(end - x - 22)) if starts else max(0, end - 22)
        inside = [x for u, x in L if start - .5 <= u < L[at][0]]
        best.append((fit >= .5, not any(has(ans, x) == 1 for x in inside), end - start >= 12, len(inside) >= 1, round(fit, 1), -end, start, end))
    best = max(best, default=None)
    return (best[6], best[7]) if best and (best[0] or not c.get("line")) else None
def people(c):
    return [x.strip() for x in re.split(r"\s*(?:,|&| x | feat\.? | ft\.? | та | і )\s*", c["artist"], flags=re.I) if len(norm(x)) > 1] or [c["artist"]]
def timed_texts(c):
    """every timed text of this song in LRCLIB: [(length, number, lines)]"""
    title, out = re.sub(r"\(.*?\)|\[.*?\]", "", c["title"]).strip(), {}
    for who in dict.fromkeys([c["artist"], *people(c)][:4]):
        hits = jget("https://lrclib.net/api/search?" + urllib.parse.urlencode({"q": f"{who} {title}"}))
        for h in hits if isinstance(hits, list) else []:
            if h.get("syncedLyrics") and norm(title) in norm(h["trackName"]) and any(norm(x) in norm(h["artistName"]) for x in people(c)): out[h["id"]] = (h["duration"], h["id"], lrc(h["syncedLyrics"]))
    return list(out.values())
def other_versions(c):
    """official uploads of the same song: a music video often has no timed lyrics while the audio track has"""
    title, names = norm(c["title"]), [norm(x) for x in people(c)]
    n = jget("https://music.youtube.com/youtubei/v1/search?prettyPrint=false", {**client("WEB_REMIX", "1.20241111.01.00"), "query": f'{c["artist"]} {c["title"]}'})
    for v in [x for x in dict.fromkeys(e.get("videoId") for e in find(n, "watchEndpoint")) if x and x != c["v"]][:8]:
        t, a = oembed(v)
        if re.search(r"live|remix|cover|karaoke|sped|slowed|instrumental|acoustic|концерт|ремікс|кавер|наживо|мінус", t, re.I) and not re.search(r"live|remix|acoustic|ремікс", c["title"], re.I): continue
        if title and title in norm(t) and any(x in norm(a + " " + t) for x in names): yield v
def time_one(c):
    """fields to write: times (and another video if only that one has timed lyrics), or notime when nothing was found"""
    try:
        texts = None
        for v in itertools.chain([c["v"]], other_versions(c)):
            other = {} if v == c["v"] else {"v": v, "l": None}
            L = timed_ytm(v); got = clip(L, c) if L else None
            if got: return {"start": got[0], "end": got[1], **other}
            if texts is None: texts = timed_texts(c)
            dur = length(v) if texts else 0   # a text fits only a recording of the same length
            for d, n, L in sorted(texts, key=lambda x: abs(x[0] - dur)):
                if not dur or abs(d - dur) > 2: break
                got = clip(L, c)
                if got: return {"start": got[0], "end": got[1], **other, "l": n}
    except Exception as e: print("  failed:", c["id"], type(e).__name__, e)
    return {"notime": True}
def times():
    key(True); seen = set()
    # what the GitHub robot could not find is tried again on a home computer: more songs are available there
    wait = lambda c: c.get("q") and c.get("a") and c.get("end") is None and not c.get("off") and not (c.get("notime") and os.environ.get("GITHUB_ACTIONS"))
    for _ in range(4):
        cards, sha = remote(); todo_ = [c for c in cards if wait(c) and (c["id"], c["q"]) not in seen]; seen |= {(c["id"], c["q"]) for c in todo_}
        if not todo_: return print("Every question has its clip.")
        with ThreadPoolExecutor(4) as p: done = {c["id"]: (c["q"], c["a"], f) for c, f in zip(todo_, p.map(time_one, todo_))}
        for i, x in done.items(): print(i, x[2])
        for a in range(4):
            if a: cards, sha = remote()
            for c in cards:   # only cards whose question is still the one that was timed
                q, a_, f = done.get(c["id"], (None, None, None))
                if f and wait(c) and (c["q"], c["a"]) == (q, a_):
                    c.pop("notime", None); c.update(f)
                    if "end" in f: c.pop("line", None)
                    for k in [k for k, v in c.items() if v is None]: del c[k]
            try: github("PUT", {"message": f"Clip times: {len(done)} cards", "content": base64.b64encode(dump(cards).encode()).decode(), "sha": sha, "author": AUTHOR, "committer": AUTHOR}); break
            except urllib.error.HTTPError as e:
                if e.code != 409 or a == 3: raise
                time.sleep(1)

# ---------- commands ----------
def is_new(c): return not c.get("q") and not c.get("off")
JUNK = re.compile(r"[(\[][^)\]]*(official|video|audio|lyric|visuali|remaster|кліп|відео|аудіо|прем.?єра|текст|live|hd|4k)[^)\]]*[)\]]", re.I)
def split_title(title, author):
    t = JUNK.sub("", title).strip(); m = re.match(r"(.+?)\s+[-–—]\s+(.+)$", t)
    return (m[1].strip(), m[2].strip()) if m else (re.sub(r"\s*- Topic$", "", author), t or title)
def twin(cards, artist, title):
    """the same song that is already here under another video"""
    me = [norm(x) for x in people({"artist": artist})]
    return next((c for c in cards if norm(c.get("title")) == norm(title) and any(x and y and (x in y or y in x) for x in me for y in map(norm, people({"artist": c.get("artist") or ""})))), None)
def add(links):
    block = None
    if "--block" in links: i = links.index("--block"); block = " ".join(links[i + 1:i + 2]).strip()[:20]; links = links[:i] + links[i + 2:]
    cards = load(CARDS); have = {c["v"] for c in cards}; ids = []
    for u in links:
        m = re.search(r"[?&]list=([\w-]+)", u); v = video_id(u)
        if m and not (v and m[1].startswith("RD")):
            got = playlist(m[1]); print(f"playlist: {len(got)} songs"); ids += got
            if not got: print("The playlist is empty or private: it must be public or unlisted (\"доступ за посиланням\").")
        elif v: ids.append(v)
        else: print("not a YouTube link:", u)
    ids = [i for i in dict.fromkeys(ids)]; new = [i for i in ids if i not in have]
    with ThreadPoolExecutor(6) as p: meta = list(p.map(oembed, new))
    here = [c["id"] for c in cards if c["v"] in ids]
    for v, (t, a) in zip(new, meta):
        if not t: print("video is not available:", v); continue
        a, t = split_title(t, a); old = twin(cards, a, t)
        if old: here.append(old["id"]); print("already here under another video:", old["id"], old["artist"], "—", old["title"]); continue
        cards.append({"id": "y" + v, "ua": bool(re.search("[іїєґ]", (t + a).lower())), "artist": a, "title": t, "v": v}); print("added", "y" + v, a, "—", t)
    print(f"{len(here)} were already in the game")
    if block:
        mine = [c for c in cards if (c["v"] in ids or c["id"] in here) and block not in c.get("b", [])]
        for c in mine: c["b"] = c.get("b", []) + [block]
        print(f"{len(mine)} songs put into the block {block}")
    write(CARDS, dump(cards))
def todo():
    cards = load(CARDS); new = [c for c in cards if is_new(c)]; notes = [c for c in cards if c.get("note") and not c.get("off") and not is_new(c)]
    print(f"NEW SONGS WITHOUT A QUESTION: {len(new)}")
    for c in new: print(f'  {c["id"]}  {c.get("artist")} — {c.get("title")}' + (f'  | note: {c["note"]}' if c.get("note") else ""))
    print(f"CARDS WITH A NOTE: {len(notes)}")
    for c in notes: print(f'  {c["id"]}  {c["artist"]} — {c["title"]}  | {c["q"]} → {c["a"]} | clip {c.get("start")}-{c.get("end")} | NOTE: {c["note"]}')
def info(ids):
    by = {c["id"]: c for c in load(CARDS)}; cs = [by[i] for i in ids if i in by]
    with ThreadPoolExecutor(4) as p: got = list(p.map(lambda c: (lyrics(c), years(c)), cs))
    for c, (l, y) in zip(cs, got):
        print(f'\n## {c["id"]} {c.get("artist")} — {c.get("title")} | year now: {c.get("year")} | note: {c.get("note")} | question now: {c.get("q")} → {c.get("a")}')
        for t in c.get("tried", []): print("   already rejected:", t)
        print("   year candidates (iTunes; albums and re-releases can be later than the song):", "; ".join(" ".join(x) for x in y) or "none, look it up")
        print("   timing:", l["src"])
        n = collections.Counter(norm(s) for _, s in l["lines"]); more = lambda s: f"  ×{n[norm(s)]}" if n[norm(s)] > 1 else ""   # sung more than once = the chorus
        print("\n".join(f"   {t:.1f}  {s}{more(s)}" for t, s in l["lines"] if s) or l["plain"] or "   no lyrics found")
def set_(path):
    cards = load(CARDS); by = {c["id"]: c for c in cards}
    for r in load(path):
        c = by.get(r.get("id"))
        for k in ("q", "a"):
            if r.get(k): r[k] = bare(r[k])
        if not c: print("no such card:", r.get("id")); continue
        if c.get("ok") and not c.get("note"): print("SKIPPED, approved by a person:", c["id"], c["title"]); continue
        if r.get("off"): c["off"] = True; c.pop("note", None); print("switched off", c["id"]); continue
        if r.get("v") and r["v"] != c["v"]:
            c["v"] = r["v"]; c.pop("l", None); lyrics(c, True)
        if "line" in r and r.get("end") is None:
            r["end"] = predict(lyrics(c)["lines"], r["line"], r["a"]) if lyrics(c)["lines"] else None
            if r["end"] is None: print("could not work out the end, give it yourself:", c["id"]); continue
        if r.get("end") is not None and r.get("start") is None: r["start"] = max(0, r["end"] - 25)
        if c.get("q") and r.get("q") and r["q"] != c["q"]: c["tried"] = c.get("tried", []) + [f'{c["q"]} → {c["a"]}']
        for k in ("q", "a", "start", "end", "artist", "title", "year", "ua", "v"):
            if r.get(k) is not None: c[k] = r[k]
        for k in ("note", "ok", "line", "notime"): c.pop(k, None)
        p = os.path.join(CACHE, "lyrics", c["id"] + ".json")
        if os.path.exists(p) and load(p).get("l"): c["l"] = load(p)["l"]
        e, w = problems(c, cards); print(f'{c["id"]} {c["title"]} | {c.get("start")}-{c.get("end")} | {c.get("q")} → {c.get("a")}', *["\n   ERROR " + x for x in e], *["\n   warning " + x for x in w])
    write(CARDS, dump(cards))

if __name__ == "__main__":
    a = sys.argv[1:]; cmd = a[0] if a else ""
    if cmd == "pull": t, n, _ = pull(); print(f"{len(n)} cards, {sum(1 for c in n if c not in t)} changed here and not published")
    elif cmd == "todo": todo()
    elif cmd == "add" and a[1:]: add(a[1:])
    elif cmd == "info" and a[1:]: info(a[1:])
    elif cmd == "set" and a[1:]: set_(a[1])
    elif cmd == "check": sys.exit(1 if check(load(CARDS)) else 0)
    elif cmd == "times": times()
    elif cmd == "publish": publish()
    else: print(__doc__)
