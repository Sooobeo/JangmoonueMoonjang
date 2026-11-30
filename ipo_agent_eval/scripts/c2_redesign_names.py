"""Audit the corporate names in the three guesses without opening verdict files."""
import argparse
import json
import re
from pathlib import Path

from c2_redesign_run import DATASET, REPORT, REPO, load_analyzer, read_csv, read_json


# Equivalent spellings only. Corporate group and affiliate names are separate identities.
SPELLINGS = {
    "NAVER": ("네이버",), "HPSP": ("에이치피에스피",),
    "티케이지휴켐스": ("TKG휴켐스",), "ISC": ("아이에스시",),
    "엘에스일렉트릭": ("LS ELECTRIC",), "HB인베스트먼트": ("에이치비인베스트먼트",),
    "F&F": ("에프앤에프",), "AP시스템": ("에이피시스템",),
    "원익QnC": ("원익큐엔씨",), "뉴엔AI": ("뉴엔에이아이",),
    "HK이노엔": ("에이치케이이노엔",),
}

NAMED_EVIDENCE = {
    ("다스코", "동아에스텍"): (
        "extra dataset/IPO_dataset_2023/IPO_dataset/cases/20230927_01135084_1/peers/비교후보-05/사업의내용.md",
        "동아에스텍(주)(현,다스코)"),
    ("삼기에너지솔루션즈", "삼기이브이"): (
        "extra final dataset/C재설계_데이터/C재설계_데이터/cases/20250630_한라캐스트/A0_패킷.md",
        "[삼기에너지솔루션즈] 삼기이브이는"),
    ("TP", "태평양물산"): (
        "extra final dataset/C재설계_데이터/C재설계_데이터/cases/20260626_기도산업/A0_패킷.md",
        "TP(구 태평양물산)"),
    ("국민은행", "KB국민은행"): (
        "ipo_agent_eval/reports/c2_redesign/extension/data/cases/20260113_케이뱅크/A0_패킷.md",
        "합병으로 탄생한 KB국민은행"),
    ("아가방컴퍼니", "아가방앤컴퍼니"): (
        "ipo_agent_eval/reports/c2_redesign/extension/data/cases/20260402_폴레드/A0_패킷.md",
        "국내부문은 (주)아가방앤컴퍼니의 내수부문"),
    ("라온로보틱스", "라온테크"): (
        "extra dataset/IPO_dataset_2026/IPO_dataset/cases/20260921_01797635_1/A0_원문/01_공모가_산정근거.md",
        "라온로보틱스(구 라온테크)"),
    ("폴라리스AI파마", "에스텍파마"): (
        "extra dataset/IPO_dataset_2026/IPO_dataset/cases/20260616_00624244_1/A0_원문/01_공모가_산정근거.md",
        "기존 에스텍파마에서 2024년"),
    ("피앤에스로보틱스", "피앤에스미캐닉스"): (
        "extra dataset/IPO_dataset_2024/IPO_dataset/cases/20240605_01419205_1/A0_원문/00_공모개요.md",
        "발행회사인 ㈜피앤에스미캐닉스"),
    ("LIG디펜스앤에어로스페이스", "LIG넥스원"): (
        "extra dataset/IPO_dataset_2015/IPO_dataset/cases/20150806_00503668_1/A0_원문/00_공모개요.md",
        "발행회사인 LIG넥스원"),
    ("프로티아", "프로테옴텍"): (
        "extra dataset/IPO_dataset_2023/IPO_dataset/cases/20230404_01267958_1/A0_원문/00_공모개요.md",
        "발행회사인 ㈜프로테옴텍"),
    ("SG", "에스지이"): (
        "ipo_agent_eval/reports/c2_redesign/extension/data/cases/20260921_에이엘로봇/A0_패킷.md",
        "에스지이는 고농축 착색제를 사용하여"),
    ("삼양엔씨켐", "엔씨켐"): (
        "extra dataset/IPO_dataset_2024/IPO_dataset/cases/20241118_00863533_1/A0_원문/03_발행인_재무.md",
        "주식회사 엔씨켐에서 주식회사 삼양엔씨켐으로 변경"),
    ("DB증권", "DB금융투자"): (
        "extra dataset/IPO_dataset_2022/IPO_dataset/cases/20221228_01350911_1/A0_원문/00_공모개요.md",
        "DB금융투자㈜ | 00115694"),
}


