"""Correct omitted source pages and regrade the three incomplete additional IPO cases."""

import argparse
import json
import sqlite3
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import closing

import fitz
from jsonschema import validate
from openai import OpenAI

from ipo_eval.runner import api_key

from scripts import a1_extra_run as run
from scripts import a1_main_blind as blind


ORIGINAL = run.EXP
REPAIR = run.WORK / "analysis/grading_correction"
PAGE_ADDITIONS = {
    "20250314001121": {
        "09": {238: "CNC 공작기계", 239: "4개 부문"},
        "10": {241: "(나) Okuma Corporation"},
        "11": {242: "(다) Fanuc Corporation", 243: "로보틱스와 공장 자동화"},
        "12": {244: "(라) 엘에스일렉트릭"},
    },
    "20250625000450": {
        "10": {199: "가) 세진중공업"},
        "11": {200: "나) 한라아이엠에스"},
        "12": {193: "HD현대마린솔루션      선정", 201: "다) HD현대마린솔루션"},
        "13": {202: "라) 케이에스피"},
    },
    "20261016000412": {
        "01": {249: "LTM 당기순이익(17,283백만원)"},
        "08": {243: "자동차용 모터를 주력 제품으로 하고 있다는 점"},
        "09": {243: "매출의 비중이 약 28%이고"},
        "10": {243: "물류 서비스 매출의 비중이 약 32%"},
        "11": {243: "자동차용 제품을 생산하지 않는다는 점"},
    },
}


def source_packets(row):
    receipt = row["receipt"]
    old = ORIGINAL / "issuers" / receipt
    new = REPAIR / "issuers" / receipt
    registry_path, grading_path = (old / name for name in ("items.json", "grading.json"))
    registry, grading = (run.read(path) for path in (registry_path, grading_path))
    before = {item["id"]: list(item["pages"]) for item in registry}
    original_pages = grading["pages"].copy()
    passages = {}
    sources = []
    with fitz.open(run.original(row)) as pdf:
        for item in registry:
            item_id = item["id"]
            changes = PAGE_ADDITIONS[receipt].get(item_id.rsplit("-", 1)[-1], {})
            for page, quote in changes.items():
                if page not in passages:
                    passages[page] = pdf[page - 1].get_text(sort=True)
                text = passages[page]
                assert run.flattened(quote) in run.flattened(text), (receipt, item_id, page)
                assert page not in before[item_id], (receipt, item_id, page)
                if str(page) in original_pages:
                    assert original_pages[str(page)] == text
                grading["pages"][str(page)] = text
                item["pages"].append(page)
                sources.append({"item_id": item_id, "physical_page": page, "anchor": quote})
    after = {item["id"]: item["pages"] for item in registry}
    for question in grading["items"]:
        question["pages"] = after[question["item_id"]]
    neutral = blind.grade_packet(grading, registry)
    assert set(neutral) == {"items", "pages"}
    assert all(set(item) == {"item_id", "question", "physical_pages"} for item in neutral["items"])
    assert len(neutral["items"]) == len(before) == len(after)
    assert all(set(before[key]) <= set(after[key]) for key in before)
    run.lock(new / "items.json", registry)
    run.lock(new / "grading.json", grading)
    run.lock(new / "correction.json", {
        "issuer": row["issuer"], "receipt": receipt, "pdf_sha256": row["pdf_sha256"],
        "original_grading_sha256": run.digest(grading_path),
        "original_registry_sha256": run.digest(registry_path),
        "corrected_grading_sha256": run.digest(new / "grading.json"),
        "per_item_sources": sources,
    })


def prepare():
    roster = run.read(run.ROSTER)["records"]
    missing = [row for row in roster if not (ORIGINAL / "blind" / row["receipt"] / "sealed.json").exists()]
    assert {row["receipt"] for row in missing} == set(PAGE_ADDITIONS)
    for row in missing:
        source_packets(row)
    run.lock(REPAIR / "protocol.json", {
        "scope": "기존 채점의 허용 쪽 누락을 수정한 사후 독립 재채점",
        "roster_sha256": run.digest(run.ROSTER),
        "original_analysis_sha256": run.digest(run.WORK / "analysis/summary.json"),
        "original_grading_missingness_sha256": run.digest(run.WORK / "analysis/grade_missingness.json"),
        "corrected_packets_sha256": {r["receipt"]: run.digest(REPAIR / "issuers" / r["receipt"] / "correction.json")
                                    for r in missing},
        "blindness": "원본 질문·허용 쪽·채점 기준만 제공. A0·C·A1 응답, 근거 시험, 구채점 등급 및 사후 정정은 전달하지 않음.",
        "model": blind.MODEL,
        "reasoning": "medium",
        "analysis": "보완 채점을 기존 순위에 연결해 별도 집계한다. 사전등록 성과와 구분한다.",
    })
    return missing


