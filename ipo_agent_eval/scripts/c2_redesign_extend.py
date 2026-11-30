"""Build the conditional 2026 extension from the existing local source filings."""
import ast
import argparse
import contextlib
import csv
import io
import json
import runpy
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from c2_redesign_prepare_c1 import REPO, REPORTS, read_csv, read_json, json_bytes, write_frozen
import c2_redesign_run as runner
import tiktoken

DATA = REPO / "extra final dataset/C재설계_데이터/C재설계_데이터"
REPORT = REPORTS / "c2_redesign"
EXT = REPORT / "extension"


def write_rows(path, fields, rows):
    with path.open("w", encoding="utf-8-sig", newline="") as stream:
        w = csv.DictWriter(stream, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)


def question_templates():
    source = (DATA / "도구/package.py").read_text(encoding="utf-8")
    for stmt in ast.parse(source).body:
        if isinstance(stmt, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "Q" for t in stmt.targets):
            return ast.literal_eval(stmt.value)
    raise ValueError("정제본의 문항 양식을 찾을 수 없습니다.")


def build():
    roster = read_json(REPORT / "checks/확장_표본_선정.json")["candidates"]
    if (EXT / "data").is_dir():
        raise ValueError("확장 자료가 이미 있습니다. 반복 생성 전 기존 실행 여부를 확인하세요.")
    templates = question_templates()
    entries = []
    with tempfile.TemporaryDirectory() as temporary:
        work = Path(temporary)
        tool_dir = work / "도구"
        shutil.copytree(DATA / "도구", tool_dir, ignore=shutil.ignore_patterns("__pycache__"))
        for item in roster:
            original = REPO / "extra dataset/IPO_dataset_2026/IPO_dataset/cases" / item["case_id"]
            folder = item["rcept_no"][:8] + "_" + item["corp_name"]
            entries.append((item, original, folder))
        for step in range(2):
            builder = runpy.run_path(str(tool_dir / "build_c2.py"))["main"]
            with contextlib.redirect_stdout(io.StringIO()):
                for _, original, folder in entries:
                    builder(str(original), str(work / "out" / folder))
            if step == 0:
                subprocess.run([sys.executable, "-X", "utf8", str(tool_dir / "make_brands.py"), str(work)],
                               check=True, capture_output=True)
                shutil.copy2(work / "brands.json", tool_dir / "brands.json")
        staged = work / "extension"
        summary = []
        for item, _, folder in entries:
            origin = work / "out" / folder
            key = read_json(origin / "_연구자전용_정답키.json")
            n = len(key["pool"])
            role = "본실험" if n >= 3 else "제외"
            summary.append({"폴더": folder, "접수번호": item["rcept_no"], "회사": item["corp_name"], "용도": role,
                            "깨끗한표본(2026접수)": "Y", "후보수": n, "기준표_추출": key["criteria_found"],
                            "공시_평가방식": item["main_method"]})
            secret = staged / "_연구자전용" / folder
            secret.mkdir(parents=True)
            shutil.copyfile(origin / "_연구자전용_정답키.json", secret / "정답키.json")
            target = staged / "cases" / folder
            target.mkdir(parents=True)
            source_items = read_csv(origin / "items.csv")
            names = {p["label"]: p for p in key["pool"]}
            for arm, field in (("A0", "real"), ("C2_기본", "label"), ("C2_가짜이름", "fake"), ("C2_진짜이름", "real")):
                packet = (arm if arm != "A0" else "A0_패킷") + ".md"
                shutil.copyfile(origin / packet, target / packet)
                questions = []
                for q in source_items:
                    kind, owner = q["type"], q["target"]
                    title = names[owner][field] if owner in names else owner
                    questions.append(dict(item_id=q["item_id"], 종류=kind, 대상=title, 질문=templates[kind].format(t=title)))
                write_rows(target / f"문항_{arm}.csv", questions[0], questions)
        write_rows(staged / "기업목록.csv", summary[0], summary)
        (staged / "도구").mkdir()
        for f in ("analyze.py", "verify.py"):
            shutil.copy2(DATA / "도구" / f, staged / "도구" / f)
        shutil.copy2(DATA / "실행_지시문.md", staged / "실행_지시문.md")
        EXT.mkdir(parents=True, exist_ok=True)
        shutil.copytree(staged, EXT / "data")
    print(len(summary), "확장 후보 기업 ·", sum(r["후보수"] for r in summary if r["용도"] == "본실험"), "비교 후보")


