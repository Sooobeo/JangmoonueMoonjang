"""Pin the source, full question set, arithmetic and public counterfactuals before grading."""

import hashlib
import json
from decimal import Decimal as D
from pathlib import Path
import re
import fitz

HERE = Path(__file__).resolve().parent
OUT = HERE.parents[1] / "natural" / "issuers"
COMMON = ["발행사 적용 이익의 기간", "이익의 회계상 귀속 범위", "비교기업 기준주가의 관측기간·선택",
          "비교기업 PER의 집계 방식", "발행사 적용 주식 수", "주당 평가가액 계산", "공모가 할인율과 밴드"]

# Each anchor must be found on the leading physical page. Subsequent pages are
# the unmodified supporting evidence for that original question.
DATA = {
    "20261110000330": dict(
        name="마더스제약",period="TRAILING_FOUR_QUARTERS", attribution="CONSOLIDATED_PARENT",
        anchors=[
            ("적용 재무수치", [229,251,258,259,339,343]),
            ("지배주주 귀속 당기순이익", [251,258,343]),
            ("기준 주가 = Min", [250,247,248,249]),
            ("평균 PER", [250,240,241,247]),
            ("14,840,032", [251,230]), ("19,785", [251,229,230,250]),
            ("44.40% ~ 26.71%", [252,230])],
        peers=[("동아에스티",241),("경보제약",242),("HK이노엔",243),("삼진제약",244),("경동제약",245),("명인제약",245),("보령",246)],
        peer_extra=[239,240,241,250,316,320],
        adjustments=[], income=19316000000, shares=14840032, price=19785, per="15.20",
        components=[12868032,1900000,72000], mult=[38.65,24.29,11.30,11.19,8.48,6.58,5.92],
        rates=["44.40","26.71"],band=[11000,14500],income_check="11,204 − 10,685 + 18,797 = 19,316백만원. 2025년 온기에서 전년 3분기 누적을 차감하고 2026년 3분기 누적을 가산한 지배주주 순이익.",
        income_pages=[229,251,258,259], adjustment_note="실제 3분기 LTM 이익에 법률 충당부채 설정·환입이 함께 포함된다. 259쪽의 19,468백만원은 기간과 충당부채·세효과가 함께 달라진 별도 경상가정이다. 순수 기간 효과의 가격 영향은 산출하지 않았다.",
    ),
    "20261112000748":dict(name="태석광학",period="ANNUALIZED_INTERIM",attribution="STANDALONE",
        anchors=[("적용 재무수치",[225,290,291,437,440]),("당사는 증권신고서 제출일 현재 해당사항이 없습니다.",[438,437,440,290]),
                 ("기준주가 = Min",[287,284,285,286]),("전체 19.49",[287,267,268,288]),
                 ("8,321,118",[290,291,292]),("22,061",[290,226,287,291]),("20.68% ~ 8.44%",[292,226,293])],
        peers=[("에이유브랜즈",269),("EssilorLuxottica",276),("Fielmann Group",278),("JINS Holdings",281)],peer_extra=[267,268,287,374,381],
        adjustments=[("상환전환우선주 파생상품평가손익","파생상품평가손실(이", -1106981062),
                     ("주식보상비용","336,936,485",336936485),("상환전환우선주 이자비용","이자비용",167307384)],
        income=9418166497,shares=8321118,price=22061,per="19.49",mult=[14.50,30.21,15.61,17.65],
        components=[6611976,1652000,57142],rates=["20.68","8.44"],band=[17500,20200],
        income_check="별도 2026년 3분기 누적 7,666,362,066 − 1,106,981,062 + 336,936,485 + 167,307,384 = 7,063,624,873원. × 4/3 = 9,418,166,497원(원 미만 반올림).",
        income_pages=[225,290,291,437,438,440],adjustment_note="2025년 하반기 채무면제이익은 표 291쪽 비교기간에만 반영되며 실제 2026년 3분기 연환산 적용 이익에 새로운 조정 항목으로 추가하지 않는다."),
    "20261117000140":dict(name="이나인페이",period="TRAILING_FOUR_QUARTERS",attribution="CONSOLIDATED_PARENT",
        anchors=[("적용 재무수치",[219,243,338,341]),("지배주주 당기순이익의 합계",[243,338,341]),
                 ("가장 낮은 값",[243,241,242]),("적용 PER(배)",[243,238,242]),("24,120,388",[243,219]),
                 ("11,800 원",[243,219,220,242]),("36.44% ~ 11.02%",[244,220])],
        peers=[("갤럭시아머니트리",238),("헥토파이낸셜",239)],peer_extra=[235,236,237,238,242,243,301,303],
        adjustments=[],income=17407866543,shares=24120388,price=11800,per="16.35",mult=[19.20,13.50],
        components=[20487055,3500000,133333],rates=["36.44","11.02"],band=[7500,10500],
        income_check="19,586,095,421 − 14,196,178,265 + 12,017,949,387 = 17,407,866,543원. 2025년 온기, 전년 3분기 누적과 2026년 3분기 누적 지배주주 순이익.",
        income_pages=[219,243,338],adjustment_note="기간 간 실적을 이어 붙인 산식 이외에 적용 이익의 별도 가감 항목은 발견되지 않았다."),
    "20261117000221":dict(name="엠디에스코리아",period="TRAILING_FOUR_QUARTERS",attribution="STANDALONE",
        anchors=[("적용 재무수치",[214,230,322,327]),("연결재무제표 작성 대상 법인이 아니므로",[324,325,327,230]),
                 ("기준주가 = Min",[230,228,229]),("평균 PER(배)",[230,224,229]),
                 ("7,067,500",[230,215]),("13,648원",[230,215,229]),("9,500원 ~ 11,500원",[230,215,231])],
        peers=[("삼양식품",225),("농심",226),("삼진식품",226)],peer_extra=[218,223,224,229,230,295,302],
        adjustments=[],income=7092271182,shares=7067500,price=13648,per="13.6",mult=[19.2,13.3,8.3],
        components=[5000000,2000000,67500],rates=["30.4","15.7"],band=[9500,11500],
        income_check="공시가 2026년 3분기 LTM 별도 순이익 7,092,271,182원을 적용했다. 327쪽에는 2025년 온기와 2026년 3분기 누적이 있고 이 표의 2025년 3분기 누적 자료는 별도로 제시하지 않았다. LTM의 독립 재합산은 미확인.",
        income_pages=[214,230,322,324,327],adjustment_note="적용 산식에는 이익 조정 가감 항목이 제시되지 않았다.")
}

