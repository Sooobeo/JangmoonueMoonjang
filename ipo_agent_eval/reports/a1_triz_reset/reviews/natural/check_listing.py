"""Reconcile a fixed DART equity-filing window against the whole disclosure index."""

from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from pathlib import Path
from urllib.parse import urlencode
import json
import re

from bs4 import BeautifulSoup
import requests


OUT = Path(__file__).resolve().parent
BASE = "https://dart.fss.or.kr"
TITLE = "증권신고서(지분증권)"
DAYS = [f"202611{d:02d}" for d in range(2, 7)]


def read_url(url):
    for attempt in range(3):
        try:
            r = requests.get(url, headers={"User-Agent": "Mozilla/5.0"}, timeout=25)
            r.raise_for_status()
            return r.content
        except requests.RequestException:
            if attempt == 2:
                raise


def get_page(start, end, section, page):
    q = {"startDate": start, "endDate": end, "currentPage": page, "maxResults": 100,
         "sort": "date", "series": "asc"}
    if section:
        q["publicType"] = section
    if section:
        url = BASE + "/dsab001/search.ax?" + urlencode(q)
    else:
        assert end == start
        q = {"selectDate": f"{start[:4]}.{start[4:6]}.{start[6:]}", "currentPage": page,
             "maxResults": 100}
        url = BASE + "/dsac001/mainAll.do?" + urlencode(q) if page == 1 else BASE + "/dsac001/search.ax?" + urlencode(q)
    blob = read_url(url)
    doc = BeautifulSoup(blob.decode("utf-8"), "html.parser")
    corpus = doc.get_text(" ", strip=True)
    count = re.search(r"총\s*([\d,]+)건", corpus)
    if not count and "조회 결과가 없습니다" not in corpus and "조회된 데이터가 없습니다" not in corpus and "검색된 자료가 없습니다" not in corpus:
        raise ValueError(f"Missing official total in {corpus[:240]}")
    shown = int(count[1].replace(",", "")) if count else 0
    rows = []
    for a in doc.select('tr a[href*="rcpNo="]'):
        match = re.search(r"rcpNo=(\d{14})", a.get("href", ""))
        if match:
            rows.append((match[1], re.sub(r"\s+", "", a.get_text(" ", strip=True))))
    assert len(rows) == min(100, max(0, shown - 100 * (page - 1))), (page, shown, len(rows))
    return {"url":url,"sha256":sha256(blob).hexdigest(),"shown":shown,"rows":rows}


def family(receipt):
    url = BASE + "/dsaf001/main.do?rcpNo=" + receipt
    blob = read_url(url)
    doc = BeautifulSoup(blob.decode("utf-8"), "html.parser")
    entries = []
    for opt in doc.select("#family option"):
        number = re.fullmatch(r"rcpNo=(\d{14})", opt.get("value", ""))
        label = " ".join(opt.stripped_strings)
        if number and TITLE in label and "[" not in label:
            entries.append(number[1])
    return {"receipt":receipt, "url":url, "sha256":sha256(blob).hexdigest(),
            "first_versions":sorted(entries), "page_title":doc.title.get_text(strip=True)}


def metadata(pages):
    return [{k:v for k,v in p.items() if k != "rows"} for p in pages]


def main():
    with ThreadPoolExecutor(4) as pool:
        firsts = list(pool.map(lambda d:get_page(d, d, None, 1), DAYS))
        tasks = [(day, p) for day, first in zip(DAYS, firsts) for p in range(2, (first["shown"]+99)//100+1)]
        other = list(pool.map(lambda x:get_page(x[0], x[0], None, x[1]), tasks))
        daily = list(pool.map(lambda d:get_page(d,d,"C001",1), DAYS))
    all_pages = firsts + other
    all_rows = [tuple(r) for p in all_pages for r in p["rows"]]
    assert len(set(n for n,_ in all_rows)) == len(all_rows) == sum(p["shown"] for p in firsts)
    original_list = json.loads((OUT/"dart_listing_page_1.json").read_bytes())
    equity_rows = [(r["receipt"], "".join(r["title"].split())) for r in original_list["records"]]
    day_rows = [tuple(r) for p in daily for r in p["rows"]]
    assert len(set(equity_rows)) == len(equity_rows) == original_list["reported_total"]
    assert sorted(day_rows) == sorted(equity_rows)
    assert set(equity_rows) <= set(all_rows)
    equity_registrations = [(n,t) for n,t in equity_rows if TITLE in t]
    all_index_equity = [(n,t) for n,t in all_rows if TITLE in t]
    only_all = set(all_index_equity) - set(equity_registrations)
    assert set(equity_registrations) <= set(all_index_equity)
    # The daily index can include a later attachment on an earlier receipt.
    assert all(n[:8] < DAYS[0] and t.startswith("[첨부") for n,t in only_all)
    with ThreadPoolExecutor(3) as pool:
        families = list(pool.map(family, [n for n,t in equity_registrations]))
    assert all(len(r["first_versions"]) == 1 and r["first_versions"][0] < DAYS[0] for r in families)
    ledger = {"window":[DAYS[0],DAYS[-1]], "source":"Financial Supervisory Service DART public web disclosure search",
              "index_all_disclosures":len(all_rows), "index_pages":metadata(all_pages),
              "daily_equity_pages":metadata(daily),"equity_week":len(equity_rows),
              "equity_registration_family_docs":len(equity_registrations),
              "family_verification":families,"titles":dict(Counter(t for n,t in equity_rows)),
              "daily_index_only_earlier_receipt_attachments":sorted(only_all),
              "initial_equity_receipts":[n for n,t in all_index_equity if t == TITLE],
              "eligible_issuers":[],"graded_new_issuers":0,
              "other_forms":[{"receipt":n,"title":t} for n,t in equity_rows if TITLE not in t]}
    (OUT/"public_index_crosscheck.json").write_text(json.dumps(ledger,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print(ledger["index_all_disclosures"],len(all_pages),len(equity_rows),len(equity_registrations),
          len(ledger["initial_equity_receipts"]))


if __name__ == "__main__":
    main()
