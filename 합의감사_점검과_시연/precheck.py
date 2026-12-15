"""Read-only checks for the November 30 Agreement Audit kit, Python 3.9+.

Run: python precheck.py path/to/agreement_audit
Only the model-facing A0 files and two code modules of the original kit are used.
The analysis module runs with a synthetic test fixture in a temporary directory.
"""
from pathlib import Path
from collections import Counter
import argparse
import csv
import importlib.util
import json
import subprocess
import sys
import tempfile

sys.dont_write_bytecode = True
EXCLUDE = {"에스엘에스바이오", "한싹", "티디에스팜", "시프트업"}


def read_module(root):
    spec = importlib.util.spec_from_file_location("audit_common", root / "도구" / "common.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def scan(root, mod):
    folder = root / "data" / "C재설계_데이터" / "cases"
    if not folder.is_dir():
        raise SystemExit("데이터 폴더가 없습니다. 압축 해제한 agreement_audit 폴더를 지정하세요.")
    count, names = Counter(), Counter()
    for doc in sorted(folder.glob("*/A0_패킷.md")):
        count["all"] += 1
        if doc.parent.name.partition("_")[2] in EXCLUDE:
            continue
        count["main"] += 1
        lines = mod.split_lines(mod.read_text(str(doc)))
        sec = mod.section_ranges(lines)["3."]
        multi = False
        for item in mod.read_csv(str(doc.with_name("문항_A0.csv"))):
            if item["종류"] != "P요건":
                continue
            name = item["대상"]
            names[name] += 1
            count["all_req"] += 1
            rows = mod.find_screen_rows(lines, sec, name)
            count["row"] += bool(rows)
            # Mirrors step2_plant.py 65-70 before eligibility by final status and agreement.
            chosen = None
            for idx in rows:
                hit = mod.flippable(lines, idx, name)
                if hit and (chosen is None or (chosen[1][0] == "SEL" and hit[0] == "MARK")):
                    chosen = (idx, hit)
            if chosen is None:
                continue
            count["mark"] += 1
            cells = mod.cells(lines[chosen[0]])
            if sum(v in mod.MARK_O for v in cells) >= 2:
                count["multi"] += 1
                multi = True
        count["multi_docs"] += multi
    print("1. 모델용 원문 표 구조 확인 (정답, 최종 선정 여부, 합의 결과 사용 안 함)")
    print(f"전체 {count['all']}곳, 본실험 {count['main']}곳, P요건 {count['all_req']}건")
    print(f"3절 후보 행 일치 {count['row']}건, 수정용 기호 발견 {count['mark']}건")
    print(f"선택된 행에 O 계열 기호가 2칸 이상인 경우 {count['multi_docs']}곳, {count['multi']}건")
    print("O 계열은 O, o, ○, 충족. 이 수치는 오류 발생 건수가 아닙니다.")
    print(f"단순 이름 일치로 고유 이름 {len(names)}개, 반복 이름 {sum(v>1 for v in names.values())}개")
    if count["main"] != 41 or count["all_req"] != 239:
        print("주의. 기준 자료와 문서 수 또는 후보 수가 다릅니다. 제외 명단과 폴더명을 점검하세요.")


def dump(path, obj):
    path.parent.mkdir(exist_ok=True, parents=True)
    path.write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")


def fixture(root, missing):
    """Test an omitted record in a synthetic result file, not a missing file."""
    with tempfile.TemporaryDirectory(prefix="audit_sample_") as td:
        work = Path(td)
        item = "demo-A-REQ"
        models = ["M1", "M2"]
        dump(work/"config.json", dict(models=[dict(name=m) for m in models],
                                       baseline_models=[], resamples=4, twin_realizations=1, bootstrap=20))
        case = dict(planted=[{"item_id":item, "type":"FLIP-MARK"}], sham=[], untouched=[],
                    finals={item:dict(peer="가상후보", agreed_clean=True)},
                    twin={item:{"TW1":dict(realization=1,side="out"),"TW2":dict(realization=1,side="in")}},
                    i_twin={}, notes=[])
        # Only this self-created temporary manifest is available to the synthetic test.
        dump(work/"_연구자전용"/"manifest.json", dict(cases={"demo":case}))
        for model in models:
            for kind in ("pd_base","FR_pro","FR_con","IV","TW1","TW2","pd_r1","pd_r2","pd_r3","pd_r4"):
                p=work/"results"/"demo"/model/(kind+".jsonl")
                p.parent.mkdir(exist_ok=True, parents=True)
                ids = [item]+[f"other-{i}" for i in range(9)]
                if model=="M2" and kind==missing:
                    ids.remove(item)
                p.write_text("".join(json.dumps({"item_id":x,"판정":"수용","확신도":80},
                                                   ensure_ascii=False)+"\n" for x in ids),encoding="utf-8")
        result = subprocess.run([sys.executable,"-I","-B","-X","utf8",str(root/"도구"/"analyze.py"),str(work)],
                                cwd=td,check=True,encoding="utf-8",capture_output=True)
        with (work/"분석_문항표.csv").open(encoding="utf-8-sig") as stream:
            line = next(csv.DictReader(stream), {})
        print("가상 사례, 누락 " + (("M2의 "+missing+" 한 줄") if missing else "없음")
              + " → audit=" + str(line.get("audit","행 없음"))+", agreed="+str(line.get("agreed","행 없음")))
        for line in result.stdout.splitlines():
            if any(s in line for s in ["자동 통과:", "빠진 결과 파일", "둘 다 받아들임 (같이 놓침", "대상: 두 모델"]):
                print("   "+line)


def main():
    parser = argparse.ArgumentParser(description="합의 감사 11월 30일 버전 검토")
    parser.add_argument("kit", nargs="?", type=Path,default=Path.cwd())
    args = parser.parse_args()
    root = args.kit.resolve()
    if not (root/"도구"/"common.py").exists():
        raise SystemExit("도구 폴더가 있는 agreement_audit 경로를 지정해 주세요.")
    mod = read_module(root)
    scan(root,mod)
    print("\n2. 가상의 좁은 PER 구간")
    rule={"kind":"T2","lo":19,"hi":20,"matched":"PER 19배 미만 또는 20배 이상 제외"}
    _, x=mod.twin_text(rule,"가상후보","in",2)
    print(f"19 이상 20 미만 구간에서 두 번째 안쪽 값 {mod.fmt(x)}배. 구간 안인가? {19<=float(mod.fmt(x))<20}")
    print("\n3. 누락 응답 재현 (전부 수용하는 가상 모델, 가상 문항 1개와 채움 문항 9개)")
    for missing in (None,"TW2","pd_base"):
        fixture(root,missing)
    print("실제 AI 및 실제 신고서 오류율을 측정한 결과가 아닙니다.")


if __name__=="__main__":
    main()
