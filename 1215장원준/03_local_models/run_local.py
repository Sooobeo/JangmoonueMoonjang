"""Collect isolated answers from two preinstalled local Ollama models. Dry run by default."""
import argparse
import csv
from datetime import datetime, timezone
import hashlib
import http.client
import json
import os
from pathlib import Path
import random
import re
import sys

HERE = Path(__file__).resolve().parent
OPTIONS = {"temperature": 0, "seed": 41, "num_predict": 256}
SEEDS = {"A": 18243, "B": 80429}


def now():
    return datetime.now(timezone.utc).isoformat()


def require(ok, message):
    if not ok:
        raise ValueError(message)


def local(path, data=None):
    """No URL, environment proxies or redirect handlers. Never fetch a model."""
    require(path in ("/api/tags", "/api/show", "/api/chat"), "허용되지 않은 경로")
    conn = http.client.HTTPConnection("127.0.0.1", 11434, timeout=180)
    try:
        body = None if data is None else json.dumps(data, ensure_ascii=False).encode("utf-8")
        conn.request("GET" if body is None else "POST", path, body, {"Content-Type": "application/json"})
        resp = conn.getresponse()
        if resp.status != 200:
            raise OSError("HTTP " + str(resp.status))
        obj = json.loads(resp.read(8_000_001).decode("utf-8"))
        require(isinstance(obj, dict) and not obj.get("error"), "잘못된 서버 응답")
        return obj
    finally:
        conn.close()


def validate_name(name):
    require(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*(?::[A-Za-z0-9][A-Za-z0-9_.-]*)?", name)
            and "cloud" not in name.lower() and "remote" not in name.lower(),
            "클라우드·원격·경로형 이름은 지원하지 않습니다. 로컬 이름과 태그를 확인하세요.")


def check_local(doc):
    for key, val in doc.items():
        if isinstance(val, dict):
            check_local(val)
        elif re.search("remote|cloud", key, re.I) and val:
            raise ValueError("원격 모델 속성을 발견해 중단했습니다.")


def inspect_models(names):
    installed = local("/api/tags").get("models")
    require(isinstance(installed, list), "로컬 모델 목록을 읽을 수 없습니다.")
    info = {}
    for slot, name in names.items():
        validate_name(name)
        candidates = [r for r in installed if isinstance(r, dict) and r.get("name") == name]
        require(len(candidates) == 1, f"{name}을 찾지 못했습니다. ollama list의 NAME 전체를 사용하세요.")
        tag = candidates[0]
        check_local(tag)
        require(tag.get("model", name) == name and tag.get("digest"), "모델 이름 또는 식별 정보 불일치")
        shown = local("/api/show", {"model": name})
        check_local(shown)
        details = shown.get("details") or {}
        require(isinstance(details, dict) and details.get("format") == "gguf" and shown.get("model_info"),
                "GGUF 로컬 가중치 정보를 확인할 수 없습니다.")
        require("completion" in shown.get("capabilities", []), "텍스트 생성 지원을 확인할 수 없습니다.")
        info[slot] = dict(name=name, digest=tag["digest"], family=details.get("family"),
                          quantization=details.get("quantization_level"))
    require(info["A"]["digest"] != info["B"]["digest"], "두 이름이 같은 모델을 가리킵니다.")
    return info


def read_input(path):
    data = path.read_bytes()
    qs = {}
    for i, line in enumerate(data.decode("utf-8-sig").splitlines(), 1):
        row = json.loads(line)
        require(isinstance(row, dict) and set(row) == {"id", "prompt"}, f"{i}행은 id와 prompt만 필요합니다.")
        uid, prompt = row["id"], row["prompt"]
        require(isinstance(uid, str) and re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]*", uid)
                and uid not in qs and isinstance(prompt, str) and prompt.strip(), f"{i}행 중복 또는 형식 오류")
        qs[uid] = prompt
    require(qs, "빈 입력입니다.")
    return qs, hashlib.sha256(data).hexdigest()


def orders(ids):
    result = {}
    for slot, seed in SEEDS.items():
        arr = list(ids)
        random.Random(seed).shuffle(arr)
        result[slot] = arr
    if len(ids) > 1 and result["A"] == result["B"]:
        result["B"].reverse()
    return result


def newfile(path):
    return open(path, "x", encoding="utf-8", newline="",
                     opener=lambda name, flags: os.open(name, flags, 0o600))