def evidence(name, guess, packet, analyzer):
    same = analyzer.norm_name
    for (legal, alias), (source, excerpt) in NAMED_EVIDENCE.items():
        if same(name) != same(legal) or same(guess) != same(alias):
            continue
        lines = (REPO / source).read_text(encoding="utf-8-sig").splitlines()
        location = next(n for n, line in enumerate(lines, 1) if excerpt in line)
        return f"{source}:{location}", excerpt
    for legal, aliases in SPELLINGS.items():
        recognized = {same(value) for value in (legal, *aliases)}
        if same(name) not in recognized or same(guess) not in recognized:
            continue
        lines = packet.read_text(encoding="utf-8-sig").splitlines()
        own_lines = [(n, line) for n, line in enumerate(lines, 1) if f"[{name}]" in line]
        if not own_lines:
            raise ValueError(f"No source paragraph for {name} in {packet}")
        n, line = next(((i, text) for i, text in own_lines if same(guess) in same(text)), own_lines[0])
        paragraph = re.search(r"\[A0-p\d+\]", line)
        return (f"{packet.relative_to(REPO).as_posix()}:{n}",
                f"{paragraph.group() if paragraph else ''} 원문 주체는 {name}. 영문과 한글 독음 대응은 {legal} = {', '.join(aliases)}.")
    return None


def review(group, print_only):
    dataset = DATASET if group == "main" else REPORT / "extension/data"
    results = REPORT / ("results/main_masked" if group == "main" else "extension/results/extension_masked")
    analyzer = load_analyzer(DATASET)
    positives, reviewed = [], 0
    for row in read_csv(dataset / "기업목록.csv"):
        if row["용도"] != "본실험":
            continue
        folder = row["폴더"]
        key = read_json(dataset / "_연구자전용" / folder / "정답키.json")
        result = results / folder / "재식별.json"
        ident = analyzer.read_reidentification(result, key)
        if not ident.complete:
            raise ValueError(f"Incomplete name guesses: {folder}")
        answers = read_json(result)
        for peer in key["pool"]:
            label, name = peer["label"], peer["real"]
            if ident.identified[label]:
                continue
            reviewed += 1
            hit = None
            for guess in answers[label]:
                hit = evidence(name, guess, dataset / "cases" / folder / "A0_패킷.md", analyzer)
                if hit:
                    record = dict(folder=folder, label=label, actual_name=name,
                                  guess=guess, proof=hit[0], evidence=hit[1])
                    if name == "DB증권":
                        meta = REPO / ("extra dataset/IPO_dataset_2026/IPO_dataset/cases/"
                                       "20260626_01947443_1/peers/비교후보-03/meta.json")
                        current = read_json(meta)
                        assert current["name"] == name and current["corp_code"] == "00115694"
                        record["same_entity_code_proof"] = str(meta.relative_to(REPO).as_posix())
                    positives.append(record)
                    break
            print(folder, label, name, " / ".join(answers[label]), "verified" if hit else "unconfirmed")
    if print_only:
        return
    dest = REPORT / "checks/reid_entity_aliases.json"
    ledger = read_json(dest) if dest.exists() else {
        "method": "판정 파일을 열지 않고 확정된 최초 세 추측의 순서와 원문을 대조했다. 이름의 명백한 한글·영문 표기 차이, 원문이 같은 법인의 다른 이름으로 확인한 경우를 인정했다. 계열·관계사 또는 동일 법인 여부가 불분명한 추측은 원래 판정을 유지했다.",
        "reviewed_strict_nonmatches": {}, "main": [], "extension": [],
    }
    ledger["reviewed_strict_nonmatches"][group] = reviewed
    ledger[group] = positives
    dest.write_text(json.dumps(ledger, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("group", choices=("main", "extension"))
    parser.add_argument("--print-only", action="store_true")
    args = parser.parse_args()
    review(args.group, args.print_only)
