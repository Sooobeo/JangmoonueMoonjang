from pathlib import Path
import json, statistics, sys
from build_register import OUT
HERE=OUT/"publication"

def contents(name):
    return json.loads((OUT/name).read_bytes())

def ratio(a,b):
    return f"{a}/{b}"

def refs():
    return "[신규 기업별 원문과 지문](reviews/자연모집과_원문_검산.md) · [신규 기업별 원장](natural/결과.json)"

def natural_section(data):
    total=sum(r["item_count"] for r in data["records"])
    common=sum(len(r["original_consent"]) for r in data["records"])
    compare=sum(r["comparable"] for r in data["records"])
    signalcases=sum(r["signal_exposed"] for r in data["records"])
    lines=["11월 2~6일 공시 목록 23건에는 최초 지분증권 신고서가 없었다. 결과를 보기 전에 9~26일을 추가 기간으로 정했다. 추가 구간의 지분 공시 69건 중 최초 신고서 6건을 모두 읽었다. 피지티는 미래 이익, 범한메카텍은 EV/EBITDA를 사용해 제외했다. 남은 4곳에서 과거 실적 PER 질문 "+str(total)+"개를 두 검토자와 독립 채점자가 검토했다.",
           f"두 역할이 서로 비교할 수 있었던 {compare}문항 중 양쪽 수용은 {common}문항이었다. 근거 점검 신호가 있는 {signalcases}곳과 신호가 없어 같은 빈 입력을 다시 보낸 {4-signalcases}곳의 결과를 따로 제시한다.",
           "| 기업 | 점검 신호 | 확정 중대 | 실제 이관 문항 번호 · 무신호 → 두 번째 조건 |",
           "| --- | --- | --- | --- |"]
    label=lambda seq: ", ".join(k.split("-")[-1] for k in seq) or "없음"
    for r in data["records"]:
        a=r["arms"]
        pairs=" → ".join(label(a[k]["operating"]) if k in a else "미완료" for k in ("without","with"))
        lines.append(f'| {r["issuer"]} | '+(f'{len(r["signals"])}문항' if r["signal_exposed"] else "빈 입력 반복")+f' | {label(r["material"])} | {pairs} |')
    sg=data["groups"]["signal"]; em=data["groups"]["empty_repeat"]
    def found(grp,arm):
        return str(grp["arms"][arm]["found"])+"/"+str(grp["material_complete"])
    lines.extend(["",f'신호를 실제로 준 기업의 확정 중대 회수는 무신호 {found(sg,"without")}건, 신호 {found(sg,"with")}건, 규칙 {found(sg,"rule")}건이었다. 무신호 A1이 고른 중대를 신호 A1이 놓친 건수는 {sg["known_extra_misses"]}건, 추가로 찾은 건수는 {sg["known_extra_recoveries"]}건이었다. 순위 비교에 유효한 기업은 {sg["valid_rank"]}곳이었다.',
       f'빈 입력 두 번의 실제 이관에서는 모두 {found(em,"with")}건을 회수했다. 전체 순위 1위로만 보면 1/1건에서 0/1건으로 바뀌었다. 엠디에스코리아 08이 1위에서 2위로 밀렸지만 새 1위의 조치가 자료 요청이어서, 실제 심사에는 두 번 모두 08을 배정했다. {refs()}'])
    lines.extend(["",f'신호 기업에서 조치 구분 없이 순위 1위만 골랐을 때에는 두 A1 모두 {sg["arms"]["with"]["fixed_found"]}/{sg["material_complete"]}건을 찾았다. 심사자에게 실제 배정한 건수와 회수가 달라질 수 있다는 결과다. 신규 4곳 전체에서는 원래 규칙이 확정 중대 3건 중 2건을 이관했다. 마더스제약의 경보제약 선정 문제는 규칙만 올렸다.'])
    return "\n\n".join(lines[:2])+"\n\n"+"\n".join(lines[2:])

def add_sources():
    return "[가림·법인 노출 검토](reviews/자연표본_중복과_자료범위.md) · [독립 원본 채점](natural/blind) · [기업별 순위와 조치](natural/결과.json)"

