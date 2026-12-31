import json, re, urllib.request, xml.etree.ElementTree as ET
from collections import Counter
from datetime import datetime, timezone

FEEDS = ["https://news.google.com/rss/search?q=%22San+Jose%22+California+when:7d&hl=en-US&gl=US&ceid=US:en"]
STOP = set("""the a an and or of to in on for with at by from as is are was be been it its this that these those
after before over under new says say will can could may how why what who when where more most up out about into
not no has have had his her their they he she you your we our amid than then just also one two first
san jose josé california calif ca news area bay city""".split())

titles = set()
for url in FEEDS:
    try:
        req = urllib.request.Request(url, headers={"User-Agent":"personal-wordcloud"})
        with urllib.request.urlopen(req, timeout=60) as r:
            for item in ET.fromstring(r.read()).iter("item"):
                title = item.findtext("title") or ""
                if "news.google.com" in url: title = title.rsplit(" - ", 1)[0]  # drop outlet name
                titles.add(title)
    except Exception as e:
        print(f"::warning::{url} failed: {e}")

count = Counter()
for t in titles:  # count each word once per headline
    words = re.findall(r"[a-záéíóúñ][a-záéíóúñ'’-]+", t.lower())
    count.update({re.sub(r"['’]s$", "", w) for w in words} - STOP)

if count:  # keep the old cloud if every feed fails
    json.dump({"updated": datetime.now(timezone.utc).isoformat(), "headlines": len(titles),
               "words": count.most_common(80)}, open("words.json","w"))
