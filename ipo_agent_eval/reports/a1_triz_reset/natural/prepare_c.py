"""Freeze date-eligible sources for the natural extension's blinded role."""
import hashlib
import json
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import fitz
import requests
from bs4 import BeautifulSoup

BASE = Path(__file__).resolve().parent
SOURCE = BASE / "c_source"
ROOT = BASE.parents[2]
sys.path.insert(0,str(ROOT))
from scripts import main_c_reports as reports, main_c_prepare as prep, main_c_market as market
from scripts.main_c_reports import clean, digest, dump, norm, read

OLD = reports.SOURCE
reports.BASE = prep.BASE = BASE
reports.SOURCE = prep.SOURCE = market.SOURCE = SOURCE
KIND = "https://kind.krx.co.kr"
KIND_F = KIND + "/listinvstg/listinvstgcom.do"
FILE_DIR=BASE.parent / "reviews/natural"
CASES={
 "20261110000330":("마더스제약",["동아에스티","경보제약","HK이노엔","삼진제약","경동제약","명인제약","보령"]),
 "20261112000748":("태석광학",["에이유브랜즈","EssilorLuxottica","Fielmann Group","JINS Holdings"]),
 "20261117000140":("이나인페이",["갤럭시아머니트리","헥토파이낸셜"]),
 "20261117000221":("엠디에스코리아",["삼양식품","농심","삼진식품"]),
}
FOREIGN=["EssilorLuxottica","Fielmann Group","JINS Holdings"]


def fetch(url,path,params=None):
    if not path.exists():
        r=requests.get(url,params=params,headers={"User-Agent":"Mozilla/5.0","Referer":url},timeout=30)
        r.raise_for_status()
        assert len(r.content)>400 and "비정상 대량" not in r.content.decode("utf8","ignore")
        path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(r.content)
    return path.read_bytes()


def doc(raw):
    return BeautifulSoup(raw,"lxml")


def applications():
    saved=SOURCE/"application.json"
    if saved.exists():return read(saved)
    form=doc(fetch(KIND_F,SOURCE/"applications/form.html",{"method":"searchListInvstgCorpMain"})).select_one("#searchForm")
    args={i["name"]:i.get("value","") for i in form.select("input[name]") if i.get("type") not in ("checkbox","radio") or i.has_attr("checked")}
    args.update(method="searchListInvstgCorpSub",currentPageSize="500",pageIndex="1",forward="listinvstgcom_sub",fromDate="2026-01-01",toDate="2026-11-26")
    listing=doc(fetch(KIND_F,SOURCE/"applications/2026.html",args))
    names={v[0] for v in CASES.values()}; result={}
    for tr in listing.select("tbody tr[onclick]"):
        cells=tr.select("td");name=norm(cells[0].get("title",""))
        if name not in names:continue
        code=re.search(r"'(\d+)'",tr["onclick"])[1];path=SOURCE/"applications"/(code+".html")
        url=KIND_F+"?method=searchListInvstgCorpDetail&bizProcNo="+code
        data=fetch(url,path); tbl=doc(data)
        header=next(th for th in tbl.select("th") if th.get_text(strip=True)=="업종")
        result[name]={"industry":header.find_next_sibling("td").get_text(" ",strip=True),
                      "applied":cells[2].get_text(strip=True),"url":url,"snapshot":str(path.relative_to(BASE)),
                      "sha256":digest(data)}
    assert len(result)==4,result
    dump(saved,result);return result


def selection():
    listing=SOURCE/"kind/current.html"
    rows=market.corp_rows(fetch(KIND+"/corpgeneral/corpList.do",listing,{"method":"download","searchType":"13"}))
    apps=applications()
    # Roll today's exchange classification back using intervening official industry
    # change notices. A disappearing ticker below the chosen ticker needs review.
    market.changes("2026-11-09","2026-11-27")
    notices=read(SOURCE/"kind_changes/2026-11-09.json")["rows"]
    def pick(pair):
        receipt,(issuer,peers)=pair
        cutoff=receipt[:4]+"-"+receipt[4:6]+"-"+receipt[6:8]
        market.market((cutoff,"KSQ"))
        members=read(SOURCE/"membership"/cutoff/"KSQ.json")
        previous={r["ticker"]:r for r in members["rows"]}
        opts=sorted((r for r in rows if r["종목코드"] in previous and r["업종"]==apps[issuer]["industry"]
                    and r["회사명"] not in peers),key=lambda r:r["종목코드"])
        assert opts
        unknown=sorted(k for k in previous if k<=opts[0]["종목코드"] and k not in {r["종목코드"] for r in rows})
        intervening=[n for n in notices if n["published"][:10]>=cutoff and n["market"]=="코스닥"
                     and n["name"] in {v["name"] for k,v in previous.items() if k<=opts[0]["종목코드"]}]
        assert not unknown and not intervening,(unknown,intervening)
        evidence={"application":apps[issuer],"market":"KSQ","members":{k:v for k,v in members.items() if k!="rows"},
              "classification_file":str(listing.relative_to(BASE)),"classification_sha256":digest(listing.read_bytes()),
              "class_check":"KIND 현재 분류표에서 조회하고 접수일 직전 코스닥 거래일 구성원과 교차. 접수일 이후 업종 변경 공시와 더 낮은 종목코드의 소실 여부를 점검.",
              "first_eligible":opts[0],"intervening_change_notices":intervening,"lower_missing_codes":unknown,
              "changes":"c_source/kind_changes/2026-11-09.json","all_original_peers":peers}
        names={norm(r["회사명"]):r["종목코드"] for r in rows}
        names["hk이노엔"]="195940"
        todo=[(n,names[norm(n)]) for n in peers if n not in FOREIGN]
        todo.append((opts[0]["회사명"],opts[0]["종목코드"]))
        return receipt,cutoff,evidence,todo
    # Same-date issuers share their original market list.
    selections=[pick(p) for p in CASES.items()]
    dump(SOURCE/"selection.json",selections)
    return selections


def get_domestic():
    rows=selection()
    todo=[(name,ticker,cutoff) for rc,cutoff,proof,l in rows for name,ticker in l]
    with ThreadPoolExecutor(4) as pool:
        for item in pool.map(reports.collect,todo):
            print(item["name"],item.get("receipt"),item.get("issue",""),flush=True)


if __name__=="__main__":
    get_domestic()
