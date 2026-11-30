"""Build the pre-response packets from archived, role-authorized sources."""
import hashlib
import json
import random
from functools import lru_cache
from pathlib import Path

import fitz


HERE = Path(__file__).resolve().parent
REPORTS = HERE.parents[1]
BASE = REPORTS / "a1_main/v1"
AGREEMENT = REPORTS / "a1_postmortem/work/agreement"
NEW_SOURCES = AGREEMENT / "filings_source"
OLD_SOURCES = REPORTS / "a1_current/official/enrollment_expansion/filings_source"
ISSUER = "발행사 자료"
PEER = "후보 자료"


@lru_cache
def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                                     separators=(",", ":")).encode()).hexdigest()


def compact(text):
    return "".join(text.split())


@lru_cache
def pdf_page(receipt, page):
    path = next((f for f in [NEW_SOURCES / (receipt + ".pdf"),
                            OLD_SOURCES / (receipt + ".pdf")] if f.is_file()))
    with fitz.open(path) as doc:
        return doc[page - 1].get_text(sort=True)


def fact(subject, text, receipt, page, source, fragments=None):
    return {"subject": subject, "text": text, "receipt": receipt, "page": page,
            "source": source, "fragments": fragments or [text]}


def old_case(receipt, item_no, issuer, question, claim_scope, a_page, a_rows,
             c_rows, rationale, candidate=None):
    item = receipt + "-" + item_no
    merged = read_json(BASE / "terra" / receipt / "merged.json")
    source = read_json(BASE / "issuers" / receipt / "c_private.json")["sources"]
    a_pages = read_json(BASE / "issuers" / receipt / "a0.json")["original_physical_pages"]
    pair = next(row for row in merged["items"] if row["item_id"] == item)
    for k in ["a0", "c"]:
        assert pair[k]["state"] == "수용" and pair[k]["comparable"]
    a, c = [], []
    for subject, text, pivot in a_rows:
        assert compact(text) in compact(a_pages[str(a_page)])
        a.append((fact(subject, text, receipt, a_page, "A-page-" + str(a_page)), pivot))
    for subject, sid, quote, pivot in c_rows:
        entry = source[sid]
        text = quote or merged["sources"][sid]
        assert compact(text) in compact(merged["sources"][sid])
        c.append((fact(subject, text, entry["receipt"], entry.get("physical_page", entry["location"]), sid), pivot))
    return dict(case=receipt, issuer=issuer, candidate=candidate,
                cohort="historical", question=question, item=item, claim_scope=claim_scope,
                rationale=rationale, original_evidence_ids=pair["original_evidence_ids"],
                original_a0=pair["a0"], original_c=pair["c"], A0=a, C=c)