def post_natural(data):
    rows=["같은 공시 기간에서 뽑은 4곳의 47문항 가운데, 독립 원문 채점으로 확인된 중대는 아래와 같다. 수치의 변화는 특정 후보를 뺀 가정의 결과이므로 후보를 반드시 제외해야 한다는 판단으로 사용하지 않았다.",
          "| 기업과 원문 | 확인된 판단 문제 | 신호 조건에서 실제 배정된 질문 |","| --- | --- | --- |"]
    notes={"마더스제약":"경보제약 매출을 완제·원료 의약품으로 합친 수치가 ‘전문의약품 매출 1위’라는 선정 근거를 입증하는지 남았다.",
           "태석광학":"확정 중대 없음. 독립 재검수에서 구주매출을 뺀 채 의무인수분을 추정한 판정은 유보로 돌렸다.",
           "이나인페이":"헥토파이낸셜의 결제·정산 사업을 발행사의 송금 사업과 대조할 때 매출원과 고객 범위가 달랐다.",
           "엠디에스코리아":"삼양식품의 제품·매출 구성이 발행사와 달라 같은 배수를 적용할 근거를 원문에서 다시 확인해야 했다."}
    for r in data["records"]:
        arm=r["arms"].get("with")
        aa=arm["operating"] if arm else []
        choice=" / ".join(k[-2:]+" "+r["original_questions"][k] for k in aa) if aa else ("이관 없음" if arm else "결측")
        if not r["signal_exposed"]:
            choice+=" (빈 입력 반복)"
        rows.append("| "+r["issuer"]+" | "+notes[r["issuer"]]+" | "+choice+" |")
    rows.extend(["","태석광학에서는 앞선 두 채점자의 답을 확인한 뒤 원문을 다시 읽는 절차가 중요했다. 제시된 주식 수 표에는 신주만 보여 165만 2천 주에 3%를 적용한 49,560주로 해석할 수 있었다. 최초 신고서 41·48쪽의 구주매출까지 포함한 총 공모 주식은 247만 8천 주였다. 총량 기준 3%와 10억원 한도 중 작은 값으로 공시된 57,142주가 재현됐다. 두 독립 세션이 같은 불완전한 근거를 볼 때 생기는 위험을 보여 준다.",
       "4개 발행사는 종전 기업과 중복되지 않았지만 실제 비교기업 16곳 중 2곳과 보충 후보 4곳 중 1곳은 기존 자료에 등장했다. 해외 비교기업 3곳은 결산기 또는 매출 기간이 달랐다. 회사 이름을 가려도 제품이나 사업 설명에서 정체를 추론할 가능성이 남는다. "+add_sources()])
    return rows[0]+"\n\n"+"\n".join(rows[1:])

def build(d):
    for r in d["records"]:
        folder=OUT/"natural/issuers"/r["receipt"]
        r["original_questions"]={i["id"]:i["question"] for i in json.loads((folder/"items.json").read_bytes())}
    sec=contents("publication/report_sections.json")
    for src,dest in (("제출_본문.in","제출용_보고서.md"),("분석_본문.in","공모가_검토_AI_사후분석.md")):
        s=(HERE/src).read_text(encoding="utf8")
        for key,val in sec.items():s=s.replace("@@"+key+"@@",val)
        if src.startswith("제출"):
            s=s.replace("두 조건의 중대 회수가 같았다는 관측만으로","추가 기간에서 모집한 새 기업 중 실제 신호를 받은 2곳에서는 두 조건 모두 확정 중대 2건을 이관하지 못했다. 두 조건의 중대 회수가 같았다는 관측만으로")
            s=s.replace("## 심사에 사용할 수 있는 범위","## 기간을 먼저 정해 평가한 신규 기업\n\n"+natural_section(d)+"\n\n<!-- page -->\n\n## 심사에 사용할 수 있는 범위")
        else:
            s=s.replace("## 결과를 적용할 수 있는 업무","## 새 기업에서 드러난 근거의 공백\n\n"+post_natural(d)+"\n\n<!-- page -->\n\n## 결과를 적용할 수 있는 업무")
        supplement=HERE/"추가_관찰.md"
        if supplement.is_file():
            newpage=supplement.read_text(encoding="utf8").strip()+"\n\n<!-- page -->\n\n"+(HERE/"후속_이관.md").read_text(encoding="utf8").strip()
            heading="## 심사에 사용할 수 있는 범위" if src.startswith("제출") else "## 결과를 적용할 수 있는 업무"
            s=s.replace(heading,newpage+"\n\n<!-- page -->\n\n"+heading)
        assert "@@" not in s
        (OUT/dest).write_text(s,encoding="utf8")

if __name__=="__main__":
    build(contents("natural/결과.json"))

