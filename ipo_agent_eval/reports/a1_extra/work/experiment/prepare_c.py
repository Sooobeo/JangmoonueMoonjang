"""Prepare original-source C packets for the additional IPO experiment."""

import argparse
import re
import sys
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from functools import cache
from pathlib import Path
from urllib.parse import urlencode

import fitz
import httpx


BASE = Path(__file__).resolve().parent
ROOT = BASE.parents[3]
DATA = ROOT.parent / "extra dataset"
SOURCE = BASE / "c_source"
ROSTER = BASE.parent / "enrollment/roster.json"
OLD = ROOT / "reports/a1_triz_reset/natural/c_source"
MAIN_SOURCE = ROOT / "reports/a1_main/v1/c_source"
OBSERVED = "2026-11-27"
sys.path.insert(0, str(ROOT))

from ipo_eval.blind_reviewer import load_packet
from scripts import main_c_market as market, main_c_prepare as prep, main_c_reports as reports
from scripts.main_c_reports import clean, digest, dump, norm, read

reports.BASE = prep.BASE = BASE
reports.SOURCE = prep.SOURCE = market.SOURCE = SOURCE
KIND_APPLICATION = market.KIND + "/listinvstg/listinvstgcom.do"
KIND_LIST = market.KIND + "/corpgeneral/corpList.do?method=download&searchType=13"
ENGLISH_DART = "https://englishdart.fss.or.kr"
MARKETS = {"코스닥": "KSQ", "코스닥시장": "KSQ", "유가증권": "STK", "유가증권시장": "STK"}
DISALLOWED = re.compile(r"공모가|희망s*공모|비교s*(?:기업|회사)|유사\s*회사|최종\s*선정|"
                        r"적용\s*PER|접수번호|전자공시시스템|https?://|file://|(?<!\d)\d{14}(?!\d)", re.I)
CONTACT = re.compile(r"[\w.+-]+@[\w.-]+\.[a-z]{2,}|(?<!\d)0\d{1,2}[- ]\d{3,4}[- ]\d{4}(?!\d)", re.I)
MARKED_BRAND = re.compile(r"\b([\w-]{3,})(?=\s*[™®])")
REVIEWED_BRANDS = {"Liftera", "Coolfase", "Coolsoniq", "리프테라", "쿨페이즈", "쿨소닉", "Invinity"}
ENGLISH_TOC = {"1. business overview": "1. 사업의 개요", "2. main products and services": "2. 주요 제품 및 서비스",
               "4. status of sales and orders": "4. 매출 및 수주상황"}


def location(path):
    return path.relative_to(BASE).as_posix()


def pinned(path, url):
    return {"snapshot": location(path), "sha256": digest(path.read_bytes()), "url": url}


def captured(path, prior):
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        path.write_bytes(prior.read_bytes())


def existing_rows():
    rows = []
    for pdf in sorted((ROSTER.parent / "originals").glob("*.pdf")):
        year = pdf.stem[:4]
        if not year.isdecimal():
            continue
        top = DATA / f"IPO_dataset_{year}/IPO_dataset/cases"
        for folder in top.glob(f"{pdf.stem[:8]}_*"):
            metadata = read(folder / "meta.json")
            if metadata["rcept_no"] == pdf.stem:
                date = pdf.stem[:8]
                rows.append({"case_id": folder.name, "issuer": metadata["corp_name"],
                             "corp_code": metadata["corp_code"], "receipt": pdf.stem,
                             "date": f"{date[:4]}-{date[4:6]}-{date[6:]}",
                             "pdf_path": pdf.relative_to(ROOT).as_posix(),
                             "pdf_sha256": digest(pdf.read_bytes()), "cohort": "unfrozen_inventory"})
    return rows


def case_metadata(row):
    return read(case_folder(row) / "meta.json")


def case_folder(row):
    case_id = row["case_id"]
    return DATA / f"IPO_dataset_{case_id[:4]}/IPO_dataset/cases" / case_id