def main_eligible(analyzer):
    count = 0
    for row in read_csv(DATA / "기업목록.csv"):
        if row["용도"] != "본실험":
            continue
        folder = row["폴더"]
        key = read_json(DATA / "_연구자전용" / folder / "정답키.json")
        record = analyzer.read_reidentification(REPORT / "results/main_masked" / folder / "재식별.json", key)
        if not record.complete:
            raise ValueError("본실험 최종 재식별 검사가 완료된 뒤 확장 여부를 판정합니다.")
        count += 2 * sum(not status for name, status in record.identified.items() if name != "발행사 X")
    return count


def run_extension(mode, masked, workers, baseline, recover_transient=False):
    analyzer = runner.load_analyzer(DATA)
    runner.authorize(REPORT, "main", baseline, DATA, analyzer, True)
    max_eligible = main_eligible(analyzer)
    if max_eligible >= 100:
        full = [analyzer.load_company(DATA, REPORT / "results/main_masked", row, baseline)
                for row in read_csv(DATA / "기업목록.csv") if row["용도"] == "본실험"]
        if not all(all(c.runs[arm].complete for arm in analyzer.Q1_RUNS) for c in full):
            raise ValueError("본실험의 완전 짝 수 확인이 필요합니다.")
        if sum(ident is False and paired is not None for _, _, ident, paired in analyzer.q1_records(full, baseline)) >= 100:
            raise ValueError("주 표본 최소치 충족. 추가 실행 대상이 없습니다.")
    target = EXT / "data"
    rules = runner.read_text(target / "실행_지시문.md")
    prompts = {False: runner.marked_section(rules, "## 1."), True: runner.marked_section(rules, "## 4.")}
    enc = tiktoken.get_encoding("o200k_base")
    schedule = {}
    for r in read_csv(target / "기업목록.csv"):
        if r["용도"] == "본실험":
            jobs = runner.jobs_for(r, target, EXT, "extension", baseline, analyzer, prompts, enc, masked)
            schedule[r["폴더"]] = [job for job in jobs if job.name != "A0"]
    manifest = {"stage": runner.stage_name("extension", masked), "main_Q1_P_max": max_eligible,
                "settings": runner.SETTINGS, "baseline": baseline, "purpose": "Q1 확장",
                "companies": {k: [j.input_summary for j in jobs] for k, jobs in schedule.items()}}
    write_frozen(EXT / "checks" / (manifest["stage"] + "_" + baseline + "_preflight.json"), json_bytes(manifest))
    if masked:
        runner.check_accepted_reidentification(target, EXT, "extension", False, schedule, analyzer)
    if mode == "live":
        runner.check_accepted_reidentification(target, EXT, "extension", masked, schedule, analyzer)
    problems = runner.live(target, EXT, "extension", schedule, analyzer, workers, masked, mode == "reid",
                           recover_transient=recover_transient)
    if problems:
        raise RuntimeError(json.dumps(problems, ensure_ascii=False))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=["build", "reid", "live"], default="build")
    parser.add_argument("--mask-overlay", action="store_true")
    parser.add_argument("--workers", type=int, default=12, choices=range(1, 25))
    parser.add_argument("--baseline", choices=["first", "majority"], default="first")
    parser.add_argument("--recover-transient", action="store_true")
    args = parser.parse_args()
    if args.mode == "build":
        build()
    else:
        run_extension(args.mode, args.mask_overlay, args.workers, args.baseline, args.recover_transient)
