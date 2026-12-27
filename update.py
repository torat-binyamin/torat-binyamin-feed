import html, json, pathlib, re, urllib.request
from datetime import datetime, timezone

CHANNEL = "UCbT4-nZcIQlSfGTQs9easlQ"
FEED = "https://www.youtube.com/feeds/videos.xml?channel_id=" + CHANNEL
OUT = pathlib.Path("data/videos.json")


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
    xml = urllib.request.urlopen(FEED, timeout=60).read().decode("utf-8")
    fresh = parse(xml)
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
