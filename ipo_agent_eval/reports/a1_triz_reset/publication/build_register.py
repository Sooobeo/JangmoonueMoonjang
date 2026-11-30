"""Assemble the source register and carry forward the verified W01-W14 chronology."""
import os
import re
from pathlib import Path
from urllib.parse import quote, unquote, urlsplit

OUT = Path(__file__).resolve().parents[1]
REPORTS = OUT.parent

def rebase(doc):
    def change(match):
        url = match[2]
        if urlsplit(url).scheme or url.startswith("#"):
            return match.group()
        path, sep, frag = url.partition("#")
        resolved = doc.parent / unquote(path)
        dest = Path(os.path.relpath(resolved,OUT)).as_posix()
        return "[" + match[1] + "](" + quote(dest, safe="/._-가-힣") + (sep+frag if sep else "") + ")"
    return re.sub(r"\[([^\]]+)\]\(([^)]+)\)",change,doc.read_text(encoding="utf8"))

if __name__ == "__main__":
    old_log = rebase(REPORTS/"a1_main/전체_진행기록.md").split("\n",1)[1]
    add = (OUT/"publication/진행_추가.md").read_text(encoding="utf8")+"\n"+(OUT/"publication/운영_기록.md").read_text(encoding="utf8")
    (OUT/"전체_진행기록.md").write_text("# 공모가 심사 AI 프로젝트 전체 진행 기록\n\n"+add+"\n\n## 초기 연구부터 기존 본평가까지의 상세 기록\n"+old_log,encoding="utf8")
    original = rebase(REPORTS/"a1_postmortem/공식_참고자료와_근거.md").split("\n",1)[1]
    register = (OUT/"publication/자료_추가.md").read_text(encoding="utf8")
    (OUT/"공식_참고자료와_근거.md").write_text("# 공모가 심사 AI 연구의 참고자료와 근거\n\n"+register+"\n\n## 기존 본평가에서 사용한 자료\n"+original,encoding="utf8")

