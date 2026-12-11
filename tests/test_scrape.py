import sys, shutil, csv
from datetime import date
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scraper"))
import scrape

def gma(items):
    body = "".join(f"<h3><a href='#'>{n}:</a></h3><p>{nums}</p><p>{jp}</p>" for n, nums, jp in items)
    return f"<html><body><p>Intro about Ultra Lotto 6/58, Grand Lotto 6/55 and more results.</p>{body}<h3>Swertres 9PM:</h3><p>2 5 8</p><p>P4,500</p></body></html>"

PAGES = {
 date(2026,12,8): gma([("Ultra Lotto 6/58","03 23 47 42 45 13","P678,166,091.00"),("Super Lotto 6/49","44 01 27 06 31 20","P175,413,328.00"),("Lotto 6/42","31 23 15 20 35 18","P29,665,152.00")]),
 date(2026,12,9): gma([("Grand Lotto 6/55","07 48 24 23 18 35","P45,640,327.03"),("Mega Lotto 6/45","38 02 29 23 32 28","P20,561,584.56")]),
 date(2026,12,10): gma([("Super Lotto 6/49","42 03 45 43 30 05","P181,196,358.00"),("Lotto 6/42","18 04 35 03 30 34","P34,045,576.00")]),
 date(2026,12,11): gma([("Ultra Lotto 6/58","01 01 02 03 04 05","P700,000,000.00")]),   # bad: duplicate numbers
}
PHIL = {
 "Lotto results for December 9, 2026": "<p>6/45 Lotto - 38 2 29 23 32 28</p><p>P20,561,384.00</p><p>6/55 Grand Lotto - 7 48 24 23 18 35</p><p>P45,640,327.00</p>",
 "Lotto results for December 10, 2026": "<p>6/42 Lotto - 18 4 35 3 30 34</p><p>P34,045,576.00</p><p>6/49 Super Lotto - 42 3 45 43 30 5</p><p>P181,196,358.00</p>",
}
INDEX = "<html>" + "".join(f"<a href='/p/{i}'>{t}</a>" for i, t in enumerate(PHIL)) + "</html>"

ARTICLE_WITH_RELATED_RESULTS = """
<p>Lotto results for December 8, 2026</p>
<p>6/42 Lotto - 31 23 15 20 35 18</p><p>P29,665,152.00</p>
<p>LOTTO RESULTS</p>
<p>Lotto results for December 5, 2026</p>
<p>6/42 Lotto - 5 9 17 20 39 1</p><p>P10,092,684.00</p>
"""
assert scrape.parse_philstar(ARTICLE_WITH_RELATED_RESULTS)["6/42"] == ([31, 23, 15, 20, 35, 18], 29665152.0)

def fake_fetch(url):
    if url.endswith("/lotto-results"):
        return INDEX
    if "/p/" in url:
        return list(PHIL.values())[int(url.rsplit("/", 1)[1])]
    for d, h in PAGES.items():
        if url == scrape.gma_url(d):
            return h
    return None

scrape.fetch = fake_fetch
shutil.copy("/tmp/seed.csv", scrape.RESULTS)
scrape.LOG.unlink(missing_ok=True)
rc = scrape.run(today=date(2026, 12, 11))
rows = list(csv.DictReader(open(scrape.RESULTS)))
new = [r for r in rows if r["draw_date"] >= "2026-12-08"]
for r in new: print(r)
print("exit code", rc)
print(open(scrape.LOG).read())
assert len([r for r in new if r["winners_source"] != "official"]) == 7
assert not any(r["draw_date"] == "2026-12-11" for r in rows)   # bad draw rejected