def extract_applications(rows):
    work = SOURCE / "applications"
    current = work / "2026.html"
    captured(current, OLD / "applications/2026.html")
    form = market.html((OLD / "applications/form.html").read_bytes()).select_one("#searchForm")
    params = {element["name"]: element.get("value", "") for element in form.select("input[name]")
              if element.get("type") not in ("checkbox", "radio") or element.has_attr("checked")}
    params.update(method="searchListInvstgCorpSub", currentPageSize="500", pageIndex="1", forward="listinvstgcom_sub")
    paths = [current]
    for year in range(int(min(row["date"] for row in rows)[:4]) - 1, 2026):
        prior = work / f"{year}.html"
        prior_base = ROOT / "reports/a1_main/v1/c_source/ipo" / f"{year}.html"
        if prior_base.is_file():
            captured(prior, prior_base)
        else:
            market.fetch(prior, KIND_APPLICATION, {**params, "fromDate":f"{year}-01-01", "toDate":f"{year}-12-31"})
        paths.append(prior)
    applications = defaultdict(list)
    for path in paths:
        blob = path.read_bytes()
        sha = digest(blob)
        for tr in market.html(blob).select("tbody tr[onclick]"):
            cells = tr.select("td")
            if len(cells) < 3 or not cells[0].get("title"):
                continue
            submitted = cells[2].get_text(strip=True)
            code = re.search(r"'(\d+)'", tr["onclick"])
            if not code or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", submitted):
                continue
            applications[norm(cells[0]["title"])].append({"name": cells[0]["title"], "submitted": submitted,
                "application_id": code[1], "market": (cells[0].img or {}).get("alt", ""),
                "listing_snapshot": location(path), "listing_sha256": sha})
    return applications


def issuer_application(row, applications):
    eligible = [x for x in applications.get(norm(row["issuer"]), []) if x["submitted"] < row["date"]]
    if not eligible:
        return {}
    app = max(eligible, key=lambda candidate: candidate["submitted"])
    folder = SOURCE / "applications"
    path = folder / (app["application_id"] + ".html")
    url = KIND_APPLICATION + "?method=searchListInvstgCorpDetail&bizProcNo=" + app["application_id"]
    body = market.html(market.fetch(path, url))
    heading = next((header for header in body.select("th") if header.get_text(strip=True) == "업종"), None)
    if heading is None:
        return {}
    industry = heading.find_next_sibling("td").get_text(" ", strip=True)
    return {**app, **pinned(path, url), "industry": industry, "date_precision": "day"}


def listing_snapshot():
    path = SOURCE / "kind/current.html"
    captured(path, OLD / "kind/current.html")
    listing = market.corp_rows(path.read_bytes())
    current = {x["종목코드"]: x for x in listing}
    if len(current) < 1500:
        raise ValueError("Unexpected size of the exchange classification snapshot")
    return current


def dated_classifications():
    snapshots = []
    for file in sorted((MAIN_SOURCE / "kind").glob("??????????????.html"), reverse=True):
        dest = SOURCE / "kind" / file.name
        captured(dest, file)
        date = datetime.strptime(file.stem, "%Y%m%d%H%M%S").replace(tzinfo=timezone.utc)
        date = date.astimezone(timezone(timedelta(hours=9))).date().isoformat()
        snapshots.append((date, pinned(dest, file.with_suffix(".url").read_text().strip()), dest))
    return snapshots


def verification_sources(rows, current):
    path = SOURCE / "kind/current.html"
    cutoff_start = min(row["date"] for row in rows)
    notices_path = SOURCE / "kind_changes" / (cutoff_start + ".json")
    reusable = sorted((file for file in notices_path.parent.glob("????-??-??.json")
                       if file.stem <= cutoff_start and read(file).get("to") == OBSERVED), reverse=True)
    if reusable:
        notices_path = reusable[0]
        notices = read(notices_path)["rows"]
    else:
        notices = market.changes(cutoff_start, OBSERVED)
    notice_proof = pinned(notices_path, market.DETAILS)
    earlier = []
    for year in (2024, 2025):
        original = MAIN_SOURCE / "kind_changes" / f"{year}-01-01.json"
        if original.is_file():
            archived = SOURCE / "prior_change_notices" / original.name
            captured(archived, original)
            earlier.append(pinned(archived, market.DETAILS))
            notices = list({entry["receipt"]: entry for entry in read(archived)["rows"] + notices}.values())
    notice_proof["earlier_source_checks"] = earlier
    counts = {"current_companies": len(current), "change_notices": len(notices)}
    dump(SOURCE / f"screening-{cutoff_start}.json", {"observed_on": OBSERVED, **counts,
         "classification": pinned(path, KIND_LIST), "notices": notice_proof})
    return notices, extract_applications(rows), notice_proof


def peers_for(row, metadata, folder):
    basis = folder / "basis_release.json"
    if not basis.is_file():
        basis = folder / "basis.json"
    metadata_peers = [*metadata["peers"], *[{"name": name} for name in metadata["final_peers_unmatched"]]]
    identities = {norm(peer["name"]): peer for peer in metadata_peers}
    if basis.is_file():
        items = [item for item in read(basis)["items"] if item["family"] == "J2"]
        return [{**identities.get(norm(item["target"]), {}), "name": item["target"], "item_id": item["id"]} for item in items]
    return [{**peer, "item_id": None} for peer in metadata_peers if peer.get("status", "최종").startswith("최종")]


