"""Record pre-run ratings and the published decision thresholds, without model calls."""

import csv
import hashlib
import json
import os
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
REPORT = ROOT / "ipo_agent_eval/reports/c2_redesign"
CHECKS = REPORT / "checks"
DOCS = ROOT / "extra final dataset"
TEMPLATE = ROOT / "extra dataset/IPO_dataset_목록_설명/IPO_dataset/templates/흔들기_기대반응_판정표.csv"
DIRECTIONS = {"유지", "수용약화", "요건반전", "모름"}


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def csv_rows(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.reader(stream))


def main():
    template = csv_rows(TEMPLATE)
    rules = {row[0]: row[1] for row in template[1:]}
    CHECKS.mkdir(exist_ok=True, parents=True)
    first = CHECKS / "원준측_독립판정.csv"
    if not first.exists():
        with first.open("x", encoding="utf-8-sig", newline="") as out:
            writer = csv.writer(out)
            writer.writerow(template[0])
            writer.writerows([rule, kind, "원준측", "", ""] for rule, kind in rules.items())

    agreed = {}
    ratings = []
    for label, path in [("원준측", first), ("규리측(Codex)", CHECKS / "규리측_Codex_독립판정.csv")]:
        header, *rows = csv_rows(path)
        if header != template[0] or any(len(row) != 5 for row in rows):
            raise ValueError(f"판정표 열 확인 필요 {path}")
        if len(rows) != len(rules) or {r[0]: r[1] for r in rows} != rules:
            raise ValueError(f"규칙 중복 또는 누락 {path}")
        complete = all(r[2].strip() and r[3].strip() in DIRECTIONS and r[4].strip() for r in rows)
        ratings.append({"reviewer": label, "file": path.relative_to(REPORT).as_posix(),
                        "sha256": sha(path), "completed": bool(complete)})
        for rule, _, _, direction, _ in rows:
            agreed.setdefault(rule, []).append(direction.strip())
    usable = [r for r, pair in agreed.items() if pair[0] == pair[1] and pair[0] in DIRECTIONS - {"모름"}]
    review = CHECKS / "입력_검토확정.json"
    record = json.loads(review.read_text(encoding="utf-8-sig")) if review.is_file() else {}
    audit = CHECKS / "시범전_원문검토.json"
    reviewed = bool(audit.is_file() and record.get("reviewer") and record.get("reviewed_input_sha256") == sha(audit)
                    and record.get("period_keys_checked") is True and record.get("pilot_masks_checked") is True)
    independent = CHECKS / "독립대행_요청응답.json"
    ready = all(r["completed"] for r in ratings) and reviewed and independent.exists()
    references = [TEMPLATE, DOCS / "README final.md", DOCS / "실행_지시문.md", DOCS / "C재설계_실험절차.md"]
    references.extend(p for p in (audit, review, independent) if p.is_file())
    manifest = {
        "ready_for_pilot": ready, "ratings": ratings, "rules": agreed, "applicable_agreements": usable,
        "all_ratings_complete": all(r["completed"] for r in ratings),
        "input_review_complete": reviewed,
        "review_mode": "사용자 요청으로 두 AI가 독립 판정. 사람 간 합의 검증은 미실시.",
        "probe_scope": ("pending" if not all(r["completed"] for r in ratings) else
                        "agreed rules" if len(usable) >= 3 else "agreed directional rules only"),
        "scope_settings": {"sample_pilot": 3, "sample_main": 41, "sample_excluded": 1,
                           "Q1_primary": "non-reidentified candidates, P only",
                           "Q1_min_items": 100, "company_bootstrap": 10000, "name_effect": "r_real - r_fake",
                           "Q1_decision": "95% interval lower bound > 0",
                           "Q2_comparability_target": 0.50, "Q2_I": "issuer selected option only",
                           "probe_min_n_for_rate": 30, "pilot_format_error_max": 0.10,
                           "pilot_C2_P_not_applicable_max": 0.20, "pilot_repeat_max_before_third_run": 0.20},
        "references": {p.relative_to(ROOT).as_posix(): sha(p) for p in references},
    }
    target = CHECKS / "preregistration.json"
    data = json.dumps(manifest, ensure_ascii=False, indent=2) + "\n"
    if target.exists() and target.read_text(encoding="utf-8") == data:
        return
    if target.exists() and json.loads(target.read_text(encoding="utf-8"))["ready_for_pilot"]:
        raise ValueError("최초 동결 기록이 이미 있습니다. 기존 실행의 판정표를 변경할 수 없습니다.")
    temp = target.with_suffix(".tmp")
    temp.write_text(data, encoding="utf-8")
    os.replace(temp, target)


if __name__ == "__main__":
    main()
