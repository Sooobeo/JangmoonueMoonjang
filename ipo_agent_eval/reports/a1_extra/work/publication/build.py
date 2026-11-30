"""Generate and verify the eight files for the additional IPO experiment."""

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path
from urllib.parse import unquote, urlsplit

from pypdf import PdfReader


PUBLICATION = Path(__file__).resolve().parent
OUTPUT = PUBLICATION.parents[1]
PROJECT = OUTPUT.parents[1]
SUMMARY = OUTPUT / "work/analysis/summary.json"
CORRECTION = OUTPUT / "work/analysis/grading_correction/results.json"
sys.path.insert(0, str(PROJECT))

from reporting.submission_formats import LINK, html_file, parse, render, verify, word_file


REPORTS = ("제출용_보고서", "공모가_검토_AI_사후분석")
NOTES = ("공식_참고자료와_근거", "전체_진행기록")
FORMATS = (".md", ".html", ".docx")


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def check_sources(output, link_base=None):
    checked = 0
    for stem in (*REPORTS, *NOTES):
        source = output / (stem + ".md")
        content = source.read_text(encoding="utf-8")
        if not content.startswith("# ") or "@@" in content:
            raise ValueError(f"Unfinished publication source: {source}")
        for _, href in LINK.findall(content):
            url = urlsplit(href)
            if url.scheme or not url.path:
                continue
            checked += 1
            if not ((link_base or source.parent) / unquote(url.path)).exists():
                raise FileNotFoundError(f"Broken Markdown link in {source.name}: {href}")
    return checked


def build(output, render_root=None, link_base=None):
    local_links = check_sources(output, link_base)
    records = {}
    for stem in REPORTS:
        md, html, docx = (output / (stem + extension) for extension in FORMATS)
        blocks = parse(md)
        html_file(blocks, html)
        word_file(blocks, docx, table_gap_pt=5)
        stats = verify(blocks, html, docx)
        if render_root is not None:
            rendered = render_root / stem
            if rendered.exists():
                raise FileExistsError(f"Rendering requires a fresh directory: {rendered}")
            render(docx, rendered)
            images = sorted(rendered.glob("page-*.png"))
            page_text = [page.extract_text().strip() for page in PdfReader(rendered / (stem + ".pdf")).pages]
            if not images or len(images) != len(page_text) or any(len(page) < 40 for page in page_text):
                raise ValueError(f"Missing or blank page in render: {docx}")
            stats["rendered_pages"] = len(images)
            stats["page_leads"] = [next(line for line in page.splitlines() if not line.strip().isdecimal())
                                   for page in page_text]
            stats["render_folder"] = str(rendered)
        records[stem] = stats

    expected = sorted([stem + suffix for stem in REPORTS for suffix in FORMATS] +
                      [stem + ".md" for stem in NOTES])
    actual = sorted(path.name for path in output.iterdir() if path.is_file())
    if actual != expected:
        raise ValueError(f"Unexpected final deliverables: {actual}")
    return {"documents": records, "local_links_verified": local_links,
            "deliverables_sha256": {name: sha256(output / name) for name in expected}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--render-root", type=Path, required=True)
    parser.add_argument("--output", type=Path, default=OUTPUT,
                        help="Use a separate folder for proof copies while checking publication-relative links")
    args = parser.parse_args()
    if not SUMMARY.is_file() or not CORRECTION.is_file():
        raise FileNotFoundError("The original analysis and corrected independent grades are required")
    supplied = json.loads(SUMMARY.read_text(encoding="utf-8"))
    if not isinstance(supplied, dict) or not supplied:
        raise ValueError("W14 summary must be a nonempty JSON object")
    output = args.output.resolve()
    render_root = args.render_root.resolve()
    stats = build(output, render_root, link_base=OUTPUT)
    stats["analysis_sha256"] = sha256(SUMMARY)
    stats["grading_correction_sha256"] = sha256(CORRECTION)
    verification = (PUBLICATION if output == OUTPUT else render_root) / "검수.json"
    verification.write_text(json.dumps(stats, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(stats, ensure_ascii=True, indent=2))


if __name__ == "__main__":
    main()