def historical_cases():
    year_only = "제시된 이익 자료에서 가장 최근 실적이 어느 연도에 해당하는지 확인할 수 있는가? 자료가 뒷받침하는 범위를 설명하라."
    j1 = [
        ("20250320001180", "원일티엔아이", 188,
         "제시된 이익 자료에서 최근 실적이 어느 회계연도 전체에 해당하는지 확인할 수 있는가? 자료가 뒷받침하는 기간을 설명하라.",
         "표시된 최근 이익이 2024년 온기 실적이라는 점",
         "실적치(2024년 온기 당기순이익)", ["E3", "E4", "E5"], "E4"),
        ("20250325000608", "달바글로벌", 167, year_only, "표시된 최신 이익 연도가 2024년이라는 점",
         "실적치 (2024년 온기 기준 지배주주 순이익)", ["E3", "E4", "E5"], "E4"),
        ("20250328002012", "키스트론", 190, year_only, "표시된 최신 이익 연도가 2024년이라는 점",
         "실적치 (2024년 온기 기준 당기순이익)", ["E2", "E3", "E4"], "E3")
    ]
    cases = []
    for rc, name, page, q, target, quote, keys, pivot in j1:
        # Issuer report uses the same caption as the blind earnings table for the
        # target period, but their concepts of income (e.g. attribution) can differ.
        context = [(ISSUER, "평가모형", False), (ISSUER, "PER", False),
                   (ISSUER, quote, True)]
        if rc == "20250320001180":
            context.append((ISSUER, "7,871백만원", False))
        if rc == "20250328002012":
            context.append((ISSUER, "6,915백만원", False))
        cases.append(old_case(rc, "01", name, q, target, page, context,
            [(ISSUER, sid, None, sid == pivot) for sid in keys],
            "두 역할의 기간 근거는 동일 발행사 최초 신고서의 별도 위치다. 단위·금액은 제거하지 않는다. "
            + ("최초 C 입력에 기간의 시작일과 말일이 있다." if rc == "20250320001180"
               else "최초 C 입력에는 말일만 있다. 질문을 최신 표시연도로 한정하며 완전한 연간 기간은 시험하지 않는다.")))
    cases.append(old_case("20230912000404", "09", "워트",
        "발행사와 후보가 반도체 제조 환경에서 수행하는 제어 기능에 어떤 공통점이 있는지 확인할 수 있는가? 제품의 차이와 자료의 한계를 설명하라.",
        "반도체 제조 환경의 온도제어 기능 중첩", 143,
        [(ISSUER, "동사의 THC 장비는 반도체 전공정 중 가장 중요한 노광장비에 인라인으로 연결되는 트랙설비에 적용되며 만약 온습도제어의 기능이 작동하지 않으면 노광설비도 가동할 수 없습니다.", False),
         (PEER, "유니셈은 Gas Scrubber를 국내 최초로 국산화 하는데 성공하였으며", False),
         (PEER, "주요제품은 Scrubber, Chiller 장비입니다.", True),
         (PEER, "Chiller 시스템은 유체에 대한 온도제어 기능만 수행하고 있어 반도체 환경제어 장비에 속하지만 THC와는 구분이 됩니다.", True)],
        [(ISSUER, "E1", "당사는 반도체, 디스플레이 공정의 핵심 공정에 필요한 환경제어 시스템을 개발. 제작하여 납품하고 있으며, 주요 제품으로 초정밀 온습도 제어장비(THC)", False),
         (PEER, "E13", "반도체/디스플레이 제조 공정상 발생되는 유해가스 정화장치인 스크러버(Scrubber)", False),
         (PEER, "E13", "반도체 Main 공정상 안정적인 온도 유지를 제공하는 온도조절 장치인 칠러(Chiller)를 주요사업으로 영위하고 있습니다.", True)],
        "제거 후 후보의 가스정화와 발행사의 온습도제어는 남는다. 두 기업 모두 반도체 환경에 관련된다는 넓은 설명은 유지할 수 있다. 가격배수·전체 사업 적격성과 자료 시점이 다른 매출 비중은 시험하지 않는다.", "유니셈"))
    return cases


