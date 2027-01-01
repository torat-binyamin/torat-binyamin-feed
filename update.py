import html, json, pathlib, re, sys, time, urllib.request
from datetime import datetime, timezone

CHANNEL = "UCbT4-nZcIQlSfGTQs9easlQ"
FEEDS = [
    "https://www.youtube.com/feeds/videos.xml?channel_id=" + CHANNEL,
    "https://www.youtube.com/feeds/videos.xml?playlist_id=UU" + CHANNEL[2:],
]
OUT = pathlib.Path("data/videos.json")
# YouTube answers the feed with HTTP 503 for a stretch around the morning upload
# (seen 04:50-06:15 UTC, i.e. 45+ minutes), so the retry window is ~75 minutes.
DELAYS = [30, 60, 120, 180, 300, 300, 300, 300, 300, 300, 300, 300, 300, 300, 300, 300, 300, 300]
UA = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
      "Chrome/131.0.0.0 Safari/537.36")


def fetch_once(url):
    req = urllib.request.Request(url, headers={
        "User-Agent": UA,
        "Accept": "application/xml,text/xml,application/xhtml+xml,*/*;q=0.8",
        "Accept-Language": "he-IL,he;q=0.9,en;q=0.8",
    })
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read().decode("utf-8")


def fetch():
    attempts = len(DELAYS) + 1
    last = None
    for i in range(1, attempts + 1):
        for url in FEEDS:
            try:
                return fetch_once(url)
            except Exception as e:
                last = e
                print("feed fetch attempt %d/%d failed (%s): %r"
                      % (i, attempts, url.split("?")[-1], e), file=sys.stderr)
        if i <= len(DELAYS):
            time.sleep(DELAYS[i - 1])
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
    xml = fetch()
    fresh = parse(xml)
    if not fresh:
        raise SystemExit("feed parsed to zero videos; keeping the existing file")
    old_text = OUT.read_text(encoding="utf-8") if OUT.exists() else ""
    data = {"channel_id": CHANNEL, "videos": []}
    if old_text:
        data = json.loads(old_text)
    known = {v["id"]: v for v in data.get("videos", [])}
    added = 0
    changed = False
    for v in fresh:
        if v["id"] not in known:
            known[v["id"]] = v
            added += 1
            changed = True
        else:
            for k in ("title", "published", "url"):
                if v[k] and known[v["id"]].get(k) != v[k]:
                    known[v["id"]][k] = v[k]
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