@cache
def snapshot_listings(path):
    return {r["종목코드"]: r for r in market.corp_rows(path.read_bytes())}


def historic_listing(ticker, old_name, cutoff, snapshots, notices):
    for date, source, path in snapshots:
        if date >= cutoff:
            continue
        listing = snapshot_listings(path).get(ticker)
        if not listing:
            continue
        aliases = {norm(old_name), norm(listing["회사명"])}
        change = any(date <= notice["published"][:10] < cutoff and norm(notice["name"]) in aliases
                     for notice in notices)
        if not change:
            return listing, {**source, "as_of": date}
    return None, None


def load_membership(cutoff, code):
    membership_path = SOURCE / "membership" / cutoff / (code + ".json")
    if not membership_path.is_file():
        if code != "KNX":
            market.market((cutoff, code))
        else:
            day = datetime.fromisoformat(cutoff) - timedelta(days=1)
            params = dict(method="searchListedIssueStatDetailSub", forward="listedissuestatdetail_down",
                          currentPageSize="3000", pageIndex="1", mktId=code, secugrpId="ST", detailType="1",
                          selDate=day.strftime("%Y%m%d"))
            saved = membership_path.with_suffix(".html")
            rows = market.corp_rows(market.fetch(saved, market.LISTING, params, True))
            if len(rows) < 20:
                raise ValueError("No complete historical KONEX membership listing")
            dump(membership_path, {**pinned(saved, market.LISTING), "params": params,
                 "as_of": day.date().isoformat(), "rows": [{"ticker": r["종목코드"], "name": r["회사명"]} for r in rows]})
    membership = read(membership_path)
    if membership["as_of"] >= cutoff or digest((BASE / membership["snapshot"]).read_bytes()) != membership["sha256"]:
        raise ValueError("Invalid historical exchange membership basis")
    return membership


def english_report(name, ticker, cutoff):
    """Discover the as-of receipt on FSS and recover its Korean underlying sections."""
    dest = SOURCE / "english_reports" / cutoff / ticker
    cached = dest / "report.json"
    if cached.is_file() and read(cached).get("sections") and not read(cached).get("issue"):
        return read(cached)
    entry = {"name": name, "ticker": ticker, "cutoff": cutoff, "sections": [], "published_precision": "day"}
    try:
        end = date.fromisoformat(cutoff) - timedelta(days=1)
        query = dict(currentPage=1, maxResults=100, maxLinks=10, sort="date", series="desc", autoSearchCorp="Y",
                     textCrpNm=ticker, startDate=(end - timedelta(days=550)).strftime("%Y%m%d"), endDate=end.strftime("%Y%m%d"))
        with httpx.Client(timeout=15, follow_redirects=True) as client:
            options = []
            entry["search_snapshots"] = []
            for page in range(1, 51):
                index_url = ENGLISH_DART + "/dsbb001/search.ax?" + urlencode({**query, "currentPage": page})
                saved_name = "company.html" if page == 1 else f"company-{page}.html"
                index, snapshot = reports.snapshot(client, dest, saved_name, index_url)
                body = market.html(index)
                page_count = re.search(r"\[\s*\d+\s*/\s*(\d+)\s*\]", body.get_text(" ", strip=True))
                entry["search_snapshots"].append(snapshot)
                for filing in body.select('a[href*="/dsbh001/main.do?rcpNo="]'):
                    title = clean(filing.get_text(" ", strip=True))
                    period = re.search(r"(?:Annual|Semi-Annual|Quarterly) Report\s*\((\d{4}\.\d{2})\)", title)
                    company = filing.find_parent("tr").select_one('a[onclick*="openCorpInfo"]')
                    if not period or not company or re.search(r"(?:Addition|Correction) of attachment", title, re.I):
                        continue
                    receipt_match = re.search(r"rcpNo=(\d{14})", filing["href"])
                    identity = re.search(r"'(\d{8})'", company["onclick"])
                    if not receipt_match or not identity or receipt_match[1][:8] > query["endDate"]:
                        raise ValueError("English DART report receipt or date out of scope")
                    options.append((period[1], receipt_match[1], identity[1], title))
                if options or not page_count or page >= int(page_count[1]):
                    break
            if not options or len({row[2] for row in options}) != 1:
                raise ValueError("No unique latest periodic filing in the FSS English search")
            period, receipt, identity, title = max(options)
            entry.update(period=period, receipt=receipt, published=receipt[:8], corp_code=identity, title=title)
            doc_url = ENGLISH_DART + "/dsbh001/main.do?rcpNo=" + receipt
            cover, entry["cover"] = reports.snapshot(client, dest, receipt + ".html", doc_url)
            for node in re.split(r"var node\d+\s*=\s*\{\};", cover.decode("utf-8")):
                attributes = dict(re.findall(r'''node\d+\['(\w+)'\]\s*=\s*"([^"]*)"''', node))
                label = clean(attributes.get("text", ""))
                localized = ENGLISH_TOC.get(label.casefold(), label)
                if not norm(localized).startswith(("1.사업의개요", "2.주요제품", "4.매출및수주", "4.매출실적")):
                    continue
                if attributes["rcpNo"] != receipt:
                    raise ValueError("English DART cover selected a different receipt")
                node_params = {key: attributes[key] for key in ("rcpNo", "dcmNo", "eleId", "offset", "length", "dtd")}
                node_url = ENGLISH_DART + "/report/eng/viewer.do?" + urlencode(node_params)
                try:
                    blob, snapshot = reports.snapshot(client, dest / receipt, attributes["eleId"] + ".html", node_url)
                except (httpx.HTTPError, ValueError) as error:
                    entry.setdefault("section_issues", []).append({"section": localized, "url": node_url,
                        "reason": f"{type(error).__name__}: {error}"})
                    continue
                if len(re.findall(r"[가-힣]", market.html(blob).get_text(" ", strip=True))) < 25:
                    continue
                entry["sections"].append({**snapshot, "section": localized, "document_id": attributes["dcmNo"]})
            if not entry["sections"]:
                raise ValueError("No Korean own-business section was recovered")
    except (httpx.HTTPError, OSError, ValueError, KeyError) as error:
        entry["issue"] = f"{type(error).__name__}: {error}"
    dump(cached, entry)
    return entry