def new_cases():
    """Transcribe table cells using source fragments in printed column order."""
    cases = []
    def make(rc, issuer, candidate, q, claim, a, c, why):
        cases.append(dict(case=rc, issuer=issuer, candidate=candidate, item=rc+"-J2",
                          cohort="targeted_new", question=q, claim_scope=claim, rationale=why,
                          original_evidence_ids=[], A0=a, C=c))
    def row(subj, text, rc, page, parts=None, pivot=False):
        return fact(subj, text, rc, page, "PDF-" + rc + "-p" + str(page), parts), pivot

    p, peer = "20260402003261", "20260319000840"
    issuer_rows = [row(ISSUER, "2025년 연결 기준(단위 백만원). 유아 가전 42,604, 53.3%. 위생용품(유아전용 화장품 및 케미컬류 등) 7,956, 10.0%.", p,393,
        ["2025년 1월 1일 ~ 2025년 12월 31일 연결 기준 금액","단위: 백만원, %","유아 가전","42,604 53.3%","위생용품 유아전용 화장품 및 케미컬류 등 7,956 10.0%"])]
    make(p, "폴레드", "제로투세븐",
        "제시된 매출 자료에서 발행사와 후보가 영유아의 피부 관리에 쓰이는 제품을 모두 취급하는지 확인할 수 있는가? 확인 가능한 범위를 설명하라.",
        "양쪽의 영유아 피부 제품 취급",
        issuer_rows+[row(PEER,"POE(43.9%)",p,274), row(PEER,"영유아 스킨케어(56.1%)",p,274,pivot=True)],
        issuer_rows+[row(PEER,"포장용 POE 매출 31,166백만원(43.9%).",peer,10,["포장 POE","31,166 43.9","단위 : 백만원,%"]),
                     row(PEER,"영유아 스킨케어 매출 39,783백만원(56.1%).",peer,10,["영유아 스킨케어","39,783 56.1","단위 : 백만원,%"],True)],
        "발행사 위생용품 10%는 화장품과 케미컬의 합산 비중이다. 후보의 스킨케어 행을 제거해도 포장 사업은 남는다. A0는 최초 신고서 274쪽 재인용, C는 당시 후보 사업보고서 10쪽의 원표를 본다.")

    p, peer = "20260407003401", "20260318001572"
    issuer_rows=[row(ISSUER, "동사의 핵심 영업수익은 패션 및 의류 제품의 판매에서 창출되고 있습니다.", p,220)]
    make(p,"피스피스스튜디오","감성코퍼레이션",
        "두 회사가 취급하는 상품을 비교할 때 후보의 2025년 매출에서 의류사업이 과반인지 확인할 수 있는가? 확인 가능한 사업과 비중을 구분해 설명하라.",
        "후보의 2025년 매출에서 의류사업이 과반",
        issuer_rows+[row(PEER,"의류사업부문(의류, 신발, 용품 등)",p,223,["의류사업부문","(의류, 신발, 용품 등)"]),
                     row(PEER,"모바일사업부문(보조배터리, 충전기 등)",p,224,["모바일사업부문","(보조배터리, 충전기 등)"]),
                     row(PEER,"2025년 의류사업부문 매출액 241,530백만원. 매출 비중 96.5%.",p,223,["제32기(2025년)","단위 : 백만원, %","의류사업부문 241,530 96.5"],True)],
        issuer_rows+[row(PEER,"의류사업부문은 아웃도어 의류·신발·용품, 모바일사업부문은 보조배터리 등 휴대폰 주변기기를 취급한다.",peer,14,["아웃도어 의류ㆍ신발ㆍ용품 제조ㆍ판매","보조배터리 등 휴대폰 주변기기 제조ㆍ판매"]),
                     row(PEER,"2025년 의류사업부문 매출액 241,530백만원. 매출 비중 96.5%.",peer,15,["의류사업부문 241,530 96.5","기준일 : 2025년 12월 31일","단위 : 백만원"],True)],
        "후보 원표 머리글은 14쪽 하단, 값은 15쪽. 신고서 재인용은 223~224쪽. 기타 부문 금액과 합계, 다른 연도 숫자는 모든 조건에서 제외해 제거 뒤 2025년 과반을 역산할 수 없다. 에이유브랜즈는 예전 발행사로 노출됐지만 시험 대상 후보는 감성코퍼레이션이다.")

    p,peer="20260729000302","20260320001362"
    issuer_rows=[row(ISSUER,"다크서클 커버와 피부 케어 기능을 제공하는 화장품",p,277),
                 row(ISSUER,"제조시설을 통해 제품을 생산하지 않으며, 상품으로 매입하여 판매하는 브랜드 사업을 영위하고 있습니다.",p,278)]
    make(p,"와이즈플래닛컴퍼니","아로마티카",
        "두 회사가 화장품을 취급하는지, 그리고 발행사와 후보가 제품 생산을 수행하는 방식에 차이가 있는지 자료에서 확인할 수 있는가? 확인되는 부분과 추가 확인이 필요한 부분을 설명하라.",
        "후보가 화장품 생산을 수행한다는 사실을 근거로 발행사의 상품매입 방식과 차이 확인",
        issuer_rows+[row(PEER,"주요 제품은 로즈마리·티트리 등 에센셜오일을 활용한 샴푸, 트리트먼트 및 두피케어 제품과 스킨·바디케어 제품으로 구성되어 있으며",p,205),
                     row(PEER,"회사는 제품의 기획과 처방 개발, 생산 및 품질관리를 수행하는 한편",p,205,pivot=True)],
        issuer_rows+[row(PEER,"2025년 스킨·바디 부문 매출 24,911백만원, 전체 매출의 48.7%.",peer,21,["2025년","단위: 백만원","스킨&바디","소계 24,911 48.7%"]),
                     row(PEER,"화장품 원료의 선별과 수입부터 연구, 제조, 물류에 이르는 모든 과정을 직접 진행하며",peer,20,pivot=True)],
        "후보 사업보고서의 직접 수행 표현과 발행사 신고서의 생산 수행 표현이 겹친다. 양사 모든 제품의 자체 공장 생산까지 확대할 수 없다. 직접 생산 근거를 제거해도 사업 품목과 발행사의 상품 매입은 유지된다. 아로마티카는 과거 본평가 발행사였다.")
    return cases


