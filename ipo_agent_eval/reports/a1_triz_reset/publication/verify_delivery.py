from pathlib import Path
import hashlib, json, os, re, tempfile
from collections import Counter
from datetime import datetime, timezone
from zipfile import ZipFile
from urllib.parse import unquote, urlsplit
from lxml import etree as ET
from docx import Document
from pypdf import PdfReader
import sys
BASE=Path(__file__).resolve().parents[1]
ROOT=BASE.parents[1]
sys.path.insert(0,str(ROOT))
from reporting.submission_formats import parse,verify
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def validate():
    temp=Path(tempfile.gettempdir())/"ipo-triz-delivery"
    md_files=list(BASE.glob("*.md"))+[BASE/"발표/발표_구성과_대본.md"]
    invalid=[];local=0
    for f in md_files:
        txt=f.read_text(encoding="utf8"); assert "@@" not in txt,f
        for url in re.findall(r"\[[^\]]+\]\(([^)]+)\)",txt):
            url=unquote(url).partition("#")[0]
            if not url or urlsplit(url).scheme:continue
            local+=1
            dest=(f.parent/url).resolve()
            if not dest.exists() and dest!=BASE/"publication/검수.json":invalid.append((f.name,url))
    assert not invalid,invalid
    records={}
    for stem,group in [("제출용_보고서","main"),("공모가_검토_AI_사후분석","post")]:
        f=BASE/(stem+".md"); h=f.with_suffix(".html"); w=f.with_suffix(".docx")
        stats=verify(parse(f),h,w)
        render_dir=temp/("final-"+group)
        pagefiles=sorted(render_dir.glob("page-*.png"))
        pdf=next(render_dir.glob("*.pdf"))
        page_text=[pg.extract_text() for pg in PdfReader(pdf).pages]
        assert all(len(content.strip())>45 for content in page_text)
        stats["rendered_pages"]=len(page_text)
        assert len(pagefiles)==len(page_text)
        stats["page_leads"]=[next(s.strip() for s in content.splitlines() if s.strip() and not s.strip().isdecimal()) for content in page_text]
        template=ROOT/"reports"/("a1_main" if group=="main" else "a1_postmortem")/(stem+".docx")
        orig,final=Document(template),Document(w)
        attrs=["page_width","page_height","left_margin","right_margin","top_margin","bottom_margin"]
        assert all(getattr(orig.sections[0],k)==getattr(final.sections[0],k) for k in attrs)
        stats["original_template_sha256"]=sha(template)
        stats["template_page_geometry_matches"]=True
        stats["sha256"]={p.suffix:sha(p) for p in (f,h,w)}
        records[stem]=stats
    files=sorted(x.name for x in BASE.iterdir() if x.is_file())
    assert len(files)==8,files
    ppt=BASE/"발표/공모가_검토_AI_연구발표.pptx"
    with ZipFile(ppt) as z:
        slides=[n for n in z.namelist() if re.fullmatch(r"ppt/slides/slide\d+\.xml",n)]
        notes=[n for n in z.namelist() if re.fullmatch(r"ppt/notesSlides/notesSlide\d+\.xml",n)]
        assert len(slides)==len(notes)==len(json.loads((BASE/"publication/slides.json").read_bytes()))
        assert all(b"@@" not in z.read(n) for n in slides+notes)
    out={"utc":datetime.now(timezone.utc).isoformat(),"documents":records,"root_outputs":files,
         "local_links":local,"broken_links":invalid,"presentation":{"slides":len(slides),"notes":len(notes),"sha256":sha(ppt)},
         "historical_results_unchanged":sha(ROOT/"reports/a1_main/v1/analysis/results.json")=="236d44e250052d85e8b9ba34abb827140eaffb02c79051e977ffc0737c71efb7"}
    assert out["historical_results_unchanged"]
    get=lambda name:json.loads((BASE/name).read_bytes())
    past=get("experiment/paired.json")
    recent=get("natural/결과.json")
    timed=get("proxy/summary.json")
    assert get("publication/slides_validation.json")["finalSha256"]==out["presentation"]["sha256"]
    assert past["pairs_with_grades"]==4 and past["operating"]["material_total"]==3
    assert [past["operating"][arm]["found"] for arm in ("without","with_signal","rule")]==[2,2,0]
    assert sum(x["item_count"] for x in recent["records"])==47 and sum(x["comparable"] for x in recent["records"])==18
    assert [recent["groups"]["signal"]["arms"][a]["found"] for a in ("without","with","rule")]==[0,0,1]
    assert (timed["all_reviews_completed"],timed["all_reviews_timed"])==(19,18)
    out["statistical_crosscheck"]={"historical_operating_found":[2,2,0],"natural_signal_operating_found":[0,0,1],
              "arm_order":["without","with","rule"],"natural_items":47,"natural_comparable":18,
              "distinct_proxy_checks":19,"timed_proxy_checks":18}
    (BASE/"publication/검수.json").write_text(json.dumps(out,ensure_ascii=False,indent=2)+"\n",encoding="utf8")
    print({k:(v["native_word_tables"],v["rendered_pages"]) for k,v in records.items()})
if __name__=="__main__":validate()

