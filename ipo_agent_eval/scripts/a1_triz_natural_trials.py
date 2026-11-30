"""Freeze and run natural-cohort perturbations using only original role-specific documents."""
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from random import Random

from scripts import a1_triz_reset_run as reset
from scripts.a1_triz_natural import NAT, digest, inputs, put, read, terra, ensure_model


# Each row is (source locator, verbatim excerpt or full blind row, pivotal).
# A0 source locators are physical pages inside its original packet. C sees its own redacted issued rows.
DRUG="20261110000330"
PAY="20261117000140"
DESIGNS={
 DRUG+"-11":("후보 자료에서 정제 형태 의약품이 매출을 낸 품목으로 확인되는가? 다른 제형의 근거와 구별하라.",
              "후보의 정제형 완제의약품 제품 매출","제품군이라는 부분 근거",["A11","E25"],
              {"A0":[(244,"2025년         2026년 상반기",False),(244,"주사제     순환기계, 중추신경계,           46,565(15.1%)       19,979(13.5%)",False),(244,"정제                                     167,849(54.3%)       84,069(56.9%)",True)],
               "C":[("E26",None,False),("E25",None,True)]}),
 DRUG+"-12":("후보가 의약품 제품을 판매하는 것과 별도로, 의약품 상품에서도 매출을 냈다는 점을 자료로 확인할 수 있는가?",
              "후보의 의약품 상품 매출 존재","제품과 상품의 매출 구성 중 일부",["A12","E15"],
              {"A0":[(245,"2025년         2026년 상반기",False),(245,"의약품 제품   순환기계용제, 혈압강하제, 소화기관용제 등     126,031(64.2%)     66,169(66.1%)",False),(245,"의약품 상품         정신신경용제 등                 55,004(28.0%)     26,744(26.7%)",True)],
               "C":[("E15","당사는 1976년 2월 12일에 의약품 제조, 판매 등을 주 영업목적으로 설립되어 현재까지 꾸준한 성장을 이어오고 있습니다.",False),("E15","제품매출이 약 66%",False),("E15","상품매출이 약 27%",True)]}),
 DRUG+"-13":("후보의 완제의약품 생산에 대해, 후보가 자체 생산한다는 사실을 자료로 확인할 수 있는가? 판매나 유통에 관한 내용과 구별하라.",
              "후보의 완제의약품 자체 생산","제조·판매 비교 중 제조 여부",["E7","E8"],
              {"A0":[(246,"판매는 도매를 통한 유통이 대부분을 차지",False),(246,"원료 합성부터 완제의약 품 생산까지 전 공정을 자체 수행하고 있습니다.",True)],
               "C":[("E9",None,False),("E7","전문의약품을 생산ㆍ판매하는 기업입니다.",True),("E8","원료합성에서부터 완제의약품 생산에 이르기까지 전 공정을 생산할수 있는 기술력과 cGMP에서 요구되는 인프라 기준에 맞춰 설계된 생산설비를 통해 세계 제약시장에서 요구하는 우수 의약품을 생산하고 있으며",True)]}),
 PAY+"-02":("발행사 자료에서 연결 지배기업 소유주에게 귀속되는 이익을 식별해 귀속 범위의 기준으로 사용할 수 있는가? 전체 이익과 구별한 근거를 제시하라.",
             "연결 지배기업 소유주 이익의 식별","원래 이익 귀속 범위",["A02","E6","E7"],
             {"A0":[(338,"가. 요약연결재무정보",False),(243,"적용 당기순이익                 (A)                          17,407,866,543 원",False),(243,"최근 4개분기의 지배주주 당기순이익의 합계",True),(243,"2025년 온기 지배주주 당기순이익            (A)                         19,586,095,421 원",True)],
              "C":[("E5",None,False),("E7",None,False),("E6",None,True)]}),
}


def excerpt(text, target):
    if target is None:
        return text
    indexes=[n for n,x in enumerate(text) if not x.isspace()]
    normalized="".join(text[n] for n in indexes)
    needle="".join(target.split())
    start=normalized.index(needle)
    return " ".join(text[indexes[start]:indexes[start+len(needle)-1]+1].split())