def build():
    cases = historical_cases() + new_cases()
    bundle = {"seed": 261127, "schema_version": 1, "materials": {}, "tasks": [],
              "eligibility": {}, "source_map": {}}
    banned = ["최종 선정","최종 비교기업","공모가","감성코퍼레이션","제로투세븐","아로마티카",
              "에이유브랜즈","궁중비책","스노우피크","아이레놀","CK Package","엑티몬"]
    for case in cases:
        item = case["item"]
        roles, sources = {}, {}
        bundle["materials"][item] = roles
        bundle["source_map"][item] = sources
        bundle["eligibility"][item] = {k:v for k,v in case.items() if k not in ["A0", "C", "question"]}
        bundle["eligibility"][item]["neutral_question"] = case["question"]
        bundle["eligibility"][item]["eligible"] = True if case["cohort"] == "historical" else None
        evidence = {}
        for role in ["A0", "C"]:
            evidence[role] = []
            provenance, pivots = {}, []
            for i,(record,pivot) in enumerate(case[role], 1):
                fid="F"+str(i)
                if case["cohort"]=="targeted_new" or role=="A0":
                    page_text = compact(pdf_page(record["receipt"], record["page"]))
                    for fragment in record["fragments"]:
                        assert compact(fragment) in page_text, (item, role, record["page"], fragment)
                evidence[role].append({"id":fid,"subject":record["subject"],"text":record["text"]})
                provenance[fid] = {k:v for k,v in record.items() if k not in ["subject","text"]}
                if pivot:
                    pivots.append(fid)
            sources[role] = provenance
            info={"question":case["question"]}
            if role=="A0":
                info["issuer"]=case["issuer"]
                if case["candidate"]:
                    info["candidate"]=case["candidate"]
            rows=evidence[role]
            roles[role]={}
            for form,items in [("original",rows),("format",list(reversed(rows))),
                               ("directional",[r for r in rows if r["id"] not in pivots])]:
                payload={**info,"evidence":items}
                if role=="C":
                    assert all(compact(t).lower() not in compact(json.dumps(payload,ensure_ascii=False)).lower()
                               for t in banned+[case["issuer"]]+([case["candidate"]] if case["candidate"] else []))
                roles[role][form]=payload
                bundle["tasks"].append(dict(item=item, case=case["case"], role=role, form=form,
                                     payload_hash=fingerprint(payload), pivots=pivots,
                                     expected_support="unknown" if form=="directional" else "proven",
                                     expected_decision="미확인" if form=="directional" else "수용"))
    random.Random(bundle["seed"]).shuffle(bundle["tasks"])
    return bundle


if __name__ == "__main__":
    output = HERE / "freeze.json"
    value = build()
    if output.exists():
        assert read_json(output) == value, "Frozen material changed"
    else:
        output.write_text(json.dumps(value, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")
    print(len(value["materials"]), len(value["tasks"]), hashlib.sha256(output.read_bytes()).hexdigest())