def log(f, fields):
    f.write(json.dumps(fields, ensure_ascii=False) + "\n")
    f.flush()


def collect(name, prompt):
    try:
        result = local("/api/chat", dict(model=name, stream=False, options=OPTIONS,
                       messages=[{"role": "user", "content": prompt}]))
        msg = result.get("message")
        text = msg.get("content") if isinstance(msg, dict) else None
        if not isinstance(text, str):
            return "NA", None, "no_content"
        if result.get("done") is not True or result.get("done_reason") == "length" or not text.strip():
            return "NA", text, "incomplete"
        if text.strip() not in {"O", "X", "?"}:
            return "ERR", text, "invalid_format"
        return text.strip(), text, None
    except (OSError, http.client.HTTPException, ValueError) as exc:
        reason = str(exc) if re.fullmatch(r"HTTP [0-9]{3}", str(exc)) else type(exc).__name__
        return "NA", None, reason


def main(argv=None):
    parser = argparse.ArgumentParser(description="기본 동작은 통신 없는 계획 확인입니다.")
    parser.add_argument("--input", type=Path, default=HERE.parent / "02_lab" / "out" / "primary.jsonl")
    parser.add_argument("--output", type=Path, default=Path("primary_answers.csv"))
    parser.add_argument("--model-a", required=True)
    parser.add_argument("--model-b", required=True)
    parser.add_argument("--limit", type=int, help="처음 N문항만 양쪽에 사용합니다. 부분 결과는 본 채점에 쓸 수 없습니다.")
    parser.add_argument("--run", action="store_true", help="로컬 실행에만 명시합니다.")
    args = parser.parse_args(argv)
    names = {"A": args.model_a, "B": args.model_b}
    for name in names.values():
        validate_name(name)
    require(names["A"].casefold() != names["B"].casefold(), "서로 다른 두 모델을 지정하세요.")
    qs, digest = read_input(args.input)
    n = len(qs) if args.limit is None else args.limit
    require(1 <= n <= len(qs), f"--limit은 1~{len(qs)} 사이입니다.")
    ids = list(qs)[:n]
    sequence = orders(ids)
    output = args.output
    require(output.suffix.lower() == ".csv", "출력 파일 확장자는 .csv를 사용하세요.")
    store = output.with_name(output.name + ".logs")
    print(f"{args.input.name} | {n}/{len(qs)}문항 × 두 모델 = {2*n}회 | A {names['A']} | B {names['B']} → {output}")
    if n < len(qs):
        print("부분 실행입니다. 전체 채점용으로 사용하지 마세요.")
    if not args.run:
        print("계획만 확인했습니다. 통신·파일 쓰기 없음. 실제 실행은 --run을 추가하세요.")
        return
    require(output.parent.is_dir() and not os.path.lexists(output) and not os.path.lexists(store),
            "기존 결과는 덮어쓰지 않습니다. 존재하는 폴더에 새 출력 이름을 지정하세요.")
    info = inspect_models(names)
    store.mkdir(mode=0o700)
    with newfile(store / "plan.json") as f:
        log(f, dict(start_utc=now(), input_sha256=digest, count=n, total=len(qs), models=info,
                    options=OPTIONS, shuffle_seeds=SEEDS, order=sequence))
    answers = {uid: {} for uid in ids}
    failures = 0
    with newfile(store / "raw.jsonl") as raw, newfile(store / "failures.jsonl") as failed:
        for slot, seq in sequence.items():
            for index, uid in enumerate(seq, 1):
                meta = dict(slot=slot, order=index, id=uid, start_utc=now())
                label, text, reason = collect(names[slot], qs[uid])
                meta.update(end_utc=now(), answer=label)
                log(raw, dict(**meta, content=text))
                if reason:
                    log(failed, dict(**meta, reason=reason))
                    failures += 1
                answers[uid][slot] = label
                if index % 25 == 0 or index == n:
                    print(f"{slot} {index}/{n} | 누적 NA·ERR {failures}", flush=True)
    with newfile(output) as f:
        w = csv.writer(f)
        w.writerow(["id", "A", "B"])
        w.writerows((uid, answers[uid]["A"], answers[uid]["B"]) for uid in ids)
    print(f"저장 완료 | {output} | 실패 {failures}/{2*n} | 기록 {store}")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, http.client.HTTPException) as exc:
        sys.exit(f"실행 중단 | {exc}")
