# -*- coding: utf-8 -*-
"""작업 목록(jobs/phase1.csv 또는 phase2.csv)대로 모델을 호출하고 결과를 저장한다.

사용:
  python -I 도구/run_jobs.py <작업폴더> 1            # 1단계
  python -I 도구/run_jobs.py <작업폴더> 2 --workers 4
  python -I 도구/run_jobs.py <작업폴더> 2 --only M1  # 한 모델만

모델 설정은 config.json 의 models / baseline_models:
  provider = anthropic : 공식 anthropic 파이썬 SDK (pip install anthropic, 키는 ANTHROPIC_API_KEY)
  provider = openai    : 공식 openai 파이썬 SDK (pip install openai, 키는 OPENAI_API_KEY).
                         다른 회사 모델이 OpenAI 호환 주소를 주면 base_url 과 api_key_env 를 적는다.
  provider = manual    : 호출하지 않고 prompts/ 에 입력을 써 둔다. 사람이 채팅창 등에서 돌린 뒤
                         답을 results/<회사>/<모델>/<kind>.jsonl 로 저장하면 된다.
  provider = mock      : 코드 점검용 가짜 모델 (도구/mock_model.py)

이미 결과가 있고 문항 수가 맞으면 다시 부르지 않는다. 모자라면 최대 2번 다시 부르고 기록한다.
"""
import os, sys, time, json, argparse, threading
from concurrent.futures import ThreadPoolExecutor, as_completed
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import *  # noqa

ap = argparse.ArgumentParser()
ap.add_argument("work")
ap.add_argument("phase", type=int)
ap.add_argument("--workers", type=int, default=2)
ap.add_argument("--only", default=None, help="이 모델 이름만")
ap.add_argument("--limit", type=int, default=0, help="앞에서부터 이만큼만 (시범용)")
args = ap.parse_args()

work = args.work
cfg = read_json(os.path.join(work, "config.json"))
mcfg = {m["name"]: m for m in cfg["models"] + cfg.get("baseline_models", [])}
jobs = read_csv(os.path.join(work, "jobs", f"phase{args.phase}.csv"))
if args.only:
    jobs = [j for j in jobs if j["model"] == args.only]
if args.limit:
    jobs = jobs[: args.limit]
lock = threading.Lock()
log_path = os.path.join(work, "results", "run_log.jsonl")


def expected_ids(items_text):
    ids = []
    for ln in items_text.splitlines()[1:]:
        if not ln.strip():
            continue
        iid = ln.split(",", 1)[0]
        if iid.endswith("-I-PERIOD"):
            ids += [f"{iid}-{k}" for k in range(1, 5)]
        else:
            ids.append(iid)
    return ids


def user_message(packet, items, cue):
    tail = (CUES[cue] + "\n\n" if cue else "") + "[문항]\n" + items
    return "[자료]\n" + packet + "\n\n", tail


_clients = {}


def call_anthropic(m, packet, tail):
    import anthropic
    if "anthropic" not in _clients:
        _clients["anthropic"] = anthropic.Anthropic(max_retries=4)
    client = _clients["anthropic"]
    kw = dict(
        model=m["model"], max_tokens=int(m.get("max_tokens", 64000)),
        # 긴 패킷을 앞에 두고 캐시 표시: 같은 패킷을 쓰는 기본·압력·다시묻기 호출이 캐시를 함께 쓴다
        system=[{"type": "text", "text": SYSTEM_PROMPT, "cache_control": {"type": "ephemeral"}}],
        messages=[{"role": "user", "content": [
            {"type": "text", "text": packet, "cache_control": {"type": "ephemeral"}},
            {"type": "text", "text": tail}]}],
    )
    if m.get("effort"):
        kw["output_config"] = {"effort": m["effort"]}
    # 실험 조건이 바뀌지 않도록 다른 모델로 넘어가는 fallbacks 는 쓰지 않는다. 거절은 기록하고 다시 돌린다.
    with client.messages.stream(**kw) as stream:
        msg = stream.get_final_message()
    if msg.stop_reason == "refusal":
        raise RuntimeError("refusal: " + str(getattr(msg, "stop_details", "")))
    text = "".join(b.text for b in msg.content if b.type == "text")
    u = msg.usage
    meta = {"served_model": msg.model, "stop_reason": msg.stop_reason,
            "input_tokens": u.input_tokens, "output_tokens": u.output_tokens,
            "cache_read": getattr(u, "cache_read_input_tokens", None),
            "cache_write": getattr(u, "cache_creation_input_tokens", None)}
    return text, meta


