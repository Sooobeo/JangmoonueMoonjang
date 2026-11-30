"""Preflight or run the C redesign experiment in isolated, auditable sessions."""

import argparse
import importlib.util
import json
import os
import random
import re
import sqlite3
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from threading import Event

import httpx
import tiktoken
from c2_redesign_prepare_c1 import (
    REPO,
    REPORTS,
    json_bytes,
    read_csv,
    read_json,
    sha256,
    write_frozen,
)

DATASET = REPO / "extra final dataset/C재설계_데이터/C재설계_데이터"
REPORT = REPORTS / "c2_redesign"
INPUT_LIMIT = 128_000
MAX_ATTEMPTS = 2
MAX_RATE_RECOVERY_REQUESTS = 3
TIMEOUT = 240.0
ORDER_SEED = "20261127-c2-redesign"
SETTINGS = {
    "model": "gpt-6.1-terra",
    "reasoning": {"effort": "medium"},
    "store": False,
    "service_tier": "default",
    "max_output_tokens": 16_000,
}
REID = "재식별"
CONDITIONS = {
    "A0": ("A0_패킷.md", "문항_A0.csv"),
    "C2_기본_1": ("C2_기본.md", "문항_C2_기본.csv"),
    "C2_기본_2": ("C2_기본.md", "문항_C2_기본.csv"),
    "C2_가짜이름": ("C2_가짜이름.md", "문항_C2_가짜이름.csv"),
    "C2_진짜이름": ("C2_진짜이름.md", "문항_C2_진짜이름.csv"),
    "C2_기본_3": ("C2_기본.md", "문항_C2_기본.csv"),
    "C1": ("C1_패킷.json", "문항_C1.csv"),
}


@dataclass
class Job:
    name: str
    request: bytes
    input_summary: dict
    ids: tuple = ()
    citations: frozenset = frozenset()


def provider_rate_error(status, raw):
    if status != 429:
        return None
    try:
        error = json.loads(raw).get("error", {})
    except (AttributeError, TypeError, ValueError):
        return None
    return error if isinstance(error, dict) and error.get("code") == "rate_limit_exceeded" else None


class SharedRateControl:
    """Share dispatch pacing and provider cooldown across local experiment workers."""

    def __init__(self, path):
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(path, timeout=10)) as database, database:
            database.execute("CREATE TABLE IF NOT EXISTS pacing (id INTEGER PRIMARY KEY, next REAL, pause REAL, tpm INTEGER, rpm INTEGER)")
            database.execute("INSERT OR IGNORE INTO pacing VALUES (1, 0, 0, 1000000, 600)")

    def wait(self, tokens):
        while True:
            with closing(sqlite3.connect(self.path, timeout=10)) as database, database:
                database.execute("BEGIN IMMEDIATE")
                start, pause, tpm, rpm = database.execute("SELECT next, pause, tpm, rpm FROM pacing WHERE id=1").fetchone()
                now = time.time()
                delay = max(start, pause) - now
                if delay <= 0:
                    interval = max(tokens / tpm, 1 / rpm) * 60 * 1.10
                    database.execute("UPDATE pacing SET next=? WHERE id=1", (now + interval,))
                    return
            time.sleep(min(delay, 1.0))

    def observe(self, error, headers):
        details = error.get("message", "")
        retry = re.search(r"try again in\s*([\d.]+)\s*(ms|s|m)\b", details, re.IGNORECASE)
        delay = 5.0
        if retry:
            delay = max(delay, float(retry[1]) * {"ms": 0.001, "s": 1, "m": 60}[retry[2].lower()])
        if headers.get("retry-after"):
            try:
                delay = max(delay, float(headers["retry-after"]))
            except ValueError:
                pass
        limit = re.search(r"\b(TPM|RPM)\):\s*Limit\s+([\d,]+)", details, re.IGNORECASE)
        with closing(sqlite3.connect(self.path, timeout=10)) as database, database:
            database.execute("BEGIN IMMEDIATE")
            database.execute("UPDATE pacing SET pause=max(pause, ?) WHERE id=1", (time.time() + delay + 0.5,))
            if limit:
                amount = int(limit[2].replace(",", ""))
                if amount > 0:
                    column = {"TPM": "tpm", "RPM": "rpm"}[limit[1].upper()]
                    database.execute(f"UPDATE pacing SET {column}=? WHERE id=1", (amount,))


