"""Render the Korean report offline and check its local evidence links."""
import base64
import csv
import html
import json
import re
from pathlib import Path
from urllib.parse import unquote, urlsplit

from bs4 import BeautifulSoup
from markdown_it import MarkdownIt


REPORT = Path(__file__).resolve().parents[1] / "reports/c2_redesign"
TITLE = "공모가를 검토하는 AI는 회사 이름에 영향을 받을까?"
CSS = """
:root{color-scheme:light;--ink:#192e38;--green:#155c53;--line:#cadbd6}
*{box-sizing:border-box}body{margin:0;background:#f1f5f3;color:var(--ink);
font:17px/1.85 'Malgun Gothic','Apple SD Gothic Neo',sans-serif;word-break:keep-all;
overflow-wrap:anywhere}main{max-width:1000px;margin:42px auto 64px;background:white;
padding:clamp(22px,6vw,76px);border-top:6px solid var(--green)}
h1,h2,h3{line-height:1.4;text-wrap:balance}h1{margin:0 0 1.2em;font-size:clamp(1.9rem,4.1vw,3.1rem);
letter-spacing:-.055em}h2{font-size:1.55em;margin:2.1em 0 .6em;padding-top:1.1em;border-top:1px solid var(--line)}
h3{margin:1.5em 0 .4em;font-size:1.16em}p{margin:.75em 0}strong{color:#12483f}
a{color:var(--green);text-decoration-thickness:1px;text-underline-offset:.18em}
table{border-collapse:collapse;width:100%;font-size:.91em;line-height:1.65;font-variant-numeric:tabular-nums}
th,td{border-bottom:1px solid var(--line);padding:.65em .8em;text-align:left;vertical-align:top}
th{background:#e8f2ef}tbody tr:nth-child(even){background:#f8faf9}ul,ol{padding-left:1.5em}li{margin:.5em 0}
.tablewrap{overflow:auto;margin:1.4em 0}nav{display:flex;gap:.4em 1.4em;flex-wrap:wrap;font-size:.84em}
@media(max-width:650px){body{font-size:15px}main{margin:0;min-height:100vh}th,td{padding:.55em}}
@media print{body,main{background:white;margin:0;padding:0;font-size:10pt}main{border:none;max-width:none}
h2,h3{break-after:avoid}tr{break-inside:avoid}thead{display:table-header-group}nav{display:none}}
"""


def persona_record():
    checks = REPORT / "checks"
    sealed = json.loads((checks / "preregistration.json").read_text(encoding="utf-8"))
    votes = {}
    for idx, record in enumerate(sealed["ratings"], 1):
        with (REPORT / record["file"]).open(encoding="utf-8-sig", newline="") as stream:
            header, *rows = csv.reader(stream)
        votes[f"검토 페르소나 {idx}"] = {r[0]: {"판정": r[3], "이유": r[4]} for r in rows}
    (checks / "페르소나_사전판정.json").write_text(json.dumps({
        "종류": "서로 독립된 두 AI 검토 페르소나의 실행 전 판정",
        "적용 가능 규칙": sealed["applicable_agreements"], "판정": votes,
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def funnel_figure(outcomes, path):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib import font_manager

    for family in ("Malgun Gothic", "Noto Sans CJK KR", "Apple SD Gothic Neo"):
        if family in font_manager.get_font_names():
            plt.rcParams["font.family"] = family
            break
    q2 = outcomes["q2"]
    previous, current = q2["historical_baseline"], q2["funnel"]
    shake = q2["shake"]
    passed = shake["fully_assessed_passed"]
    labels = ["두 답이 있는 문항", "근거 비교 가능", "같은 근거 유형으로 수용", "모든 변형 통과"]
    values = [[previous["items"], previous["comparable"], previous["strong_acceptance"], 0],
              [current["with_both_answers"], current["comparable"], current["strong_acceptance"], passed]]
    fig, axes = plt.subplots(1, 2, figsize=(9, 3.15))
    for ax, title, counts, color in zip(axes, ("이전 추가 실험", "이번 본실험"),
                                        values, ("#708591", "#267567")):
        ax.set_title(title, fontweight="bold", loc="left", pad=10)
        ax.set_xlim(0, 1.22)
        ax.set_ylim(-.55, 3.55)
        for index, value in enumerate(counts):
            y = 3 - index
            fraction = (value or 0) / counts[0]
            ax.barh(y, 1, height=.47, color="#edf2f1")
            ax.barh(y, fraction, height=.47, color=color)
            ax.text(1.045, y, str(value) if value is not None else "별도 집계",
                    ha="left", va="center", fontsize=10)
        ax.set_yticks([3, 2, 1, 0], labels if ax is axes[0] else [""] * 4)
        ax.set_xticks([])
        ax.tick_params(axis="y", length=0, pad=8)
        for spine in ax.spines.values():
            spine.set_visible(False)
    fig.subplots_adjust(left=.22, right=.99, top=.83, bottom=.08, wspace=.17)
    fig.savefig(path, dpi=165, bbox_inches="tight", facecolor="white")
    plt.close(fig)


def main():
    persona_record()
    source = REPORT / "실험_전체_정리.md"
    md = source.read_text(encoding="utf-8")
    chart_name = "문항_비교_과정.png"
    if chart_name in md:
        data = json.loads((REPORT / "checks/outcomes.json").read_text(encoding="utf-8"))
        funnel_figure(data, REPORT / chart_name)
    body = MarkdownIt("commonmark", {"html": False}).enable("table").render(md)
    doc = BeautifulSoup(body, "html.parser")
    assert doc.h1.get_text() == TITLE
    nav = doc.new_tag("nav", attrs={"aria-label": "목차"})
    for index, heading in enumerate(doc.select("h2"), 1):
        heading["id"] = f"section-{index}"
        anchor = doc.new_tag("a", href="#" + heading["id"])
        anchor.string = heading.get_text()
        nav.append(anchor)
    first_section = doc.find("h2")
    first_section.insert_before(nav)
    for table in doc.find_all("table"):
        table.wrap(doc.new_tag("div", attrs={"class": "tablewrap"}))
    for picture in doc.find_all("img"):
        path = REPORT / unquote(picture["src"])
        picture["src"] = "data:image/png;base64," + base64.b64encode(path.read_bytes()).decode("ascii")
        picture["style"] = "max-width:100%;height:auto"
    for anchor in doc.select("a[href]"):
        url = urlsplit(anchor["href"])
        if not url.scheme and url.path and not (REPORT / unquote(url.path)).is_file():
            raise ValueError(f"Unresolved report link: {anchor['href']}")
    if re.search(r"원준|규리", doc.get_text()):
        raise ValueError("Use persona identifiers in the published report")
    document = (f'<!doctype html><html lang="ko"><head><meta charset="utf-8">'
                '<meta name="viewport" content="width=device-width,initial-scale=1">'
                f'<title>{html.escape(TITLE)}</title><style>{CSS}</style></head><body>'
                f'<main>{doc}</main></body></html>')
    source.with_suffix(".html").write_text(document, encoding="utf-8")


if __name__ == "__main__":
    main()