def official_report(name, ticker, cutoff):
    korean = SOURCE / "reports" / cutoff / ticker / "report.json"
    if korean.is_file():
        prior = read(korean)
        if prior.get("sections"):
            return prior
    parallel = english_report(name, ticker, cutoff)
    if parallel.get("sections"):
        return parallel
    if korean.is_file():
        prior = read(korean)
        return {**prior, "english_gateway": parallel}
    korean_report = reports.collect((name, ticker, cutoff))
    return korean_report if korean_report.get("sections") else {**parallel, "korean_gateway": korean_report}


def prepare_options(row, candidates, applications, current, notices, notice_proof, snapshots):
    proof = {"classification": pinned(SOURCE / "kind/current.html", KIND_LIST),
             "notice_search": notice_proof,
             "classification_observed": OBSERVED, "lower_unresolved": [], "candidate_source_failures": []}
    profile = issuer_application(row, applications)
    desired = MARKETS.get(profile.get("market", ""))
    if not desired:
        desired = MARKETS.get(case_metadata(row)["market_guess"])
    if not profile or not desired:
        return {**proof, "reason": "issuer's pre-filing KRX industry or original market unavailable"}, None
    proof.update(sector=profile, target_market=desired)
    held = {norm(row["issuer"]), *(norm(peer["name"]) for peer in candidates)}
    held_tickers = {peer["ticker"] for peer in candidates if peer.get("ticker")}
    match = prep.label_key(profile["industry"])
    proof["membership"] = {}
    proof["additional_classifications"] = []
    other_market = "STK" if desired == "KSQ" else "KSQ"
    for markets in ((desired,), (other_market, "KNX")):
        members = {}
        for code in markets:
            membership = load_membership(row["date"], code)
            proof["membership"][code] = {k: v for k, v in membership.items() if k != "rows"}
            members.update({x["ticker"]: {**x, "market": code} for x in membership["rows"]})
        for ticker, member in sorted(members.items()):
            old_name = member["name"]
            listed = current.get(ticker)
            if ticker in held_tickers or norm(old_name) in held or (listed and norm(listed["회사명"]) in held):
                continue
            aliases = {norm(old_name), norm(listed["회사명"]) if listed else ""}
            changes = [notice for notice in notices if notice["published"][:10] >= row["date"]
                       and norm(notice["name"]) in aliases]
            if not listed or changes:
                listed, evidence = historic_listing(ticker, old_name, row["date"], snapshots, notices)
                if not listed:
                    proof["lower_unresolved"].append({"ticker": ticker, "name": old_name,
                         "reason": "historical industry unavailable", "notices": changes})
                    continue
                proof["additional_classifications"].append({"ticker": ticker, "industry": listed["업종"], **evidence})
            if prep.label_key(listed["업종"]) != match:
                continue
            evidence = official_report(listed["회사명"], ticker, row["date"])
            facts = prep.report_facts(evidence)
            if facts["business"]:
                proof["first_currently_verifiable_candidate"] = {**listed, "market": member["market"]}
                return proof, {"name": listed["회사명"], "ticker": ticker, "report": evidence, "facts": facts,
                               "item_id": None, "supplementary": True}
            proof["candidate_source_failures"].append({"ticker": ticker, "name": old_name,
                "reason": evidence.get("issue", "no eligible business excerpt"), "report": evidence})
        if proof["lower_unresolved"]:
            break
    return {**proof, "reason": "no candidate with verifiable cutoff industry and earlier business material"}, None