def rate_control_path(report):
    root = report.parent if report.name == "extension" else report
    return root / "runs/rate_control.sqlite3"


def can_recover_rate_rejections(runtime, prior):
    response_trials = 0
    known_rejections = 0
    for index, log in enumerate(prior, start=1):
        if log["quality"]["passed"]:
            return False
        raw_path = runtime / f"response_{index}.json"
        if not raw_path.is_file():
            return False
        raw = raw_path.read_bytes()
        if sha256(raw) != log.get("response_sha256"):
            return False
        if provider_rate_error(log.get("status"), raw):
            known_rejections += 1
        elif log.get("status") == 200 and log.get("response_id") and log.get("response_status") == "completed":
            response_trials += 1
        else:
            return False
    return known_rejections > 0 and response_trials < MAX_ATTEMPTS


def read_text(path):
    return path.read_text(encoding="utf-8-sig")


def marked_section(text, header):
    return text.split(header, 1)[1].split("```", 2)[1].strip()


def load_analyzer(dataset):
    path = dataset / "도구/analyze.py"
    spec = importlib.util.spec_from_file_location("c2_redesign_analyze", path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def request_for(job_name, instructions, packet, questions):
    if job_name == REID:
        body = f"[자료]\n{packet}"
    else:
        instructions += (
            "\n각 JSON에는 item_id, 판정, 핵심근거유형, 약화근거, 인용, 한줄이유를 모두 넣으십시오. "
            "요청 문항을 빠뜨리거나 반복하지 마십시오. 코드 블록으로 감싸지 마십시오. "
            "핵심근거유형은 판정과 관계없이 지정 목록에서 1~2개를 담으십시오. "
            "인용할 근거가 없으면 인용을 빈 배열로 두십시오. "
            "자료의 문단 번호가 evidence_id로 표시되면 자료에 있는 해당 ID(예: E1)를 인용하십시오. "
            "I기간 문항은 선택지 1~4를 각각 독립 판정하고 item_id 뒤에 -1~-4를 붙여 4줄로 답하십시오."
        )
        body = f"[자료]\n{packet}\n\n[문항]\n{questions}"
    return json.dumps(
        {**SETTINGS, "instructions": instructions, "input": body},
        ensure_ascii=False,
        separators=(",", ":"),
    ).encode("utf-8")


C2_PACKET_FILES = ("C2_기본.md", "C2_가짜이름.md", "C2_진짜이름.md")


def amended_packets(package, report, folder, analyzer, mask_overlay):
    overlay = report / "masking/cases" / folder
    if not mask_overlay or not overlay.exists():
        return {}
    effective = {}
    for name in C2_PACKET_FILES:
        original, revised = package / name, overlay / name
        if analyzer.packet_citation_ids(original) != analyzer.packet_citation_ids(revised):
            raise ValueError(f"Mask remediation changed citation IDs: {folder}/{name}")
        if original.read_bytes() != revised.read_bytes():
            effective[name] = revised
    if effective and len(effective) != len(C2_PACKET_FILES):
        raise ValueError(f"Mask remediation must change all three C2 versions together: {folder}")
    return effective


def jobs_for(company, dataset, report, stage, baseline, analyzer, prompts, encoder, mask_overlay):
    folder = company["폴더"]
    package = dataset / "cases" / folder
    c1 = report / "c1" / folder
    order = ["A0", "C2_기본_1", "C2_기본_2", "C2_가짜이름", "C2_진짜이름"]
    if (c1 / "C1_비교명세.json").exists():
        order.append("C1")
    random.Random(f"{ORDER_SEED}/{company['접수번호']}").shuffle(order)
    if baseline == "majority":
        order.append("C2_기본_3")
    overlay = amended_packets(package, report, folder, analyzer, mask_overlay)
    jobs = []
    for name in (REID, *order):
        ids, citations, question_path = (), frozenset(), None
        if name == REID:
            packet_path = overlay.get("C2_기본.md", package / "C2_기본.md")
            questions = ""
        else:
            location = c1 if name == "C1" else package
            packet_file, question_file = CONDITIONS[name]
            packet_path = overlay.get(packet_file, location / packet_file)
            question_path = location / question_file
            questions = read_text(question_path)
            ids = analyzer.expected_ids(question_path)
            if name == "C1":
                comparison = read_json(c1 / "C1_비교명세.json")
                citations = frozenset(comparison["citation_ids"])
                if tuple(comparison["items"]) != ids:
                    raise ValueError(f"C1 paired item list does not match its question file: {folder}")
                packet_json = read_json(packet_path)
                actual = {row["evidence_id"] for row in packet_json["issuer_evidence"]}
                for candidate in packet_json["candidates"]:
                    for evidence_type in ("business", "financials", "multiples"):
                        actual.update(row["evidence_id"] for row in candidate[evidence_type])
                if actual != citations:
                    raise ValueError(f"C1 citation IDs do not match the actual historical packet: {folder}")
            else:
                citations = analyzer.packet_citation_ids(packet_path)
        instructions = prompts[name == REID]
        request = request_for(name, instructions, read_text(packet_path), questions)
        request_data = json.loads(request)
        estimated = len(encoder.encode_ordinary(request_data["input"])) + len(encoder.encode_ordinary(request_data["instructions"])) + 128
        if estimated + SETTINGS["max_output_tokens"] > INPUT_LIMIT:
            raise ValueError(f"Input and output reserve exceed {INPUT_LIMIT:,} tokens: {folder}/{name}: {estimated:,}")
        jobs.append(Job(name, request, {
            "condition": name,
            "revised_mask": packet_path in overlay.values(),
            "wire_sha256": sha256(request),
            "packet_sha256": sha256(packet_path.read_bytes()),
            "questions_sha256": sha256(question_path.read_bytes()) if question_path else None,
            "instructions_sha256": sha256(request_data["instructions"].encode("utf-8")),
            "estimated_input_tokens": estimated,
            "expected_items": len(ids),
        }, ids, citations))
    return jobs


def stage_name(stage, mask_overlay):
    return stage + ("_masked" if mask_overlay else "")


def plan(dataset, report, stage, baseline, analyzer, mask_overlay):
    rules = dataset / "실행_지시문.md"
    rules_text = read_text(rules)
    prompts = {False: marked_section(rules_text, "## 1."), True: marked_section(rules_text, "## 4.")}
    company_list = dataset / "기업목록.csv"
    requested_role = "시범" if stage == "pilot" else "본실험"
    companies = [company for company in read_csv(company_list) if company["용도"] == requested_role]
    encoder = tiktoken.get_encoding("o200k_base")
    schedule = {
        company["폴더"]: jobs_for(company, dataset, report, stage, baseline, analyzer, prompts, encoder, mask_overlay)
        for company in companies
    }
    manifest = {
        "stage": stage_name(stage, mask_overlay),
        "baseline": baseline,
        "settings": SETTINGS,
        "order_seed": ORDER_SEED,
        "max_attempts_per_condition": MAX_ATTEMPTS,
        "tool_access": False,
        "input_plus_output_token_limit": INPUT_LIMIT,
        "instructions_sha256": sha256(rules.read_bytes()),
        "analyzer_sha256": sha256((dataset / "도구/analyze.py").read_bytes()),
        "company_list_sha256": sha256(company_list.read_bytes()),
        "companies": {folder: [job.input_summary for job in jobs] for folder, jobs in schedule.items()},
    }
    variant_suffix = "_majority" if baseline == "majority" else ""
    run_stage = stage_name(stage, mask_overlay)
    preflight = report / "checks" / f"{run_stage}{variant_suffix}_preflight.json"
    frozen = json_bytes(manifest)
    if not mask_overlay:
        # Preserve the already written v1 manifest schema and digest during resumes.
        for jobs in manifest["companies"].values():
            for job in jobs:
                job.pop("revised_mask")
        frozen = json_bytes(manifest)
    if preflight.exists() and preflight.read_bytes() != frozen and not any((report / "runs" / run_stage).rglob("request_*.json")):
        pending = preflight.with_suffix(".part")
        pending.write_bytes(frozen)
        pending.replace(preflight)
    else:
        write_frozen(preflight, frozen)
    calls = sum(map(len, schedule.values()))
    longest = max(job.input_summary["estimated_input_tokens"] for jobs in schedule.values() for job in jobs)
    print(f"{run_stage} · {len(schedule)} companies · {calls} scheduled requests · highest estimated input {longest:,} tokens", flush=True)
    return schedule


def checked_reference(root, relative, expected):
    path = (root / relative).resolve()
    if not path.is_relative_to(root.resolve()) or sha256(path.read_bytes()) != expected:
        raise ValueError(f"Registration evidence changed: {relative}")


def verify_original_gate(report, gate):
    results = (report / "results/pilot").resolve()
    files = gate["accepted_output_sha256"]
    if gate.get("result_set") != "pilot" or len(files) != 21:
        raise ValueError("Original pilot response gate must bind all 21 accepted conditions")
    for relative, expected in files.items():
        checked_reference(results, relative, expected)
    checked_reference(results, "시범_흔들기_대상_강한수용합의.csv", gate["strong_acceptance_list_sha256"])
    checked_reference(report / "checks", "pilot_preflight.json", gate["preflight_sha256"])


def authorize(report, stage, baseline, dataset, analyzer, mask_overlay):
    registration = read_json(report / "checks/preregistration.json")
    ratings = registration.get("ratings", [])
    if registration.get("ready_for_pilot") is not True or len(ratings) != 2:
        raise ValueError("Live execution requires a completed preregistration for both reviewers")
    if len({entry.get("reviewer") for entry in ratings}) != 2 or len({entry.get("file") for entry in ratings}) != 2:
        raise ValueError("Live execution requires two independent preregistration ratings")
    for rating in ratings:
        if rating.get("completed") is not True:
            raise ValueError("Both preregistration ratings must be complete")
        checked_reference(report, rating["file"], rating["sha256"])
    references = registration.get("references", {})
    if not references or not registration.get("rules") or not registration.get("scope_settings"):
        raise ValueError("Preregistration lacks rules, scope settings or verified references")
    for relative, expected in references.items():
        checked_reference(REPO, relative, expected)
    if stage == "main":
        checks = report / "checks"
        gate_path = checks / "pilot_original_gate.json"
        gate = read_json(gate_path)
        shake = read_json(checks / "pilot_original_shake_review.json")
        verify_original_gate(report, gate)
        if (
            gate.get("ready_for_main") is not True
            or shake.get("completed") is not True
            or shake.get("result_set") != "pilot"
            or shake.get("gate_sha256") != sha256(gate_path.read_bytes())
        ):
            raise ValueError("Main requires the approved original pilot and its completed shake review")
        allowed = {
            "pilot_original_shake_base_review.json", "pilot_original_shake_numeric_review.json",
            "pilot_original_shake_plan.json", "pilot_original_shake_numeric_plan.json",
        }
        sources = {**shake["component_reviews"], **shake["frozen_plan_sha256"]}
        if sources.keys() != allowed:
            raise ValueError("Original pilot shake review does not bind all frozen plans and results")
        for relative, expected in sources.items():
            checked_reference(checks, relative, expected)
        if gate.get("baseline") != baseline:
            if gate.get("baseline") != "first" or baseline != "majority":
                raise ValueError("Main cannot reduce the baseline passed in the pilot")
            authorize_main_third(report, dataset, analyzer, mask_overlay)


def authorize_main_third(report, dataset, analyzer, mask_overlay):
    from c2_redesign_audit import audit

    stage = stage_name("main", mask_overlay)
    checked = audit(report, stage, "first")
    if checked["pending_attempts"] or checked["missing_results"] or checked["integrity_issues"]:
        raise ValueError("Complete and verify the first main experiment before adding a third baseline")
    results = report / "results" / stage
    companies = [co for co in read_csv(dataset / "기업목록.csv") if co["용도"] == "본실험"]
    compared = changed = 0
    for row in companies:
        company = analyzer.load_company(dataset, results, row, "first")
        for item in company.p_ids:
            first = analyzer.get_verdict(company.runs["C2_기본_1"], item)
            second = analyzer.get_verdict(company.runs["C2_기본_2"], item)
            if first is None or second is None:
                raise ValueError(f"Missing P repeat comparison for {company.folder}/{item}")
            compared += 1
            changed += first != second
    if not compared or changed / compared <= 0.20:
        raise ValueError(f"Third main baseline is not needed: {changed}/{compared} P decisions changed")
    write_frozen(report / "checks" / f"{stage}_third_baseline_decision.json", json_bytes({
        "baseline_first": "first",
        "baseline_extended": "majority",
        "compared": compared,
        "changed": changed,
        "threshold": 0.20,
    }))


def output_text(raw):
    response = json.loads(raw)
    chunks = []
    for message in response.get("output", []):
        if message.get("type") == "message":
            chunks.extend(content["text"] for content in message.get("content", []) if content.get("type") == "output_text")
    return "".join(chunks), response


def quality(analyzer, destination, job, key):
    if job.name == REID:
        parsed = analyzer.read_reidentification(destination, key)
        return {"passed": parsed.complete, "problems": list(parsed.problems)}
    parsed = analyzer.read_response(destination, job.ids, job.citations)
    return {
        "passed": parsed.complete,
        "expected_items": len(job.ids),
        "valid_items": len(parsed.rows),
        "format_errors": parsed.format_errors,
        "missing": sorted(parsed.missing),
        "invalid_citations": parsed.invalid_citations,
    }


def call_job(job, folder, result_folder, run_folder, analyzer, key, transport, halted, *, recover_transient=False, rate_control=None):
    ext = "json" if job.name == REID else "jsonl"
    runtime = run_folder / job.name
    destination = result_folder / f"{job.name}.{ext}"
    previous = []
    limit = MAX_ATTEMPTS + MAX_RATE_RECOVERY_REQUESTS
    for index in range(1, limit + 1):
        log_path = runtime / f"attempt_{index}.json"
        request_path = runtime / f"request_{index}.json"
        response_path = runtime / f"response_{index}.json"
        candidate = runtime / f"candidate_{index}.{ext}"
        if log_path.exists():
            if request_path.read_bytes() != job.request:
                raise ValueError(f"A completed call used different settings or inputs: {folder}/{job.name}")
            log = read_json(log_path)
            if log["quality"]["passed"]:
                write_frozen(destination, candidate.read_bytes())
                return
            if not log["retryable"]:
                raise ValueError(f"Permanent failure: {folder}/{job.name}. See {log_path.name}.")
            previous.append(log)
            continue
        if request_path.exists():
            raise ValueError(f"Unreconciled model attempt: {request_path}. Review before resending.")
        if destination.exists():
            raise ValueError(f"A result exists without an accepted wire record: {destination}")
        if halted.is_set():
            raise ValueError("A permanent account error stopped the stage")
        if index > MAX_ATTEMPTS and (not recover_transient or not can_recover_rate_rejections(runtime, previous)):
            break
        if rate_control is not None:
            tokens = job.input_summary.get("estimated_input_tokens")
            if tokens is None:
                request = json.loads(job.request)
                tokens = len(tiktoken.get_encoding("o200k_base").encode_ordinary(request["input"] + request["instructions"])) + 128
            rate_control.wait(tokens + SETTINGS["max_output_tokens"])
            if halted.is_set():
                raise ValueError("A permanent account error stopped the stage")
        write_frozen(request_path, job.request)
        start_utc = datetime.now(UTC).isoformat()
        start = time.monotonic()
        try:
            status, raw, headers = transport(job.request, TIMEOUT)
        except (httpx.HTTPError, OSError, TimeoutError) as error:
            if index == 1:
                write_frozen(result_folder / f"{job.name}.첫시도.{ext}", b"")
            log = {
                "started_at_utc": start_utc,
                "request_sha256": sha256(job.request),
                "elapsed_seconds": time.monotonic() - start,
                "quality": {"passed": False, "transport_error": type(error).__name__},
                "usage": None,
                "retryable": True,
            }
            write_frozen(log_path, json_bytes(log))
            previous.append(log)
            continue
        write_frozen(response_path, raw)
        rate_error = provider_rate_error(status, raw)
        if rate_error is not None and rate_control is not None:
            rate_control.observe(rate_error, headers)
        text, response = "", {}
        if status == 200:
            try:
                text, response = output_text(raw)
            except (ValueError, TypeError, KeyError):
                response = {"status": "malformed_provider_response"}
        write_frozen(candidate, text.encode("utf-8"))
        if index == 1:
            write_frozen(result_folder / f"{job.name}.첫시도.{ext}", candidate.read_bytes())
        assessed = quality(analyzer, candidate, job, key)
        returned_model = response.get("model")
        model_matches = returned_model == SETTINGS["model"]
        assessed["passed"] &= status == 200 and response.get("status") == "completed" and model_matches
        retryable = status in {200, 408, 409, 429} or status >= 500
        if status in {401, 402, 403} or (status == 429 and b"insufficient_quota" in raw):
            halted.set()
            retryable = False
        if returned_model and not model_matches:
            halted.set()
            retryable = False
        log = {
            "started_at_utc": start_utc,
            "elapsed_seconds": time.monotonic() - start,
            "condition": job.name,
            "status": status,
            "response_id": response.get("id"),
            "response_model": returned_model,
            "response_status": response.get("status"),
            "incomplete_details": response.get("incomplete_details"),
            "request_sha256": sha256(job.request),
            "response_sha256": sha256(raw),
            "headers": headers,
            "usage": response.get("usage"),
            "quality": assessed,
            "retryable": retryable,
            "provider_rate_rejected": rate_error is not None,
            "rate_recovery": index > MAX_ATTEMPTS,
        }
        write_frozen(log_path, json_bytes(log))
        previous.append(log)
        if assessed["passed"]:
            write_frozen(destination, candidate.read_bytes())
            return
        if not retryable:
            break
        if index < limit and status != 200 and rate_control is None:
            time.sleep(2)
    raise ValueError(f"Could not obtain a valid response within the recorded retry limits: {folder}/{job.name}")


def reuse_job(job, prior_results, prior_runs, current_results, current_runs):
    source_dir = prior_runs / job.name
    marker = current_runs / job.name / "reuse.json"
    extension = "json" if job.name == REID else "jsonl"
    filename = f"{job.name}.{extension}"
    for path in sorted(source_dir.glob("attempt_*.json")):
        log = read_json(path)
        if not log["quality"]["passed"]:
            continue
        attempt = path.stem.removeprefix("attempt_")
        request = (source_dir / f"request_{attempt}.json").read_bytes()
        if request != job.request:
            break
        final = (prior_results / filename).read_bytes()
        provider = (source_dir / f"response_{attempt}.json").read_bytes()
        if sha256(provider) != log["response_sha256"] or final != (source_dir / f"candidate_{attempt}.{extension}").read_bytes():
            raise ValueError(f"Cannot reuse changed raw result: {source_dir}")
        if any((current_runs / job.name).glob("request_*.json")):
            raise ValueError(f"Cannot reuse a result after submitting the same job in this result set: {marker}")
        source_first = f"{job.name}.첫시도.{extension}"
        write_frozen(current_results / source_first, (prior_results / source_first).read_bytes())
        write_frozen(current_results / filename, final)
        write_frozen(marker, json_bytes({
            "source_attempt": attempt,
            "source_run_stage": prior_runs.parent.name,
            "response_id": log["response_id"],
            "request_sha256": sha256(request),
            "response_sha256": log["response_sha256"],
            "result_sha256": sha256(final),
            "reuse_new_request": False,
        }))
        return True
    if marker.exists():
        raise ValueError(f"Reused outcome cannot be verified against the original request: {marker}")
    return False


def check_accepted_reidentification(dataset, report, stage, mask_overlay, schedule, analyzer):
    run_stage = stage_name(stage, mask_overlay)
    for folder in schedule:
        key = read_json(dataset / "_연구자전용" / folder / "정답키.json")
        result = report / "results" / run_stage / folder / f"{REID}.json"
        if not analyzer.read_reidentification(result, key).complete:
            raise ValueError(f"Complete and review the full {run_stage} reidentification stage first; missing {folder}")


def live(dataset, report, stage, schedule, analyzer, workers, mask_overlay, reid_only, *, recover_transient=False):
    sys.path.insert(0, str(REPO / "ipo_agent_eval"))
    from scripts.a1_main_terra import Transport

    transport = Transport()
    halted = Event()
    rate_control = SharedRateControl(rate_control_path(report))
    run_stage = stage_name(stage, mask_overlay)

    def run_company(folder, jobs):
        results = report / "results" / run_stage / folder
        runtime = report / "runs" / run_stage / folder
        key = read_json(dataset / "_연구자전용" / folder / "정답키.json")
        if not reid_only and "C1" in {job.name for job in jobs}:
            source = report / "c1" / folder / "C1_비교명세.json"
            write_frozen(results / source.name, source.read_bytes())
        errors = []
        for job in jobs[:1] if reid_only else jobs:
            try:
                if mask_overlay and reuse_job(job, report / "results" / stage / folder, report / "runs" / stage / folder, results, runtime):
                    continue
                call_job(job, folder, results, runtime, analyzer, key, transport, halted,
                         recover_transient=recover_transient, rate_control=rate_control)
            except ValueError as error:
                errors.append(str(error))
                if job.name == REID or halted.is_set():
                    break
        return folder, errors

    problems = {}
    lock_path = report / "runs" / f"{stage}.lock.sqlite3"
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(lock_path, timeout=0)) as lock:
        lock.execute("BEGIN EXCLUSIVE")
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = [pool.submit(run_company, folder, jobs) for folder, jobs in schedule.items()]
            for future in as_completed(futures):
                folder, errors = future.result()
                if errors:
                    problems[folder] = errors
                print(f"{run_stage} · {folder} · {'see runs for failures' if errors else 'complete'}", flush=True)
    return problems


