import html, json, pathlib, re, sys, time, urllib.request
from datetime import datetime, timedelta, timezone

CHANNEL = "UCbT4-nZcIQlSfGTQs9easlQ"
FEEDS = [
    "https://www.youtube.com/feeds/videos.xml?channel_id=" + CHANNEL,
    "https://www.youtube.com/feeds/videos.xml?playlist_id=UU" + CHANNEL[2:],
]
CHANNEL_PAGE = "https://www.youtube.com/channel/" + CHANNEL + "/videos?hl=en&gl=US"
OUT = pathlib.Path("data/videos.json")
# YouTube's feed endpoint answers 503 for an hour or more around the morning
# upload (seen every morning 28.12-01.01, 04:50-06:35 UTC), so after a couple of
# tries on the feed we read the channel page instead, which keeps working.
DELAYS = [20, 40, 60, 120, 180, 300, 300, 300, 300, 300, 300]
UA = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
      "Chrome/131.0.0.0 Safari/537.36")


def get(url, accept):
    req = urllib.request.Request(url, headers={
        "User-Agent": UA,
        "Accept": accept,
        "Accept-Language": "en-US,en;q=0.9",
    })
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read().decode("utf-8", "replace")


def fetch_rss():
    last = None
    for url in FEEDS:
        try:
            return get(url, "application/xml,text/xml,*/*;q=0.8")
        except Exception as e:
            last = e
            print("rss failed (%s): %r" % (url.split("?")[-1], e), file=sys.stderr)
    raise last


def parse_rss(xml):
    items = []
    for m in re.finditer(r"<entry>(.*?)</entry>", xml, re.S):
        e = m.group(1)
        vid = re.search(r"<yt:videoId>(.*?)</yt:videoId>", e)
        if not vid:
            continue
        title = re.search(r"<title>(.*?)</title>", e, re.S)
        pub = re.search(r"<published>(.*?)</published>", e)
        items.append({
            "id": vid.group(1).strip(),
            "title": html.unescape(title.group(1).strip()) if title else "",
            "published": pub.group(1).strip() if pub else "",
            "url": "https://www.youtube.com/watch?v=" + vid.group(1).strip(),
            "approx": False,
        })
    return items


AGE = re.compile(r"(\d+)\s*(mo|[smhdwy])\s+ago")
UNIT = {"s": 1, "m": 60, "h": 3600, "d": 86400, "w": 604800, "mo": 2592000, "y": 31536000}


def parse_channel(page):
    """Read the channel's videos tab. Only the relative age is on the page, so
    these dates are marked approximate: good enough to add a video the same day,
    and the next working feed replaces them with exact times."""
    now = datetime.now(timezone.utc)
    items, seen = [], set()
    for m in re.finditer(r'"lockupMetadataViewModel":\{"title":\{"content":"(.*?)"\}', page):
        back = page[max(0, m.start() - 9000):m.start()]
        ids = re.findall(r'"videoId":"([A-Za-z0-9_-]{11})"', back)
        if not ids:
            continue
        vid = ids[-1]
        if vid in seen:
            continue
        seen.add(vid)
        texts = re.findall(r'"text":\{"content":"([^"]*)"', page[m.end():m.end() + 2500])
        age = None
        for t in texts:
            a = AGE.search(t)
            if a:
                age = a
                break
        published = ""
        if age:
            published = (now - timedelta(seconds=int(age.group(1)) * UNIT[age.group(2)])).strftime("%Y-%m-%dT%H:%M:%S+00:00")
        raw = m.group(1)
        try:
            title = json.loads('"' + raw + '"')
        except Exception:
            title = raw.replace('\\"', '"')
        items.append({
            "id": vid,
            "title": html.unescape(title),
            "published": published,
            "url": "https://www.youtube.com/watch?v=" + vid,
            "approx": True,
        })
    return items


def collect():
    attempts = len(DELAYS) + 1
    last = None
    for i in range(1, attempts + 1):
        try:
            items = parse_rss(fetch_rss())
            if items:
                print("source=feed attempt=%d" % i)
                return items
            last = "feed parsed to zero videos"
        except Exception as e:
            last = e
        try:
            items = parse_channel(get(CHANNEL_PAGE, "text/html,application/xhtml+xml"))
            if items:
                print("source=channel-page attempt=%d" % i)
                return items
            last = "channel page parsed to zero videos"
        except Exception as e:
            last = e
            print("channel page failed: %r" % (e,), file=sys.stderr)
        if i <= len(DELAYS):
            time.sleep(DELAYS[i - 1])
    raise SystemExit("could not read the channel after %d attempts: %r" % (attempts, last))


def main():
    fresh = collect()
    old_text = OUT.read_text(encoding="utf-8") if OUT.exists() else ""
    data = {"channel_id": CHANNEL, "videos": []}
    if old_text:
        data = json.loads(old_text)
    known = {v["id"]: v for v in data.get("videos", [])}
    added = 0
    changed = False
    for v in fresh:
        cur = known.get(v["id"])
        if cur is None:
            known[v["id"]] = {k: v[k] for k in ("id", "title", "published", "url")}
            added += 1
            changed = True
            continue
        for k in ("title", "url"):
            if v[k] and cur.get(k) != v[k]:
                cur[k] = v[k]
                changed = True
        # an exact time from the feed always wins over an approximate one
        if v["published"] and not v["approx"] and cur.get("published") != v["published"]:
            cur["published"] = v["published"]
            changed = True
        elif v["published"] and v["approx"] and not cur.get("published"):
            cur["published"] = v["published"]
            changed = True
    videos = sorted(known.values(), key=lambda v: v.get("published", ""), reverse=True)
    data["channel_id"] = CHANNEL
    data["videos"] = videos
    data["count"] = len(videos)
    if changed or not old_text:
        data["updated"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    new_text = json.dumps(data, ensure_ascii=False, indent=1) + "\n"
    if new_text == old_text:
        print("feed=%d new=0 total=%d no change" % (len(fresh), len(videos)))
        return
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(new_text, encoding="utf-8")
    print("feed=%d new=%d total=%d" % (len(fresh), added, len(videos)))


main()