def candidate_record(peer, current_names, cutoff):
    ids = current_names.get(norm(peer["name"]), set())
    if len(ids) != 1:
        return {**peer, "reason": "unique domestic ticker unavailable"}
    ticker = next(iter(ids))
    report = official_report(peer["name"], ticker, cutoff)
    if peer.get("corp_code") and report.get("corp_code") != peer["corp_code"]:
        return {**peer, "ticker": ticker, "reason": "filing did not verify the original peer legal code", "report": report}
    facts = prep.report_facts(report)
    if not facts["business"]:
        return {**peer, "ticker": ticker, "reason": report.get("issue", "no prior company/product excerpt"), "report": report}
    return {**peer, "ticker": ticker, "report": report, "facts": facts, "supplementary": False}


def official_tickers(current):
    market_names = defaultdict(set)
    for ticker, company in current.items():
        market_names[norm(company["회사명"])].add(ticker)
    prior = ROOT / "reports/a1_main/v1/c_source/kind_names.json"
    for name, ids in read(prior)["rows"].items() if prior.is_file() else ():
        if not market_names[name]:
            market_names[name].update(ids)
    return market_names


def original_candidates(row, peers, current):
    market_names = official_tickers(current)
    with ThreadPoolExecutor(max_workers=3) as pool:
        return list(pool.map(lambda peer: candidate_record(peer, market_names, row["date"]), peers))


def supplied_record(row, peer, ticker, supplementary, source_folder=None):
    if not peer.get("name_masked"):
        return {**peer, "reason": "dated peer excerpt absent from supplied archive"}
    root = (source_folder or case_folder(row)) / "peers" / peer["name_masked"]
    if not (root / "meta.json").is_file() or not (root / "사업의내용.md").is_file():
        return {**peer, "reason": "dated peer excerpt absent from supplied archive"}
    peer_meta = read(root / "meta.json")
    document = root / "사업의내용.md"
    report = peer_meta.get("biz_report") or {}
    receipt, published = report.get("rcept_no", ""), report.get("rcept_dt", "")
    source_text = document.read_text(encoding="utf-8-sig").splitlines()
    if (peer_meta.get("corp_code") != peer.get("corp_code") or not re.fullmatch(r"\d{14}", receipt)
            or not re.fullmatch(r"\d{8}", published) or receipt[:8] != published
            or published >= row["date"].replace("-", "") or receipt not in source_text[0]):
        return {**peer, "reason": "supplied report identity or publication date could not be verified"}
    date_span = re.search(r"\((\d{4}\.\d{2})\)", report.get("report_nm", ""))
    period = date_span[1] if date_span else ""
    source = {"name": peer["name"], "receipt": receipt, "published": published, "period": period,
              "sha256": digest(document.read_bytes()), "url": "https://dart.fss.or.kr/dsaf001/main.do?rcpNo=" + receipt,
              "workspace_snapshot": document.relative_to(ROOT.parent).as_posix(), "precision": "day",
              "capture_mode": "supplied excerpt bearing the same identity and receipt; canonical direct report check unavailable"}
    facts = {"business": [], "financials": []}
    heading, table_header = "", ""
    for line_no, line in enumerate(source_text[1:], 2):
        if line.startswith("## "):
            heading, table_header = line[3:], ""
            continue
        if not line.strip() or DISALLOWED.search(line[:350]):
            continue
        tabular = line.startswith("|")
        if tabular and re.search(r"구분|매출액|품목|사업내용|주요제품|비율", line) and not re.search(r"\d[\d,.]*\s*%", line):
            if not table_header or not re.search(r"\d{1,3},\d{3}", line):
                table_header = line.strip("| ")
        source_fact = {**source, "location": f"{heading} / line {line_no}", "quote": line,
                       "text": clean(line.replace("|", " / ").strip(" /"))}
        if (len(facts["business"]) < 2 and re.match(r"[12]\.\s*(사업|주요)", heading)
                and re.search(r"당사|동사|사업부문|연결회사|^\|\s*(?:제품|상품)", line[:200])
                and re.search(r"제조|판매|공급|개발|가공|유통|제공|운영|생산|취급", line[:350])
                and not re.search(r"당사가 속한 산업|업계.{0,3}(동향|전망)|기재.{0,3}생략|참조하시", line[:100])):
            facts["business"].append(source_fact)
        if (len(facts["financials"]) < 2 and period and table_header and tabular
                and re.search(r"매출액|매출\s*(구성|비중|실적)|비율", table_header)
                and re.search(r"\d[\d.]*\s*%", line) and re.search(r"[가-힣]{2,}", line)
                and not re.match(r"\|\s*(?:총계|합계|소계|구분|계\s|단위)", line)):
            facts["financials"].append({**source_fact, "table_headers": [clean(table_header.replace("|", " / "))]})
    if not facts["business"]:
        return {**peer, "reason": "supplied statement has no verifiable qualifying business excerpt"}
    return {**peer, "ticker": ticker, "report": source, "facts": facts, "supplementary": supplementary}


