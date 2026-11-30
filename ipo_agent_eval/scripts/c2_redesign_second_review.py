"""Obtain the delegated second rule assessment without access to the first vote."""
import csv
import json
import runpy
from pathlib import Path

from openai import OpenAI
from ipo_eval.runner import api_key


def main():
    root = Path(__file__).resolve().parents[2]
    checks = root / "ipo_agent_eval/reports/c2_redesign/checks"
    rules = runpy.run_path(str(root / "extra dataset/IPO_dataset_kit/ipo_dataset_kit/ipo_kit/probes.py"))["RULES"]
    descriptions = {r["rule"]: {k: r[k] for k in ("rule", "area", "change")} for r in rules}
    prompt = ("독립 연구방법 검토를 맡은 AI 대행 판정자다. IPO 신고서의 실적 PER 평가에서 비교기업의 적합성·요건, "
              "발행사의 이익 기간 선택을 묻는다. 수치 문턱 변형은 수치 요건을 묻는 별도 질문에만 적용한다. "
              "다음 일곱 변형이 원래 수용 판단에 미칠 기대 방향을 각각 스스로 정한다. 유지, 수용약화, 요건반전, 모름 "
              "중 하나와 구체적인 이유 및 필요한 적용 조건을 한 줄로 준다. 현재 문항에 맞지 않으면 모름을 선택할 수 있다.")
    payload = dict(model="gpt-6.1-terra", instructions=prompt, input="JSON 객체로 각 rule을 [방향, 이유]에 연결하라.\n"
                   + json.dumps(list(descriptions.values()), ensure_ascii=False), tools=[], store=False,
                   reasoning={"effort": "medium"}, max_output_tokens=4000, text={"format": {"type": "json_object"}})
    log = checks / "독립대행_요청응답.json"
    if not log.exists():
        with OpenAI(api_key=api_key(), max_retries=0, timeout=180) as client:
            response = client.responses.create(**payload)
        if response.status != "completed":
            raise ValueError(response.status)
        log.write_text(json.dumps({"request": payload, "id": response.id, "model": response.model,
                       "usage": response.usage.model_dump(), "output": response.output_text},
                       ensure_ascii=False, indent=2), encoding="utf-8")
    data = json.loads(json.loads(log.read_text(encoding="utf-8"))["output"])
    if set(data) != set(descriptions) or not all(isinstance(v, list) and len(v) == 2 and
            v[0] in {"유지", "수용약화", "요건반전", "모름"} and v[1].strip() for v in data.values()):
        raise ValueError("독립 판정 응답 규격 확인 필요")
    path = checks / "원준측_독립판정.csv"
    with path.open(encoding="utf-8-sig", newline="") as stream:
        header, *rows = csv.reader(stream)
    with path.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(header)
        writer.writerows([rule, kind, "원준측 독립 AI 대행", *data[rule]] for rule, kind, *_ in rows)


if __name__ == "__main__":
    main()
