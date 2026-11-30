"""Construct W12 question registries from the physical pages of the first filing."""
import argparse
import hashlib
import json
import re
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal as D
from pathlib import Path

import fitz
from openai import OpenAI

from ipo_eval.runner import api_key
from scripts.a1_main_blind import write_once
from scripts.current_validation import COMMON

ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / "reports/a1_extra/work"
NUMERIC = ("income", "multiple", "shares", "price", "band_low", "band_high", "discount_low_band", "discount_high_band")
UNIT = {"원":1, "천원":1000, "백만원":1000000, "억원":100000000, "주":1, "천주":1000, "배":1, "%":1}


def save(path, obj):
    write_once(path, (json.dumps(obj, ensure_ascii=False, indent=2) + "\n").encode())


def extract_pages(pdf):
    with fitz.open(pdf) as doc:
        joined = {i:"".join(p.get_text().split()).upper() for i,p in enumerate(doc,1)}
    keywords = ("주당평가가액","적용주식수","할인율","적용PER","주당평가액","주당평가가격","연환산","기준주가","주당평가금액","최종유사기업","최종비교기업","적용당기순이익","비교기업PER","주당평가가치")
    scores = {i:sum(k in t for k in keywords) for i,t in joined.items()}
    best = sorted((i for i in joined if scores[i] >= 2),key=lambda i:(-scores[i],-i))[:27]
    if not best:
        raise ValueError("산정표 식별 실패")
    candidates = set(best)
    for i in best[:12]:
        candidates.update(x for x in range(i-2,i+3) if x in joined)
    # The annual statements supply corroborating disclosure for the period and attribution.
    for i,t in joined.items():
        if sum(k in t for k in ("당기순이익","지배기업","비지배지분","주당이익")) >= 3:
            candidates.add(i)
            if len(candidates) >= 67:
                break
    ref = {}
    with fitz.open(pdf) as doc:
        for i in sorted(candidates):
            lines=[" ".join(t.split()) for t in doc[i-1].get_text(sort=True).splitlines() if t.strip()]
            for j,t in enumerate(lines,1):
                ref[f"{i}.{j}"] = t
    return ref, joined


RULE = """IPO 최초 신고서의 원문 자료 편집자다. 독립 채점이나 위험 등급 부여를 하지 않는다.
쪽.행 키가 붙은 원문에서 실제 발행사에 적용된 산식과 비교기업을 찾는다. 아래 JSON 객체 한 개를 출력한다.
historical은 실제 과거 이익 PER이면 true, 미래 추정 이익이 적용되면 false.
common은 순서대로 발행사 적용이익 기간, 회계상 귀속, 비교기업 기준주가 선정방식, PER 집계방식, 적용 주식수, 주당평가가액, 할인율과 밴드 각 7개의 객체. 각각 ref(가장 직접적인 쪽.행 한 개), choice(원문에서 확인되는 선택을 짧게 설명), support(관련 근거 물리쪽 정수 배열).
period는 LATEST_COMPLETE_FY/TRAILING_FOUR_QUARTERS/ANNUALIZED_INTERIM/OTHER/UNKNOWN, attribution은 STANDALONE/CONSOLIDATED_PARENT/OTHER/UNKNOWN.
adjustments는 발행사에 실제 적용한 개별 손익 조정 한 건마다 {name,ref,choice,support} 배열. peers는 최종 적용 배수 산정에 쓰인 모든 회사 원문 표 순서로 {name,ref,choice,support} 배열. 후보 추가·탈락 회사 금지. 기준일이 여러 개면 실제 채택된 표를 따른다.
numbers는 income,multiple,shares,price,band_low,band_high,discount_low_band,discount_high_band 키 각각 {value,unit,ref} 또는 null. 숫자는 반드시 ref의 단일 행에 실제 인쇄된 숫자의 문자열, 쉼표 허용. 표 단위는 원/천원/백만원/억원/주/천주/배/% 중 하나. 계산된 가상 수치 금지. 서로 다른 값이 있으면 실제 희망공모가 계산에 적용된 최종 값을 고른다. 주식수는 적용 주식총수, price는 할인 전 주당평가액이다. 할인율은 대응하는 각 밴드 끝점의 양수 퍼센트 숫자다. 근거가 누락되면 null. 전체분모·추가 조정이 모호하면 notes에 남겨라. 출력에 반드시 전체 키를 넣어라."""


