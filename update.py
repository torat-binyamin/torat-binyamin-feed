import html, json, os, pathlib, re, sys, time, urllib.request
from datetime import date, datetime, time as dtime, timedelta, timezone
from zoneinfo import ZoneInfo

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


# --- Shabbat and Yom Tov: the intake stays quiet -------------------------
# Hebrew calendar conversion (Dershowitz-Reingold). Checked against hebcal for
# every day of 2026-2033: the Yom Tov set below matched exactly, 64 days.
HEBREW_EPOCH = -1373427
JERUSALEM = ZoneInfo("Asia/Jerusalem")


def _leap(y):
    return ((y * 7) + 1) % 19 < 7


def _months_in_year(y):
    return 13 if _leap(y) else 12


def _delay_1(y):
    months = (235 * y - 234) // 19
    parts = 12084 + 13753 * months
    day = months * 29 + parts // 25920
    if (3 * (day + 1)) % 7 < 3:
        day += 1
    return day


def _delay_2(y):
    last, present, nxt = _delay_1(y - 1), _delay_1(y), _delay_1(y + 1)
    if nxt - present == 356:
        return 2
    if present - last == 382:
        return 1
    return 0


def _new_year(y):
    return HEBREW_EPOCH + _delay_1(y) + _delay_2(y)


def _year_length(y):
    return _new_year(y + 1) - _new_year(y)


def _month_length(y, m):
    if m in (2, 4, 6, 10, 13):
        return 29
    if m == 12 and not _leap(y):
        return 29
    if m == 8 and _year_length(y) % 10 != 5:
        return 29
    if m == 9 and _year_length(y) % 10 == 3:
        return 29
    return 30


def _hebrew_to_rd(y, m, d):
    r = _new_year(y)
    if m < 7:
        for mm in range(7, _months_in_year(y) + 1):
            r += _month_length(y, mm)
        for mm in range(1, m):
            r += _month_length(y, mm)
    else:
        for mm in range(7, m):
            r += _month_length(y, mm)
    return r + d - 1


def gregorian_to_rd(d):
    y, m, day = d.year, d.month, d.day
    if m <= 2:
        y -= 1
    era = (y if y >= 0 else y - 399) // 400
    yoe = y - era * 400
    doy = (153 * (m + (-3 if m > 2 else 9)) + 2) // 5 + day - 1
    return era * 146097 + yoe * 365 + yoe // 4 - yoe // 100 + doy - 719468 + 719163


def hebrew_date(d):
    rd = gregorian_to_rd(d)
    y = (rd - HEBREW_EPOCH) // 366
    while _new_year(y + 1) <= rd:
        y += 1
    while _new_year(y) > rd:
        y -= 1
    m = 7 if rd < _hebrew_to_rd(y, 1, 1) else 1
    for _ in range(14):
        if rd <= _hebrew_to_rd(y, m, _month_length(y, m)):
            return y, m, rd - _hebrew_to_rd(y, m, 1) + 1
        m = 1 if m == _months_in_year(y) else m + 1
    raise ValueError("hebrew month walk failed for %s" % d)


# Yom Tov in Israel: 1-2 Tishrei, 10 Tishrei, 15 Tishrei, 22 Tishrei,
# 15 and 21 Nisan, 6 Sivan. Chol hamoed is a working day.
YOM_TOV = {(7, 1), (7, 2), (7, 10), (7, 15), (7, 22), (1, 15), (1, 21), (3, 6)}


def is_yom_tov(d):
    y, m, dd = hebrew_date(d)
    return (m, dd) in YOM_TOV


def quiet_reason(now):
    """Why the intake should not run now, or None."""
    d, t = now.date(), now.timetz().replace(tzinfo=None)
    if d.weekday() == 4 and t >= dtime(15, 0):
        return "Shabbat starts tonight"
    if d.weekday() == 5 and t < dtime(21, 0):
        return "Shabbat"
    if is_yom_tov(d) and t < dtime(21, 0):
        return "Yom Tov"
    if is_yom_tov(d + timedelta(days=1)) and t >= dtime(15, 0):
        return "Yom Tov starts tonight"
    return None


def now_jerusalem():
    sim = os.environ.get("TB_NOW", "").strip()
    if sim:
        when = datetime.fromisoformat(sim)
        return when if when.tzinfo else when.replace(tzinfo=JERUSALEM)
    return datetime.now(JERUSALEM)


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
    now = now_jerusalem()
    why = quiet_reason(now)
    if why:
        print("quiet: %s (%s) - nothing pulled, next run catches up"
              % (why, now.strftime("%Y-%m-%d %H:%M %Z")))
        return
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