def supplied_archive():
    """Index only dated own-report excerpts, without reading issuer masked material."""
    index = defaultdict(list)
    for year in (2024, 2025, 2026):
        for path in (DATA / f"IPO_dataset_{year}/IPO_dataset/cases").glob("*/meta.json"):
            metadata = read(path)
            reports_by_id = {r["name_masked"]: r.get("biz_report") for r in metadata["peer_data"]}
            for peer in metadata["peers"]:
                extracted = reports_by_id.get(peer["name_masked"])
                if extracted and extracted.get("rcept_dt") and peer.get("corp_code"):
                    index[norm(peer["name"])].append((extracted["rcept_dt"], path.parent, peer))
    for entries in index.values():
        entries.sort(key=lambda entry: entry[0], reverse=True)
    return index


def best_supplied(row, peer, ticker, supplementary, archive):
    primary = supplied_record(row, peer, ticker, supplementary)
    best = primary
    days = row["date"].replace("-", "")
    alternatives = archive.get(norm(peer["name"]), ())
    identities = {entry[2].get("corp_code") for entry in alternatives}
    if peer.get("corp_code"):
        identities &= {peer["corp_code"]}
    if len(identities) != 1:
        return primary
    earliest_improvement = primary.get("report", {}).get("published", "")
    for date, path, extracted in alternatives:
        if date < days and date > earliest_improvement and extracted.get("corp_code") in identities:
            enriched = {**extracted, **{key: peer[key] for key in ("item_id", "name") if key in peer}}
            recovered = supplied_record(row, enriched, ticker, supplementary, path)
            if recovered.get("facts"):
                best = recovered
                break
    return best


def exploratory_sources(row, metadata, peers, current, notices, applications, snapshots, archive):
    sector = issuer_application(row, applications)
    desired = MARKETS.get(sector.get("market", "")) or MARKETS.get(metadata["market_guess"])
    proof = {"sector": sector, "target_market": desired, "covered_membership": {}, "alternate_basis":
             "First verifiable supplied excerpt among historical members present in the available classification lists.",
             "historical_first_ticker": "not proven"}
    if not sector or not desired:
        return [], proof
    legal_tickers = official_tickers(current)
    names = {name: next(iter(tickers)) for name, tickers in legal_tickers.items() if len(tickers) == 1}
    originals = [best_supplied(row, peer, names.get(norm(peer["name"]), ""), False, archive) for peer in peers]
    records = [record for record in originals if record.get("facts") and record.get("ticker")]
    excluded = {norm(row["issuer"]), *(norm(peer["name"]) for peer in peers)}
    excluded_tickers = {ticker for name in excluded for ticker in legal_tickers[name]}
    extra = {norm(peer["name"]): peer for peer in metadata["peers"]
             if norm(peer["name"]) not in excluded and not peer["status"].startswith("최종")}
    match = prep.label_key(sector["industry"])
    other = "STK" if desired == "KSQ" else "KSQ"
    recover_official = row["receipt"] in {"20250616000353", "20260904000286"}
    for code in (desired, other):
        membership = load_membership(row["date"], code)
        proof["covered_membership"][code] = {k: v for k, v in membership.items() if k != "rows"}
        members = {entry["ticker"]: entry["name"] for entry in membership["rows"]}
        for ticker, member in sorted(members.items()):
            if ticker not in current or ticker in excluded_tickers:
                continue
            listed_name = current[ticker]["회사명"]
            name_key = norm(listed_name)
            if name_key in excluded or (name_key not in archive and name_key not in extra and not recover_official):
                continue
            peer = extra.get(name_key, {"name": listed_name})
            aliases = {norm(members[ticker]), norm(current[ticker]["회사명"])}
            changed = any(notice["published"][:10] >= row["date"] and norm(notice["name"]) in aliases
                          for notice in notices)
            classification, source = (historic_listing(ticker, members[ticker], row["date"], snapshots, notices) if changed
                                      else (current[ticker], pinned(SOURCE / "kind/current.html", KIND_LIST)))
            if not classification or prep.label_key(classification["업종"]) != match:
                continue
            supplement = best_supplied(row, peer, ticker, True, archive)
            if not supplement.get("facts") and recover_official:
                report = official_report(peer["name"], ticker, row["date"])
                facts = prep.report_facts(report)
                if facts["business"]:
                    supplement = {**peer, "ticker": ticker, "report": report, "facts": facts, "supplementary": True}
            if supplement.get("facts"):
                proof["selected"] = {"ticker": ticker, "company": peer["name"], "industry": classification["업종"],
                                    "market": code, "classification_source": source}
                return [*records, supplement], proof
    return records, proof


