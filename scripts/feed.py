"""Builds feed.xml (RSS) of produced episodes, read by Zapier to upload each new video to YouTube."""
import json, os, datetime
from email.utils import format_datetime
from xml.sax.saxutils import escape
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPO = os.environ.get("GITHUB_REPOSITORY", "alimarslan15-star/harita-shorts")
pub_path = os.path.join(ROOT, "published.json")
pub = json.load(open(pub_path, encoding="utf-8")) if os.path.exists(pub_path) else {}
done = [l.strip() for l in open(os.path.join(ROOT, "done.txt"), encoding="utf-8") if l.strip()]
now = datetime.datetime.now(datetime.timezone.utc)
for eid in done:
    pub.setdefault(eid, now.isoformat())
json.dump(pub, open(pub_path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
items = []
for eid in reversed(done):
    p = os.path.join(ROOT, "episodes", f"{eid}.json")
    if not os.path.exists(p): continue
    yt = json.load(open(p, encoding="utf-8")).get("youtube", {})
    title = yt.get("title", eid)
    raw = open(p, encoding="utf-8").read()
    emo = "\nEmoji: Twemoji (CC BY 4.0)." if '"sticker"' in raw else ""
    desc = (yt.get("description", "") + "\n\n" + " ".join(yt.get("tags", [])) +
            "\n\nUydu görüntüsü: Sentinel-2 cloudless - https://s2maps.eu by EOX IT Services GmbH (Contains modified Copernicus Sentinel data 2016 & 2017), CC BY 4.0. NASA Blue Marble." + emo).strip()
    url = f"https://github.com/{REPO}/releases/download/{eid}/{eid}.mp4"
    date = format_datetime(datetime.datetime.fromisoformat(pub[eid]))
    items.append(f"""  <item>
   <title>{escape(title)}</title>
   <link>{escape(url)}</link>
   <description>{escape(desc)}</description>
   <guid isPermaLink="false">{escape(eid)}</guid>
   <pubDate>{date}</pubDate>
   <enclosure url="{escape(url)}" type="video/mp4" length="0"/>
  </item>""")
xml = f"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0">
 <channel>
  <title>Harita Shorts</title>
  <link>https://github.com/{REPO}</link>
  <description>Her gün üretilen harita videoları</description>
{chr(10).join(items)}
 </channel>
</rss>
"""
open(os.path.join(ROOT, "feed.xml"), "w", encoding="utf-8").write(xml)
print(len(items), "items")