def build(row):
    receipt = row["receipt"]
    folder = WORK/"experiment/issuers"/receipt
    target = folder/"basis.json"
    if target.exists():
        return receipt,"existing"
    pdf = ROOT/row["pdf_path"]
    assert hashlib.sha256(pdf.read_bytes()).hexdigest() == row["pdf_sha256"]
    refs, pages = extract_pages(pdf)
    folder.mkdir(parents=True,exist_ok=True)
    dossier = "\n".join(f"{key} {text}" for key,text in refs.items())
    verifier = []
    extraction = None
    for attempt in range(1,4):
        stamp = folder/f"basis_editor_{attempt}.json"
        if stamp.exists():
            raw = json.loads(stamp.read_bytes())["answer"]
        else:
            with OpenAI(api_key=api_key(), max_retries=1, timeout=170) as client:
                result = client.responses.create(model="gpt-6.1-terra",input="원문을 확인하고 JSON으로 제출한다.\n"+dossier, instructions=RULE+
                    ("\n이전에 검증에 실패한 위치를 다시 확인하라. "+str(verifier) if verifier else ""),
                    reasoning={"effort":"medium"},text={"format":{"type":"json_object"}},max_output_tokens=8500,store=False)
            raw=result.output_text
            save(stamp,{"model":result.model,"id":result.id,"usage":result.usage.model_dump(),"answer":raw,
                        "source_lines_sha256":hashlib.sha256(dossier.encode()).hexdigest()})
        try:
            extracted=json.loads(raw)
            if extracted["historical"] is False:
                return receipt,"not_historical_editor"
            if extracted["historical"] is not True or len(extracted["common"])!=7 or not extracted["peers"]:
                raise ValueError("seven common rows and final peers needed")
            rows = [*extracted["common"],*extracted["adjustments"],*extracted["peers"]]
            categories=(("period",("LATEST_COMPLETE_FY","TRAILING_FOUR_QUARTERS","ANNUALIZED_INTERIM","OTHER","UNKNOWN")),
                        ("attribution",("STANDALONE","CONSOLIDATED_PARENT","OTHER","UNKNOWN")))
            for j,(field,choices) in enumerate(categories):
                choice=rows[j]["choice"]
                if field not in extracted and choice in choices:
                    extracted[field]=choice
                    rows[j]["choice"]=refs[str(rows[j]["ref"])]
                if extracted.get(field) not in choices:
                    raise ValueError(f"{field} needs one of {choices}")
            for r in rows:
                if str(r["ref"]) not in refs or not r["choice"].strip():
                    raise ValueError(f"invalid original reference {r}")
            names=[r["name"] for r in extracted["peers"]]
            if len(set(names))!=len(names):
                raise ValueError("duplicate peer")
            values={}
            for k in NUMERIC:
                f=extracted["numbers"][k]
                if not f:
                    values[k]=None
                    continue
                cleaned=str(f["value"]).replace(",","")
                line=refs[str(f["ref"])].replace(",","")
                if not re.search(r"(?<![0-9.])"+re.escape(cleaned)+r"(?![0-9.])",line) or f["unit"] not in UNIT:
                    raise ValueError(f"numeral/unit on {k} {f} not found. Correct ref/value or use null")
                values[k]=D(cleaned)*UNIT[f["unit"]]
            extraction=extracted
            break
        except (KeyError,ValueError,TypeError,ArithmeticError) as err:
            verifier.append(str(err))
    if extraction is None:
        raise ValueError(str(verifier))
    items=[]
    for i,r in enumerate(rows):
        page=int(str(r["ref"]).split(".")[0])
        cite_pages=[page,*[x for x in r.get("support",[]) if isinstance(x,int) and x in pages]]
        j2=i>=7+len(extraction["adjustments"])
        name=r.get("name", row["issuer"])
        question=COMMON[i][1] if i<7 else name+("의 사업 비교 적합성" if j2 else "의 적용 이익 조정 근거")
        items.append(dict(id=f"{receipt}-{i+1:02d}",family="J2" if j2 else "J1" if i<2 or i>=7 else "J3",
            target=name,question=question,choice=r["choice"],category=extraction["period"] if i==0 else extraction["attribution"] if i==1 else None,
            quote=refs[str(r["ref"])],pages=list(dict.fromkeys(cite_pages)),impact=None,mandatory=False))
    assert len({i["question"] for i in items})==len(items)
    checks=[]
    def check(label, keys, formula, precision_key):
        if any(values[k] is None or values[k]<=0 for k in keys):
            checks.append(dict(name=label,status="미확인",reason="같은 산식의 원문 수치 부족"))
            return
        calc, actual=formula(*[values[k] for k in keys])
        raw=extraction["numbers"][precision_key]
        precision=D(1).scaleb(D(str(raw["value"]).replace(",","")).as_tuple().exponent)*UNIT[raw["unit"]]
        checks.append(dict(name=label,calculated=str(calc),published=str(actual),delta=str(calc-actual),
            status="통과" if abs(calc-actual)<=precision/2 else "표시값 차이·반올림 및 원문 검토",
            source={k:extraction["numbers"][k] for k in keys}))
    check("주당 평가가액",("income","multiple","shares","price"),lambda a,b,c,d:(a*b/c,d),"price")
    for end in ("low","high"):
        check("할인율 역산 "+end,("band_"+end,"price","discount_"+end+"_band"),lambda a,b,c:((1-a/b)*100,c),"discount_"+end+"_band")
    save(target,dict(receipt=receipt,issuer=row["issuer"],source_pdf=row["pdf_path"],sha256=row["pdf_sha256"],
        items=items,checks=checks,source_numbers=extraction["numbers"],editor_notes=extraction.get("notes"),editor_attempt=attempt,
        B_scope="적용 이익·주식수·배수의 원문 행과 주당가·밴드 표시값 검산. 미확인 또는 반올림 차이는 공통필수 선정 전 별도 원문 검토."))
    return receipt,len(items)


def run(row):
    try:
        print(build(row),flush=True)
    except Exception as err:
        print(row["receipt"],type(err).__name__,str(err)[:1400],flush=True)


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("receipts",nargs="*")
    parser.add_argument("--roster",type=Path,default=WORK/"enrollment/roster.json")
    args=parser.parse_args()
    data=json.loads(args.roster.read_bytes())
    roster=data if isinstance(data,list) else data.get("rows",data.get("records",[]))
    selected=[r for r in roster if r.get("pdf_sha256") and (not args.receipts or r["receipt"] in args.receipts)]
    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(run,selected))