def blinded(row, issuer, peers, records):
    aliases = {row["issuer"], row["corp_code"], row["receipt"], *(p["name"] for p in peers),
               *(r["name"] for r in records), *(r["ticker"] for r in records),
               *(r["report"].get("corp_code", "") for r in records), *(r["report"].get("receipt", "") for r in records)}
    raw_facts = [*issuer, *(fact for record in records for group in record["facts"].values() for fact in group)]
    aliases.update(REVIEWED_BRANDS)
    for fact in raw_facts:
        aliases.update(MARKED_BRAND.findall(fact.get("quote", "")))
    aliases = {alias for alias in aliases if len(alias) >= 2}
    packet = {"issuer_evidence": [], "candidates": []}
    sources, links = {}, {}

    def add(facts, field):
        result = []
        for raw in facts:
            fact = {**raw, "field": field}
            masked, redactions = prep.mask(fact, aliases)
            masked = CONTACT.sub("[연락처]", masked).replace("[기업]™", "[제품]").replace("[기업]®", "[제품]")
            if DISALLOWED.search(masked) or not masked.strip():
                continue
            identifier = f"E{len(sources) + 1}"
            sources[identifier] = {**fact, "masked_excerpt": masked, "redactions": redactions}
            result.append({"evidence_id": identifier, "text": masked})
        return result

    packet["issuer_evidence"] = add(issuer, "issuer")
    for record in sorted(records, key=lambda value: digest(f"{row['receipt']}/{value['ticker']}".encode())):
        business = add(record["facts"]["business"], "business")
        if not business:
            continue
        identifier = f"C{len(links) + 1}"
        links[identifier] = {key: record.get(key) for key in ("name", "ticker", "item_id", "supplementary")}
        links[identifier]["peer"] = record["name"]
        financials = add(record["facts"]["financials"], "financials")
        packet["candidates"].append({"candidate_id": identifier, "business": business, "financials": financials, "multiples": []})
    visible = "\n".join(source["masked_excerpt"] for source in sources.values())
    if any(re.search(prep.alias_pattern(alias), visible, re.I) for alias in aliases):
        raise ValueError("Company or source identifier remains after redaction")
    return packet, links, sources