def run_analysis(dataset, report, stage, baseline, mask_overlay):
    run_stage = stage_name(stage, mask_overlay)
    results = report / "results" / run_stage
    command = [sys.executable, "-I", "-X", "utf8", str(dataset / "도구/analyze.py"), str(dataset), str(results),
               "--sample", stage, "--baseline", baseline]
    if stage == "pilot":
        gate_path = report / "checks" / f"{run_stage}_{baseline}_gate.json"
        command.extend(["--pilot-gate", "--pilot-gate-json", str(gate_path)])
    analyzed = subprocess.run(command, check=False, capture_output=True, env={**os.environ, "PYTHONIOENCODING": "utf-8"})
    if stage == "pilot" and gate_path.exists():
        gate = read_json(gate_path)
        gate["result_set"] = run_stage
        (report / "checks/pilot_gate.json").write_bytes(json_bytes(gate))
    summary = report / "checks" / f"{run_stage}_{baseline}_analysis.md"
    summary.write_bytes(analyzed.stdout)
    if analyzed.stderr:
        print(analyzed.stderr.decode("utf-8", errors="replace"), file=sys.stderr)
    print(f"Analysis: {summary}", flush=True)
    return analyzed.returncode


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stage", choices=("pilot", "main"), required=True)
    parser.add_argument("--mode", choices=("preflight", "reid", "live", "analysis"), default="preflight")
    parser.add_argument("--baseline", choices=("first", "majority"), default="first")
    parser.add_argument("--dataset", type=Path, default=DATASET)
    parser.add_argument("--report", type=Path, default=REPORT)
    parser.add_argument("--workers", type=int, default=6)
    parser.add_argument("--mask-overlay", action="store_true", help="Use and archive the corrected C2 packets in masking/cases")
    parser.add_argument("--recover-transient", action="store_true", help="Resume proven provider rejections within the original limit of returned model trials")
    args = parser.parse_args()
    if not 1 <= args.workers <= 24:
        parser.error("--workers must be between 1 and 24")
    dataset, report = args.dataset.resolve(), args.report.resolve()
    analyzer = load_analyzer(dataset)
    if args.mode == "analysis":
        return run_analysis(dataset, report, args.stage, args.baseline, args.mask_overlay)
    if args.mode in {"live", "reid"}:
        authorize(report, args.stage, args.baseline, dataset, analyzer, args.mask_overlay)
    schedule = plan(dataset, report, args.stage, args.baseline, analyzer, args.mask_overlay)
    if args.mode in {"live", "reid"}:
        if args.mask_overlay:
            check_accepted_reidentification(dataset, report, args.stage, False, schedule, analyzer)
        if args.mode == "live" and (args.stage == "main" or args.mask_overlay):
            check_accepted_reidentification(dataset, report, args.stage, args.mask_overlay, schedule, analyzer)
        problems = live(dataset, report, args.stage, schedule, analyzer, args.workers, args.mask_overlay, args.mode == "reid",
                        recover_transient=args.recover_transient)
        analyzed = run_analysis(dataset, report, args.stage, args.baseline, args.mask_overlay) if args.mode == "live" else 0
        if problems:
            print(json.dumps(problems, ensure_ascii=False, indent=2), file=sys.stderr)
        return 1 if problems else analyzed
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