def make_spec():
    root=NAT/"agreement"
    path=root/"freeze_v3.json"
    spec={"frozen_utc":read(path)["frozen_utc"] if path.exists() else datetime.now(UTC).isoformat(),
          "tasks":[],"materials":{},"sources":{},"eligibility":{},
          "protocol_sha":digest(NAT/"실행_등록.md"),"review_rules_sha":digest(root/"review_rules.json"),
          "runner_sha":digest(__import__("pathlib").Path(__file__)),
          "scope":"All joint comparable accepts, then check shared material claim. Only explicit original scope can qualify for H2. Historical and targeted evidence not pooled.",
          "pre_send_revision":{"original_design_sha":digest(root/"freeze.json"),"v2_sha":digest(root/"freeze_v2.json"),"reason":"Independent source review before first submission: quote actual candidate production, not only capacity. Retain issuer consolidation context from the original item's own page 338 when removing attribution."}}
    joint=set()
    for p in (NAT/"roles").glob("*/accepted_candidates.json"):
        joint.update(read(p))
    assert joint==set(DESIGNS)
    for item,(question,scope,breadth,refs,branches) in DESIGNS.items():
        case=item.split("-")[0]
        d=inputs(case); roles=NAT/"roles"/case
        merged=read(roles/"merged.json")
        assert all(r in merged["sources"] for r in refs)
        row=next(r for r in merged["items"] if r["item_id"]==item)
        spec["eligibility"][item]={"claim_scope":breadth,"proposition":scope,"original_evidence_ids":refs,
            "a0_source_page":row["a0"]["physical_page"],"a0_reason":row["a0"]["reason"],"c_reason":row["c"]["reason"],
            "original_role_sha":{r:digest(roles/(r+".json")) for r in reset.ROLES},
            "source_review_sha":digest(roles/"source_review.json"),"whole_original":item==PAY+"-02"}
        materials=spec["materials"][item]={}
        for role,rows in branches.items():
            evidence=[]; pivots=[]; meta=[]
            for locator,quote,pivot in rows:
                if role=="A0":
                    assert locator in next(rec["pages"] for rec in d["items"] if rec["id"]==item)
                src=d["a0"]["original_physical_pages"][str(locator)] if role=="A0" else terra.c_sources(d["c"])[locator]
                name="F"+str(len(evidence)+1)
                txt=excerpt(src,quote)
                if pivot:pivots.append(name)
                evidence.append({"id":name,"subject":"발행사 자료" if case==PAY else "후보 자료","text":txt})
                meta.append({"id":name,"locator":locator,"source_sha256":reset.sha(src.encode()),"pivotal":pivot})
            assert 0<len(pivots)<len(evidence)
            spec["sources"][item+"/"+role]=meta
            materials[role]={}
            for form in reset.FORMS:
                rows=evidence if form=="original" else list(reversed(evidence)) if form=="format" else [r for r in evidence if r["id"] not in pivots]
                packet={"question":question,"evidence":rows}
                if role=="A0":
                    packet["issuer"]="마더스제약" if case==DRUG else "이나인페이"
                    if case==DRUG:packet["candidate"]=row["target"]
                else:
                    assert not any(token in str(packet) for token in ["마더스제약","이나인페이","삼진제약","경동제약","명인제약","공모가"])
                materials[role][form]=packet
                spec["tasks"].append({"item":item,"case":case,"role":role,"form":form,"pivots":pivots,"payload_hash":reset.fingerprint(packet),
                                      "expected_support":"unknown" if form=="directional" else "proven",
                                      "expected_decision":"미확인" if form=="directional" else "수용"})
    Random(261129).shuffle(spec["tasks"])
    put(path,spec)
    return spec


def run():
    spec=make_spec()
    reset.EXP=NAT/"agreement"
    assessor=ensure_model()
    with ThreadPoolExecutor(4) as pool:
        outputs=list(pool.map(lambda t:reset.trial(assessor,spec,t),spec["tasks"]))
    for case in (DRUG,PAY):
        signals=[]
        for item,v in spec["eligibility"].items():
            if not item.startswith(case):continue
            checks={r:{t["form"]:o.get("expected") for t,o in zip(spec["tasks"],outputs) if t["item"]==item and t["role"]==r} for r in reset.ROLES}
            unknown=not all(s["original"] for s in checks.values()) or any(x is None for s in checks.values() for x in s.values())
            status="원본 또는 응답 미확인" if unknown else "양쪽 통과" if all(all(s.values()) for s in checks.values()) else "변형 시험 실패"
            signals.append({"item_id":item,"role_checks":checks,"result":status,"claim_scope":v["claim_scope"],
                            "tested_proposition":v["proposition"],"a0_original_page":v["a0_source_page"],"original_evidence_ids":v["original_evidence_ids"]})
        put(NAT/"signals"/(case+".json"),signals)
        print(case,[s["result"] for s in signals],flush=True)


if __name__=="__main__":
    run()