def prepare_one(row, current, notices, applications, notice_proof, snapshots, exploratory=False, archive=None):
    original_folder = BASE / "issuers" / row["receipt"]
    folder = BASE / "exploratory/issuers" / row["receipt"] if exploratory else original_folder
    current_status = folder / "c_status.json"
    if current_status.is_file() and read(current_status).get("ready"):
        status = read(current_status)
        load_packet(folder / "c.json", status["sha256"])
        print(row["receipt"], "already prepared and pinned", flush=True)
        return
    metadata = case_metadata(row)
    peers = peers_for(row, metadata, original_folder)
    if exploratory:
        records, proof = exploratory_sources(row, metadata, peers, current, notices, applications, snapshots, archive)
        candidates = [r for r in records if not r["supplementary"]]
        supplemental = next((r for r in records if r["supplementary"]), None)
        strict = original_folder / "c_status.json"
        proof["canonical_reasons"] = read(strict).get("reasons", []) if strict.is_file() else ["canonical preparation unresolved"]
        proof["lower_unresolved"] = []
        proof["notice_search"] = notice_proof
    else:
        candidates = original_candidates(row, peers, current)
        proof, supplemental = prepare_options(row, candidates, applications, current, notices, notice_proof, snapshots)
        records = [c for c in candidates if c.get("facts")] + ([supplemental] if supplemental else [])
    path = ROOT / row["pdf_path"]
    if digest(path.read_bytes()) != row["pdf_sha256"]:
        raise ValueError("Issuer original PDF hash changed")
    with fitz.open(path) as doc:
        issuer = prep.issuer_facts({**row, "date_kst": row["date"],
            "pdf_url": row.get("official_source_url") or "https://dart.fss.or.kr/dsaf001/main.do?rcpNo=" + row["receipt"]}, doc)
    for fact in issuer:
        fact["original_pdf"] = row["pdf_path"]
    if any(record["report"]["published"].replace("-", "") >= row["date"].replace("-", "") for record in records):
        raise ValueError("Peer statement is not from before the issuer filing date")
    packet, links, sources = blinded(row, issuer, peers, records)
    included = {link["item_id"] for link in links.values() if link.get("item_id")}
    issues_by_item = {c["item_id"]: c.get("reason", "removed in masking checks") for c in candidates if c.get("item_id")}
    issues = [{"item_id": c.get("item_id"), "name": c["name"], "reason": issues_by_item.get(c.get("item_id"),
               "verified company/business evidence unavailable")} for c in peers if c.get("item_id") not in included]
    reasons = []
    if not (original_folder / "basis_release.json").is_file():
        reasons.append("frozen original question list missing")
    if not packet["issuer_evidence"]:
        reasons.append("no admissible original issuer excerpt")
    if peers and not any(link["supplementary"] for link in links.values()):
        reasons.append(proof.get("reason", "supplemental business proof missing"))
    if proof["lower_unresolved"]:
        reasons.append("could not determine industry of lower ticker-code companies at filing date")
    if peers and not any(not link["supplementary"] for link in links.values()):
        reasons.append("no verified original peer business excerpt")
    dump(folder / "c_private.json", {"receipt": row["receipt"], "cutoff": row["date"], "sector": proof.get("sector"),
         "market_search": proof, "links": links, "sources": sources, "candidate_issues": issues,
         "candidate_documents": {r["ticker"]: r["report"] for r in records},
         "identifiability": "Industry terms and unusual product combinations can still suggest a company."})
    status = {"receipt": row["receipt"], "ready": not reasons, "original_j2": len(peers),
              "original_with_business": len(included), "issuer_excerpts": len(packet["issuer_evidence"]),
              "supplementary_ticker": supplemental["ticker"] if supplemental else None, "excluded_j2": issues,
              "reasons": reasons, "candidate_count": len(links), "sources": len(sources),
              "selection_rule": "exploratory_current_members_with_predated_own_filing" if exploratory else "canonical_historical_order",
              "canonical_reasons": proof.get("canonical_reasons", [])}
    if not reasons:
        scope = folder / "c.json"
        dump(scope, packet)
        status["sha256"] = digest(scope.read_bytes())
        load_packet(scope, status["sha256"])
    else:
        dump(folder / "c_unready_preview.json", packet)
    dump(folder / "c_status.json", status)
    print(row["receipt"], status["ready"], reasons, flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prefetch", action="store_true")
    parser.add_argument("--exploratory", action="store_true")
    parser.add_argument("--workers", type=int, default=2, choices=(1, 2, 3, 4))
    parser.add_argument("receipts", nargs="*")
    args = parser.parse_args()
    rows = read(ROSTER)["records"] if ROSTER.is_file() else existing_rows()
    if args.receipts:
        rows = [row for row in rows if row["receipt"] in args.receipts]
    if not rows:
        raise ValueError("No local issuer dossiers to prepare")
    current = listing_snapshot()
    if args.prefetch:
        for row in rows:
            peers = peers_for(row, case_metadata(row), BASE / "issuers" / row["receipt"])
            reports_ready = original_candidates(row, peers, current)
            print(row["receipt"], "originals prefetched", sum(bool(r.get("facts")) for r in reports_ready),
                  len(peers), flush=True)
        return
    print("collecting pre-filing classification evidence", len(rows), flush=True)
    notices, applications, notice_proof = verification_sources(rows, current)
    snapshots = dated_classifications()
    archive = supplied_archive() if args.exploratory else None
    all_names = {norm(row["회사명"]): {} for row in current.values()}
    prep.kind_names = lambda: all_names
    prep.listed_name_pattern()
    print("assembling role C evidence", "exploratory" if args.exploratory else "canonical", flush=True)
    def run_case(row):
        try:
            prepare_one(row, current, notices, applications, notice_proof, snapshots, args.exploratory, archive)
        except (OSError, ValueError, KeyError, RuntimeError) as error:
            folder = BASE / ("exploratory/issuers" if args.exploratory else "issuers") / row["receipt"]
            dump(folder / "c_status.json", {"receipt": row["receipt"], "ready": False,
                 "reasons": [f"{type(error).__name__}: {error}"]})
            print(row["receipt"], type(error).__name__, str(error), flush=True)
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        list(pool.map(run_case, rows))


if __name__ == "__main__":
    main()