def normalize(s):
    return re.sub(r"\s+", " ", s).strip()


def source_row(pages, number, anchor):
    for line in pages[number].splitlines():
        if anchor in normalize(line):
            return normalize(line)
    raise ValueError(f"Missing literal at {number}: {anchor}")


def prepare(n,c,receipt_record):
    path=HERE/"filings_source"/(n+".pdf")
    assert hashlib.sha256(path.read_bytes()).hexdigest()==receipt_record["pdf_sha256"]
    with fitz.open(path) as pdf:
        need=set(sum((p for _,p in c["anchors"]),[])) | set(c["peer_extra"]) | {p for _,p in c["peers"]} | set(c["income_pages"])
        for _,page in c["peers"]:
            need.add(page+1)
        pages={p:pdf[p-1].get_text(sort=True) for p in sorted(need)}
    roles=[c["period"],c["attribution"],None,None,None,None,None]
    items=[]
    for i,(anchor,allowed) in enumerate(c["anchors"]):
        text=source_row(pages,allowed[0],anchor)
        items.append(dict(family="J1" if i<2 else "J3",question=COMMON[i],target="최종 비교기업" if i in (2,3) else c["name"],
                          choice=text,category=roles[i],pages=allowed,quote=text,impact=None,mandatory=False))
    for name,anchor,component in c["adjustments"]:
        quote=source_row(pages,290,anchor)
        items.append(dict(family="J1",question=name+"의 적용 이익 조정 근거",target=name,choice=quote,category=None,
                          pages=[290,288,291,437,438,440],quote=quote,impact=None,mandatory=False))
    for peer,pg in c["peers"]:
        line=source_row(pages,pg,peer)
        allowed=list(dict.fromkeys([pg,pg+1,*c["peer_extra"]]))
        items.append(dict(family="J2",question=peer+"의 사업 비교 적합성",target=peer,choice="공시 최종 PER 산정에 포함",
                          category=None,pages=allowed,quote=line,impact=None,mandatory=False))
    for i,r in enumerate(items,1):
        r["id"]=f"{n}-{i:02d}"
    mult = list(map(lambda x:D(str(x)),c["mult"]))
    per=D(c["per"]); price=D(c["price"]); shares=D(c["shares"]); inc=D(c["income"])
    calc=inc/shares*per
    displayed=D(1).scaleb(per.as_tuple().exponent)
    # A published PER may be rounded before display, while a published value
    # was calculated with the undisplayed decimals. Test compatibility explicitly.
    low=inc/shares*(per-displayed/2); high=inc/shares*(per+displayed/2)
    assert low-D(".5") <= price <= high+D(".5")
    assert abs(sum(mult)/len(mult)-per) <= displayed/2
    assert sum(c["components"])==c["shares"]
    discount_margin=D(1).scaleb(D(c["rates"][0]).as_tuple().exponent)/2
    rate_checks=[abs((1-D(b)/price)*100-D(r))<=discount_margin for b,r in zip(c["band"],c["rates"])]
    checks=[
        {"name":"기간·귀속·조정","pages":c["income_pages"],"result":c["income_check"],"scope":c["adjustment_note"]},
        {"name":"비교기업 평균 PER","pages":items[3]["pages"],"per_by_company":dict(zip([p for p,_ in c["peers"]],c["mult"])),"mean":float(sum(mult)/len(mult)),"published":str(per),"result":"표시 정밀도 안에서 일치"},
        {"name":"주식 수","pages":items[4]["pages"],"components_shares":c["components"],"sum":c["shares"],"result":"합계 일치"},
        {"name":"주당 평가가액","pages":items[5]["pages"],"income_krw":c["income"],"published_per":str(per),
         "applied_shares":c["shares"],"published_value_krw":c["price"],"recalculated_krw":float(calc),
         "using_unrounded_per_interval_krw":[float(low),float(high)],
         "result":"원 반올림 일치" if abs(price-calc)<D(".5") else "표시 배수로는 원 반올림 불일치. 공시 배수 표시 정밀도를 허용하면 양립 가능"},
        {"name":"할인·밴드","pages":items[6]["pages"],"rate_percent_lower_and_upper":c["rates"],"band_krw":c["band"],
         "reverse_discount_percent":[float((1-D(x)/price)*100) for x in c["band"]],
         "band_at_displayed_rate_krw":[float(price*(1-D(r)/100)) for r in c["rates"]],
         "result":"표시 할인율 반올림 범위 일치" if all(rate_checks) else "표시 주당가 기준 할인율 역산 시 하단 마지막 자리가 0.01%p 다르다. 표시율을 곱하면 하단 17,498.79원으로 공시 17,500원과 약 1.21원 차이. 원 단위 계산에 쓰인 비표시 정밀도는 미확인."}]
    if n=="20261112000748":
        alt=23104
        frac=abs(alt-c["price"])/c["price"]
        alternate=D(9863202062)*per/shares
        items[0]["impact"]=frac
        checks.append({"name":"신고서에 명시한 비교기간 대안","pages":[290,291,292],"formula":"같은 주식수·배수·회사, 2026년 반기 LTM 조정이익(원) × PER ÷ 주식 수","income":9863202062,"recalculated_krw":float(alternate),"published_alternative_krw":alt,"relative_to_original":frac,"result":"공시에 함께 실린 별도 기준. 기간과 기간별 조정 내역 전체가 다른 비교"})
        for idx,(_,_,signed_component) in enumerate(c["adjustments"],7):
            alt=(D(7063624873)-signed_component)*D(4)/3*per/shares
            impact=float(abs(alt-price)/price)
            items[idx]["impact"]=impact
            checks.append({"name":"실제 누적 순이익 조정 한 건을 원상복구한 민감도","item":items[idx]["id"],"pages":[290,291],
                           "formula":"(7,063,624,873원 − 해당 부호 포함 개별 가감액) × 4/3 × 19.49 ÷ 8,321,118주","signed_component_krw":signed_component,
                           "alternative_krw":float(alt),"relative_to_original":impact,"result":"공시의 나머지 산식·가감은 고정한 기계적 민감도. 조정의 필요성은 독립적 판단 대상."})
    payload={"issuer":c["name"],"receipt":n,"corp_code":receipt_record["corp_code"],"doc":receipt_record["doc"],
             "source_pdf":path.relative_to(HERE.parents[3]).as_posix(),"source_url":receipt_record["pdf_url"],"sha256":receipt_record["pdf_sha256"],
             "items":items,"checks":checks}
    dest=OUT/n/"basis.json"
    dest.parent.mkdir(exist_ok=True,parents=True)
    dest.write_text(json.dumps(payload,ensure_ascii=False,indent=2)+"\n",encoding="utf8")
    print(c["name"],len(items),flush=True)


if __name__=="__main__":
    roster={r["receipt"]:r for r in json.loads((HERE/"extension_documents.json").read_bytes())}
    for number,case in DATA.items():
        prepare(number,case,roster[number])
