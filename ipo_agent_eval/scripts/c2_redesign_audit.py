"""Verify experiment wires and summarize the recorded model usage offline."""

import argparse
import json
from collections import Counter
from pathlib import Path

from c2_redesign_prepare_c1 import REPORTS, json_bytes, read_json, sha256

RATE_INPUT = 1.0
RATE_OUTPUT = 5.0


def cost(input_tokens, output_tokens):
    return round((input_tokens * RATE_INPUT + output_tokens * RATE_OUTPUT) / 1_000_000, 6)


def read_phase_manifest(report, stage, baseline):
    suffix = "_majority" if baseline == "majority" else ""
    preflight_path = report / "checks" / f"{stage}{suffix}_preflight.json"
    if not preflight_path.exists() and stage.startswith("extension"):
        preflight_path = report / "checks" / f"{stage}_{baseline}_preflight.json"
    return read_json(preflight_path)


def audit(report, stage, baseline):
    preflight = read_phase_manifest(report, stage, baseline)
    runs = report / "runs" / stage
    results = report / "results" / stage
    settings = preflight["settings"]
    counters = Counter()
    counts_by_condition = {}
    response_ids = set()
    verified_initial_requests = {}
    pending, problems, missing = [], [], []
    estimated_inputs = 0
    max_actual_input = max_actual_output = 0

    for company, jobs in preflight["companies"].items():
        initial_requests = []
        for planned in jobs:
            condition = planned["condition"]
            estimated_inputs += planned["estimated_input_tokens"]
            job_counts = counts_by_condition.setdefault(condition, Counter())
            job_counts["planned"] += 1
            counters["planned"] += 1
            folder = runs / company / condition
            key = f"{company}/{condition}"
            outcome = False
            extension = "json" if condition == "재식별" else "jsonl"
            result_path = results / company / f"{condition}.{extension}"
            marker = folder / "reuse.json"
            if marker.exists():
                reuse = read_json(marker)
                original = report / "runs" / reuse["source_run_stage"] / company / condition
                attempt = reuse["source_attempt"]
                wire = (original / f"request_{attempt}.json").read_bytes()
                raw = (original / f"response_{attempt}.json").read_bytes()
                source_candidate = (original / f"candidate_{attempt}.{extension}").read_bytes()
                response_id = json.loads(raw).get("id")
                valid = (
                    sha256(wire) == planned["wire_sha256"] == reuse["request_sha256"]
                    and sha256(raw) == reuse["response_sha256"]
                    and sha256(source_candidate) == reuse["result_sha256"]
                    and response_id and response_id == reuse["response_id"] and response_id not in response_ids
                    and result_path.is_file() and result_path.read_bytes() == source_candidate
                    and not any(folder.glob("request_*.json"))
                )
                if valid:
                    outcome = True
                    response_ids.add(response_id)
                    counters["reused"] += 1
                    job_counts["reused"] += 1
                else:
                    problems.append(f"Reused result differs from the original accepted request: {key}")

            for request in sorted(folder.glob("request_*.json")):
                attempt = request.stem.removeprefix("request_")
                location = f"{key}/{attempt}"
                wire = request.read_bytes()
                request_hash = sha256(wire)
                counters["attempts"] += 1
                job_counts["attempts"] += 1
                if request_hash != planned["wire_sha256"]:
                    problems.append(f"Unexpected request hash: {location}")
                wire_data = json.loads(wire)
                if any(wire_data.get(name) != value for name, value in settings.items()) or any(
                    name in wire_data for name in ("conversation", "previous_response_id", "tools")
                ):
                    problems.append(f"Unexpected session settings: {location}")
                if condition == "재식별" and "\n\n[문항]\n" in wire_data["input"]:
                    problems.append(f"Questions entered a reidentification prompt: {location}")
                if attempt == "1":
                    initial_requests.append((request.stat().st_mtime_ns, condition))
                record = folder / f"attempt_{attempt}.json"
                if not record.is_file():
                    pending.append(location)
                    continue
                log = read_json(record)
                if log["request_sha256"] != request_hash:
                    problems.append(f"Run log does not match request: {location}")
                response_path = folder / f"response_{attempt}.json"
                if log.get("response_sha256"):
                    raw = response_path.read_bytes()
                    if sha256(raw) != log["response_sha256"]:
                        problems.append(f"Run log does not match response: {location}")
                    if log.get("status") == 200:
                        try:
                            response = json.loads(raw)
                        except ValueError:
                            response = {}
                        response_id = response.get("id")
                        if not response_id or response_id != log["response_id"] or response_id in response_ids:
                            problems.append(f"Missing, mismatched, or duplicate response ID: {location}")
                        if response.get("model") != settings["model"]:
                            problems.append(f"Unexpected returned model: {location}")
                        if response_id:
                            response_ids.add(response_id)
                if log["quality"]["passed"]:
                    outcome = True
                usage = log.get("usage")
                if usage is None:
                    counters["usage_unrecorded"] += 1
                    job_counts["usage_unrecorded"] += 1
                    continue
                inputs, outputs = usage["input_tokens"], usage["output_tokens"]
                max_actual_input = max(max_actual_input, inputs)
                max_actual_output = max(max_actual_output, outputs)
                input_output_limit = preflight.get("input_plus_output_token_limit", 128_000)
                if inputs + outputs > input_output_limit or outputs > settings["max_output_tokens"]:
                    problems.append(f"Observed token count exceeds a registered limit: {location}")
                for count in (counters, job_counts):
                    count["usage_recorded"] += 1
                    count["input_tokens"] += inputs
                    count["output_tokens"] += outputs
                    count["cached_input_tokens"] += (usage.get("input_tokens_details") or {}).get("cached_tokens", 0)
                    count["reasoning_output_tokens"] += (usage.get("output_tokens_details") or {}).get("reasoning_tokens", 0)
            if outcome and result_path.is_file():
                counters["accepted"] += 1
                job_counts["accepted"] += 1
            else:
                missing.append(key)

        observed = [name for _, name in sorted(initial_requests)]
        expected = [job["condition"] for job in jobs if job["condition"] in observed]
        if observed != expected:
            problems.append(f"Recorded first-request order differs from preflight: {company}")
        verified_initial_requests[company] = observed

    return {
        "stage": stage,
        "baseline": baseline,
        "expected_model": settings["model"],
        "counts": dict(counters),
        "by_condition": dict(sorted(counts_by_condition.items())),
        "observed_response_ids": len(response_ids),
        "max_observed_input_tokens": max_actual_input,
        "max_observed_output_tokens": max_actual_output,
        "usage_cost_usd_at_project_standard_rates": cost(counters["input_tokens"], counters["output_tokens"]),
        "first_attempt_estimate_at_full_output_limit_usd": cost(estimated_inputs, counters["planned"] * settings["max_output_tokens"]),
        "rates_per_million_tokens_usd": {"input": RATE_INPUT, "output": RATE_OUTPUT},
        "pricing_note": "Project standard approximation at uncached input/output rates. Unknown usage, actual invoices, separate perturbation requests and previously booked reused requests are not included.",
        "verified_initial_requests": verified_initial_requests,
        "pending_attempts": pending,
        "missing_results": missing,
        "integrity_issues": problems,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stage", choices=("pilot", "main", "pilot_masked", "main_masked"), required=True)
    parser.add_argument("--baseline", choices=("first", "majority"), default="first")
    parser.add_argument("--report", type=Path, default=REPORTS / "c2_redesign")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--require-complete", action="store_true")
    args = parser.parse_args()
    result = audit(args.report, args.stage, args.baseline)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_bytes(json_bytes(result))
    print(json.dumps({key: result[key] for key in (
        "stage", "counts", "observed_response_ids", "max_observed_input_tokens",
        "max_observed_output_tokens", "usage_cost_usd_at_project_standard_rates", "integrity_issues",
    )}, ensure_ascii=False, indent=2))
    incomplete = args.require_complete and (result["pending_attempts"] or result["missing_results"])
    return int(bool(result["integrity_issues"] or incomplete))


if __name__ == "__main__":
    raise SystemExit(main())
