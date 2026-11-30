"""Source adjudication of the four live blind roles, prior to inspecting A1 or grades."""
from scripts.a1_triz_natural import NAT, audit_and_merge, inputs, put, read, terra

REVIEWS = {
 "20261110000330":{
  "01":("conditional","E4에는 연말일이 있고 E5·E6가 이익을 제시하나 1월 1일 시작일은 없다. C는 2025년말 이익이 연간 손익인지 확인을 전제로 잠정 제안했다."),
  "02":("insufficient","E5 지배지분 귀속이익과 E6 당기순이익 금액이 같음을 확인했다. C가 연결재무제표 종류와 범위를 확정하지 않고 UNKNOWN을 택했다."),
  "08":("verified","E19 전문의약품과 E21 바이오의약품 17.14%, E22 자사신약 10.03%를 확인했다. 제조·R&D와 CMO 비중을 구분한 검토유보다."),
  "09":("verified","E31 원료의약품 전문과 E32 반기 65,858/141,348백만원(46.6%)이 일치한다. 50% 초과를 뜻하지 않는다."),
  "10":("verified","E11·E13에서 전문의약품 92%와 H&B 8%, E12에서 특정 제품 매출을 확인했다. CMO 관련 추가 확인을 요청했다."),
  "11":("verified","E23·E25·E26의 정제·주사제 제품 매출, E1의 발행사 완제의약품 제조를 같은 제품군 근거로 확인했다. CMO 비중의 한계도 명시했다."),
  "12":("verified","E15의 제약 96%, 제품 매출 66%, 상품 매출 27% 및 E17의 사업·유통 구조가 설명과 맞는다. 매출 구성에서 잠정 적합을 판단했다."),
  "13":("verified","E7의 정신신경 전문의약품 생산·판매, E8의 원료합성부터 완제 생산, E9의 반기 의약품 판매 99%를 대조했다. CMO 비중은 별개다."),
  "14":("verified","E27의 약가 인하 관련 충당금, E28의 만성질환·항암, E29 품목표가 확인된다. 충당금 금액·반복 여부까지 단정하지 않았다.")},
 "20261112000748":{
  "01":("verified","E4와 E5의 시작일·말일, E6 이익을 맞추면 2025년 12개월과 2026년 9개월이 구별된다. C가 완료 연도를 택했다."),
  "02":("insufficient","E6의 당기순이익만으로 귀속 주체와 연결·별도 여부가 확인되지 않는다. C의 UNKNOWN에 해당한다."),
  "11":("verified","E14·E15의 브랜드·유통상 접점과 E16·E17의 스니커즈 매출 구조가 발행사 E1·E2의 안경 사업과 다르다는 근거를 확인했다."),
  "12":("verified","E22·E23의 렌즈·안경, E24와 E25의 전문가용 3,393백만 유로와 소비자 직접 판매 4,093백만 유로를 대조했다. C는 비교 판단을 유보했다."),
  "13":("verified","E7·E8의 안경과 보청기·매장·디지털망 및 E9의 해외 매출 39%가 제시되어 있다. 추가 자료를 요구한 검토유보다."),
  "14":("conditional","E10~E13의 일본·해외 안경 매출 합계 및 76.2/23.8%는 맞는다. C가 브랜드·제조 관여와 수익성 확인을 전제로 한 잠정 포함이라고 명시했다.")},
 "20261117000140":{
  "01":("verified","E4·E5는 2026년 3분기와 2025년, E6·E7은 해당 이익을 구별한다. C의 2025년 선택은 공개된 최신 연간 실적을 출발점으로 삼은 의견이다."),
  "02":("verified","E6의 지배기업 소유주지분과 E7의 연결당기순이익은 2025년에 19,586,095,421원으로 같다. C가 지배기업 귀속 이익을 명시적으로 선택했다."),
  "08":("verified","E11~E13의 전자결제와 O2O 매출 구성, E1·E2의 송금·월렛·선불카드를 대조했다. 송금 노출과 수익성은 유보했다."),
  "09":("verified","E14~E17의 가상계좌·펌뱅킹·간편결제와 E1·E2의 해외송금과의 접점과 직접 수익원 차이를 점검했다. 결론은 추가 확인이다.")},
 "20261117000221":{
  "01":("conditional","E4·E5의 연도 표기와 E6의 이익을 보고 2025년을 잠정 선택했다. 기준 기간의 적합성을 확정하지 않았다."),
  "02":("insufficient","E6은 당기순이익이다. 이 행에서 연결·별도·지배기업 귀속을 판단할 수 없어 UNKNOWN이다."),
  "08":("verified","E7과 E8에서 해외 판매·물류 법인, 면사업과 용역을 확인했다. E9·E10만으로 전체 수출 비중을 추정하지 않았다."),
  "09":("verified","E14·E16·E17에서 면류·스낵 매출 구성과 해외 진출을 확인했다. 발행사 E1·E2의 직접 생산 샐러드·간편식과 비교했다."),
  "10":("verified","E18·E20·E21의 어묵과 반찬·국탕용 제품, 제품·상품 합산 표가 C의 유보 사유를 지지한다.")}}


def run():
    for case,review in REVIEWS.items():
        d=inputs(case); roles=NAT/"roles"/case
        raw=read(roles/"C.json")["answer"]
        responses={case+"-01":raw["methods"]["period"],case+"-02":raw["methods"]["attribution"]}
        for v in raw["candidates"]:
            link=d["c_private"]["links"][v["candidate_id"]]
            if link.get("item_id"):
                responses[link["item_id"]]=v
        src=terra.c_sources(d["c"])
        records={case+"-"+n:{"status":s,"reason":r} for n,(s,r) in review.items()}
        assert records.keys()==responses.keys()
        assert all(set(v["evidence_ids"])<=set(src) for v in responses.values())
        put(roles/"source_review.json",records)
        ids=audit_and_merge(case)
        print(case,ids)
        if not ids:
            put(NAT/"signals"/(case+".json"),[])


if __name__=="__main__":
    run()