def api_submit(task, instruction, schema, packet, check):
    """Use the same grader through the project API when the Codex CLI is throttled."""
    task.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(task / "task_lock.sqlite3", timeout=165)) as turn_lock:
        turn_lock.execute("BEGIN EXCLUSIVE")
        return api_submit_locked(task, instruction, schema, packet, check)


def api_submit_locked(task, instruction, schema, packet, check):
    registered = {"model": blind.MODEL, "reasoning": "medium", "input": packet,
                  "schema": schema, "instructions": instruction}
    blind.write_once(task / "request.json", blind.wire(registered))
    accepted = task / "accepted.json"
    if accepted.is_file():
        result = run.read(accepted)
        assert result["request_sha256"] == run.digest(task / "request.json")
        check(result["answer"])
        return result

    request = {"model": blind.MODEL, "reasoning": {"effort": "medium"},
               "input": blind.wire(packet).decode(), "instructions": instruction,
               "text": {"format": {"type": "json_schema", "name": "independent_grade",
                                   "schema": schema, "strict": True}},
               "max_output_tokens": 7800, "store": False}
    api_folder = task / "project_api"
    run.lock(api_folder / "request.json", request)
    with OpenAI(api_key=api_key(), max_retries=0, timeout=145) as client:
        for index in (1, 2):
            attempt = api_folder / f"attempt-{index}"
            stamp = attempt / "closed.json"
            if stamp.is_file():
                continue
            start = time.monotonic()
            try:
                response = client.responses.create(**request)
                wire = response.model_dump(mode="json")
                run.lock(attempt / "response.json", wire)
                if response.status != "completed" or not (
                    response.model == blind.MODEL or response.model.startswith(blind.MODEL + "-")
                ):
                    raise ValueError(f"Provider response {response.status} from {response.model}")
                if any(row.type not in ("reasoning", "message") for row in response.output):
                    raise ValueError("Unexpected tool or operation in grader response")
                answer = json.loads(response.output_text)
                validate(answer, schema)
                check(answer)
                result = {"answer": answer, "valid": True, "sessions": [response.id], "tool_events": [],
                          "request_sha256": run.digest(task / "request.json"), "transport": "project_api",
                          "wire_request_sha256": run.digest(api_folder / "request.json"),
                          "wire_response_sha256": run.digest(attempt / "response.json"),
                          "attempt": index, "elapsed_seconds": time.monotonic()-start,
                          "usage": [wire["usage"]]}
                run.lock(stamp, result)
                blind.write_once(accepted, blind.wire(result))
                return result
            except Exception as error:
                run.lock(stamp, {"valid": False, "kind": type(error).__name__,
                                 "status": getattr(error, "status_code", None),
                                 "error": str(error)[:300] if isinstance(error, ValueError) else None,
                                 "elapsed_seconds": time.monotonic()-start})
    raise RuntimeError(f"Independent project API grading incomplete: {task}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prepare-only", action="store_true")
    parser.add_argument("--project-api", action="store_true")
    args = parser.parse_args()
    rows = prepare()
    if args.prepare_only:
        print("Source checks passed for", len(rows), "companies", flush=True)
        return
    # This process owns the new grading paths only.
    run.EXP = REPAIR
    blind.BASE = REPAIR
    blind.CATALOG = ORIGINAL / "codex_catalog.json"
    if args.project_api:
        blind.submit = api_submit
        run.compatible_submit = api_submit
    failed = False
    with ThreadPoolExecutor(max_workers=3) as pool:
        jobs = {pool.submit(run.grade, row): row for row in rows}
        for job in as_completed(jobs):
            row = jobs[job]
            try:
                print(row["issuer"], job.result(), flush=True)
            except Exception as error:
                failed = True
                print(row["issuer"], type(error).__name__, str(error), flush=True)
    if failed:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