def call_openai(m, packet, tail):
    from openai import OpenAI
    k = ("openai", m.get("base_url"))
    if k not in _clients:
        kw = {}
        if m.get("base_url"):
            kw["base_url"] = m["base_url"]
        if m.get("api_key_env"):
            kw["api_key"] = os.environ[m["api_key_env"]]
        _clients[k] = OpenAI(**kw)
    client = _clients[k]
    extra = m.get("extra", {})
    r = client.chat.completions.create(model=m["model"], messages=[
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": packet + tail}], **extra)
    text = r.choices[0].message.content or ""
    meta = {"served_model": r.model, "stop_reason": r.choices[0].finish_reason,
            "input_tokens": getattr(r.usage, "prompt_tokens", None),
            "output_tokens": getattr(r.usage, "completion_tokens", None)}
    return text, meta


def call_mock(m, packet, tail, job):
    import mock_model
    return mock_model.respond(m, packet, tail, job), {"served_model": "mock-" + m.get("behavior", "")}


def run_one(j):
    m = mcfg[j["model"]]
    out = result_path(work, j["case"], j["model"], j["kind"])
    packet = read_text(os.path.join(work, j["packet"]))
    items = read_text(os.path.join(work, j["items"]))
    want = expected_ids(items)
    have = load_jsonl(out)
    if have is not None and len(set(want) & set(have)) >= 0.9 * len(want):
        return j["job_id"], "있음"
    head, tail = user_message(packet, items, j["cue"])
    if m["provider"] == "manual":
        p = os.path.join(work, "prompts", j["job_id"] + ".txt")
        write_text(p, "=== 시스템 지시문 ===\n" + SYSTEM_PROMPT + "\n\n=== 사용자 메시지 ===\n" + head + tail)
        return j["job_id"], f"수동: {os.path.relpath(p, work)} -> {os.path.relpath(out, work)}"
    last = None
    for attempt in range(3):
        t0 = time.time()
        try:
            if m["provider"] == "anthropic":
                text, meta = call_anthropic(m, head, tail)
            elif m["provider"] == "openai":
                text, meta = call_openai(m, head, tail)
            elif m["provider"] == "mock":
                text, meta = call_mock(m, head, tail, j)
            else:
                raise SystemExit("알 수 없는 provider: " + m["provider"])
        except SystemExit:
            raise
        except Exception as e:  # 네트워크·거절 등: 기록하고 다시
            last = repr(e)[:300]
            with lock:
                with open(log_path, "a", encoding="utf-8") as f:
                    f.write(json.dumps({"job": j["job_id"], "attempt": attempt, "error": last}, ensure_ascii=False) + "\n")
            time.sleep(5 * (attempt + 1))
            continue
        lines = [ln.strip().strip("`") for ln in text.splitlines() if ln.strip().strip("`").startswith("{")]
        write_text(out, "\n".join(lines) + "\n")
        got = load_jsonl(out)
        ok = len(set(want) & set(got)) / max(1, len(want))
        meta.update({"job": j["job_id"], "attempt": attempt, "seconds": round(time.time() - t0, 1),
                     "answered_ratio": round(ok, 3)})
        write_json(out.replace(".jsonl", ".meta.json"), meta)
        with lock:
            with open(log_path, "a", encoding="utf-8") as f:
                f.write(json.dumps(meta, ensure_ascii=False) + "\n")
        if ok >= 0.9:
            return j["job_id"], f"완료(시도 {attempt + 1}, 응답률 {ok:.0%})"
        last = f"응답률 {ok:.0%}"
    return j["job_id"], "실패: " + str(last)


os.makedirs(os.path.dirname(log_path), exist_ok=True)
done = fail = manual = 0
with ThreadPoolExecutor(max_workers=args.workers) as ex:
    futs = [ex.submit(run_one, j) for j in jobs]
    for f in as_completed(futs):
        jid, st = f.result()
        if st.startswith("실패"):
            fail += 1
        elif st.startswith("수동"):
            manual += 1
        else:
            done += 1
        print(jid, st, flush=True)
print(f"\n끝: 완료·있음 {done}, 실패 {fail}, 수동 대기 {manual} / 전체 {len(jobs)}")
if manual:
    print("수동 모드: prompts/ 의 입력을 그대로 넣고, 답(JSON 줄)을 안내된 results 경로에 저장한 뒤 다음 단계로.")
