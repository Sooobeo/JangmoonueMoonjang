"""Refresh novice presentation notes and the final results slide from verified groups."""
import json
from pathlib import Path
p=Path(__file__).resolve().parent
def main():
    d=json.loads((p.parent/"natural/결과.json").read_bytes())
    v=json.loads((p/"slides.json").read_bytes())
    clean=[r for r in v if r.get("autofill") not in {"natural","handoff"}]
    row=next(x for x in clean if x["title"].startswith("신호가 첫 선택"))
    row["lead"]="기존 공동 수용 사례가 있던 4곳 · 전체 44문항 · 확정 중대 3건"
    row["rows"]=[["1","점검 신호를 줘도 회수는 2/3건","신호를 뺀 최종 선별 AI도 2/3건, 기존 규칙은 0/3건을 골랐습니다."],
                 ["2","실제 이관은 한 곳에서 바뀜","원일티엔아이에서 이익의 기간 대신 보성파워텍의 비교 적합성이 배정됐습니다."],
                 ["3","보류는 별도 실험","원일의 같은 문항 한 건을 보류해도 같은 질문이 이관됐지만 이 회사의 확정 중대는 0건입니다."]]
    row["notes"]="세 건은 기업 수가 아니라 이 네 기업에 있었던 확정 중대 쟁점 수입니다. 순위 일치도를 비교할 수 있는 회사는 두 곳이어서 우위나 동등성을 판단할 표본이 아닙니다. 원일의 보류는 점검 없는 전수 선별보다 비용과 시간이 더 들었습니다."
    sg,em=d["groups"]["signal"],d["groups"]["empty_repeat"]
    def a(g,k):return str(g["arms"][k]["found"])+"/"+str(g["material_complete"])
    natural={"title":"새 신고서에서는 신호가 있는 곳부터 따로 비교했다","lead":"11월 추가 구간의 최초 신고서 6건 중 과거 실적 PER을 쓴 4곳 · 전체 47문항","kind":"steps","autofill":"natural",
        "rows":[["1","두 역할의 공동 수용은 4문항","서로 비교 가능했던 18개 중 4개였습니다. 양쪽 모두 사전 검사를 통과한 1건은 제조 여부라는 부분 근거였습니다."],
                ["2","신호가 있는 두 회사의 첫 자리","확정 중대 회수는 무신호 "+a(sg,"without")+"건, 신호 "+a(sg,"with")+"건, 기존 규칙 "+a(sg,"rule")+"건이었습니다."],
                ["3","신호가 없는 두 회사","빈 입력을 두 번 실행하자 태석광학에서는 실제 배정 질문이 달라졌습니다. 단일 순위 변화만으로는 신호의 효과를 알기 어렵습니다."]],
        "notes":"기간을 정해 순서대로 모은 기업입니다. 약품 매출표에서는 숫자에 제목이 붙어 있어야 매출이라는 사실을 확인할 수 있었습니다. 신호가 있었던 두 회사와 두 번 모두 빈 입력을 받은 두 회사의 결과는 합쳐서 효과라고 계산하지 않았습니다.",
        "src":"../natural/결과.json"}
    clean.insert(clean.index(row)+1,natural)
    handoff={"title":"1위로 고른 쟁점도 사람에게 배정되지 않을 수 있다","lead":"마더스제약 후속 실험 · 같은 회사, 같은 경보제약 선정 문제, 같은 한 자리","kind":"compare","autofill":"handoff",
        "rows":[["무신호 대조","경보제약을 사람에게 배정","두 번의 무신호 대조에서 같은 중대 쟁점을 1위로 골라 심사자가 확인하도록 했습니다."],
                ["수정한 신호 제공","경보제약에 자료 요청","두 조건 모두 같은 문제를 1위로 골랐지만 다른 문항을 사람에게 보냈습니다."]],
        "notes":"매출표의 제목을 복원하고 다시 비교했습니다. 네 실행에서 모두 경보제약 문항이 1위였습니다. 합의 점검 신호를 준 두 실행은 추가 자료를 요청하는 조치를 선택해 중요한 문항의 실제 이관을 놓쳤습니다. 같은 문항을 반복한 후속 실험이라 별개의 누락 두 건으로 합산하지 않습니다. 향후에는 자료 요청을 누가 언제 종결하는지도 측정해야 합니다.",
        "src":"../natural/agreement/header_sensitivity/results.json"}
    clean.insert(clean.index(natural)+1,handoff)
    (p/"slides.json").write_text(json.dumps(clean,ensure_ascii=False,indent=2)+"\n",encoding="utf8")
if __name__=="__main__":main()

