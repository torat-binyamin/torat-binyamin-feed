import html, json, pathlib, re, sys, time, urllib.request
from datetime import datetime, timezone

CHANNEL = "UCbT4-nZcIQlSfGTQs9easlQ"
FEED = "https://www.youtube.com/feeds/videos.xml?channel_id=" + CHANNEL
OUT = pathlib.Path("data/videos.json")
ATTEMPTS = 3
UA = "Mozilla/5.0 (compatible; torat-binyamin-intake/1.0)"


def fetch(url, attempts=ATTEMPTS):
    last = None
    for i in range(1, attempts + 1):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=60) as r:
                return r.read().decode("utf-8")
        except Exception as e:
            last = e
            print("feed fetch attempt %d/%d failed: %r" % (i, attempts, e), file=sys.stderr)
            if i < attempts:
                time.sleep(10 * i)
    raise SystemExit("feed fetch failed after %d attempts: %r" % (attempts, last))


def parse(xml):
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
        })
    return items


def main():
    xml = fetch(FEED)
    fresh = parse(xml)
    if not fresh:
        raise SystemExit("feed parsed to zero videos; keeping the existing file")
    data = {"channel_id": CHANNEL, "videos": []}
    if OUT.exists():
        data = json.loads(OUT.read_text(encoding="utf-8"))
    known = {v["id"]: v for v in data.get("videos", [])}
    added = 0
    for v in fresh:
        if v["id"] not in known:
            known[v["id"]] = v
            added += 1
        else:
            for k in ("title", "published", "url"):
                if v[k]:
                    known[v["id"]][k] = v[k]
    videos = sorted(known.values(), key=lambda v: v.get("published", ""), reverse=True)
    data["channel_id"] = CHANNEL
    data["videos"] = videos
    data["count"] = len(videos)
    data["updated"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print("feed=%d new=%d total=%d" % (len(fresh), added, len(videos)))


main()
