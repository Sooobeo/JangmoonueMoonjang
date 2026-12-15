"""Generate the fully offline Korean report from adjacent Markdown files and CSVs."""
from pathlib import Path
from bs4 import BeautifulSoup
from markdown_it import MarkdownIt
from urllib.parse import unquote
import csv,os,json,html
HERE=Path(__file__).resolve().parent
BASE=HERE.parent
def read(p):
    with p.open(encoding='utf-8-sig',newline='') as f:return list(csv.DictReader(f))
def folder(n):return next(BASE.glob(f'{n:02d}_*'))
M=MarkdownIt('commonmark',{'html':False}).enable('table')
documents={'home':BASE/'README.md'}
names={'home':'핵심 판단'}
categories=['표본과 정답','문항과 실행','분석과 표본 수','검색과 재검토','논문과 등록','통합 검증']
headings=[['표본과 노출','판본과 근거','독립 검토'],['표시 조합','기간 표현','실행과 비용'],['공동 오답 분석','검출력과 중단'],['근거 검색','재검토 순위','사람의 발견'],['문헌과 주장','HCLT','ASK','등록과 인계'],['전체 구조','반복 평가']]
for n,arr in enumerate(headings,1):
    letter='ABCDEF'[n-1]
    documents[letter]=folder(n)/'README.md';names[letter]=categories[n-1]
    for i,title in enumerate(arr,1):
        ref=f'{letter}{i:02d}';documents[ref]=folder(n)/(ref+'.md');names[ref]=title
by_path={v.resolve():k for k,v in documents.items()}
def render(key):
    p=documents[key]
    body=BeautifulSoup(M.render(p.read_text(encoding='utf-8-sig')),'html.parser')
    for a in body.find_all('a'):
        h=unquote(a['href'])
        if h.startswith(('http://','https://')):
            a['rel']='noopener noreferrer';a['target']='_blank';continue
        dest=(p.parent/h.split('#')[0]).resolve()
        if dest in by_path:a['href']='#'+by_path[dest]
        else:a['href']=Path(os.path.relpath(dest,BASE)).as_posix()
    for table in body.find_all('table'):
        table.wrap(body.new_tag('div',attrs={'class':'wide'}))
    return str(body)
css="""
:root{--ink:#172e39;--teal:#146659;--line:#dae3e5;--red:#b24c27}*{box-sizing:border-box}html{background:#f2f5f6;scroll-padding-top:12px}
body{margin:0;color:var(--ink);font:16px/1.84 'Malgun Gothic','Apple SD Gothic Neo',sans-serif;word-break:keep-all;overflow-wrap:anywhere}
header{background:#102e3a;color:white;border-top:5px solid #4ac3a8}
header>div,.page{max-width:1370px;margin:auto;padding:29px 4vw}
header h1{font-size:clamp(23px,3vw,35px);line-height:1.4;margin:7px 0}header p{margin:0;color:#b7d4dd;font-size:14px}
.eyebrow{font-size:12px;font-weight:700;letter-spacing:.14em;color:#7bdfc7}
.page{display:grid;grid-template-columns:200px minmax(0,1fr);gap:25px}aside{position:sticky;top:14px;height:calc(100vh - 33px);overflow:auto;padding-right:8px}a{color:#00695c;text-underline-offset:3px}nav a{display:block;text-decoration:none;font-size:14px;padding:4px 9px;color:#355562;border-radius:6px}nav a.group{margin-top:11px;color:#0b3f41;font-weight:700;border-top:1px solid #cbd9db;border-radius:0;padding-top:8px}nav a.active,nav a:hover{background:#164853;color:white;border-radius:6px}
article,.panel{background:white;border-radius:12px;padding:clamp(17px,3vw,38px);border:1px solid var(--line);margin-bottom:18px}
article h1{font-size:25px;line-height:1.5;margin-top:6px}article h2{font-size:20px;line-height:1.55;margin:32px 0 12px;color:var(--teal)}h3{font-size:17px}li{margin:5px 0}ul,ol{padding-left:24px}.note{font-size:13px;color:#4e6774}article b,article strong{color:#0a504c}article[hidden]{display:none}
.wide,pre{overflow:auto;max-width:100%;margin:18px 0}table{width:100%;border-collapse:collapse;font-size:14px;line-height:1.7;min-width:590px}th,td{padding:10px 12px;vertical-align:top;border-bottom:1px solid var(--line);text-align:left}th{color:#103f3b;background:#e9f4f1}th:first-child{min-width:98px}code{font:14px/1.7 Consolas,monospace;background:#f2f6f6;padding:2px 4px}pre{background:#f2f6f6;padding:15px}pre code{padding:0}
.next{display:flex;justify-content:space-between;gap:20px;border-top:1px solid var(--line);padding-top:20px;margin-top:36px;font-size:14px}
button,select{font:inherit;cursor:pointer;border:1px solid #b5c9ca;border-radius:7px;color:#124a4b;background:white;padding:5px 10px;font-size:14px}button[aria-pressed=true]{background:#125951;color:white;border-color:#125951}
.controls{display:flex;flex-wrap:wrap;gap:6px;align-items:center}.plotline{display:grid;grid-template-columns:100px minmax(0,1fr) 72px;gap:14px;align-items:center;margin:15px 0;font-size:14px}
.track{height:17px;background:#e5edee;border-radius:4px;overflow:hidden}.track div{height:100%;background:#24766b}.plotline.second .track div{background:#ba5834}
.panel h2{margin:0 0 10px;font-size:21px}.panel p{margin:.35em 0}.big{font-size:26px;font-weight:bold;color:var(--red)}#quick{display:none}
.tag{color:#146659;letter-spacing:.08em;font-weight:bold;font-size:13px}.box{border:1px solid #d5e8e3;background:#f4faf8;border-radius:8px;padding:10px 14px;margin:13px 0 0;font-size:14px}
@media(max-width:850px){.page{display:block;padding:10px}aside{position:static;height:auto;padding:0}nav{display:none}#quick{display:block;width:100%;margin:2px 0 12px;padding:10px}.plotline{grid-template-columns:80px minmax(0,1fr) 56px;gap:6px;font-size:13px}article h1{font-size:22px}article{font-size:15px}.panel h2{font-size:19px}header>div{padding:21px 15px}button{font-size:13px}}
@media print{html{background:white}header{background:white;color:#17333e}.page{display:block;padding:0}aside,nav,.next,.controls,#quick{display:none}article,article[hidden]{display:block!important;border:none;padding:0;break-before:page}#home{break-before:auto}table{min-width:0;font-size:10px}td,th{padding:5px}.wide{overflow:visible}tr{break-inside:avoid}body{font-size:12px}pre{white-space:pre-wrap}}
"""
script="""
const el=id=>document.getElementById(id)
function pick(key){
 const d=sets[key];const vals=d.slice(0,2)
 vals.forEach((p,i)=>{el('bar'+i).style.width=p+'%';el('value'+i).textContent=p.toFixed(2)+'%'})
 el('change').textContent='+'+(vals[1]-vals[0]).toFixed(2)+'%p'
 el('basis').textContent=d[2]
 document.querySelectorAll('[data-group]').forEach(b=>b.setAttribute('aria-pressed',b.dataset.group===key?'true':'false'))
}
function show(){
 const target=location.hash.slice(1);const current=el(target)?.tagName==='ARTICLE'?target:'home'
 document.querySelectorAll('article').forEach(x=>x.hidden=x.id!==current)
 el('plot').hidden=current!=='home'
 document.querySelectorAll('nav a').forEach(a=>a.classList.toggle('active',a.hash==='#'+current))
 el('quick').value=current
 document.title=el(current).querySelector('h1').textContent+' · 연구 설계'
 window.scrollTo(0,0)
}
el('quick').onchange=ev=>location.hash=ev.target.value
document.querySelectorAll('[data-group]').forEach(b=>b.onclick=()=>pick(b.dataset.group))
addEventListener('hashchange',show);pick('equal');show()
"""
def build():
    keys=list(documents);nav=[];opts=[];chapters=[]
    for i,key in enumerate(keys):
        short=f'{key}　{names[key]}' if key!='home' else names[key]
        nav.append(f'<a class="{"group" if len(key)==1 else "item"}" href="#{key}">{short}</a>')
        opts.append(f'<option value="{key}">{short}</option>')
        prev=keys[i-1] if i else keys[-1];nxt=keys[(i+1)%len(keys)]
        chapters.append(f'<article id="{key}"><div class="tag">{short}</div>{render(key)}<div class="next"><a href="#{prev}">← {names[prev]}</a><a href="#{nxt}">{names[nxt]} →</a></div></article>')
    margins=read(folder(2)/'주변합경계.csv')
    stats=read(folder(3)/'정답층_주변합.csv')
    sets={'equal':[float(x['J_pct'])for x in stats if x['y']=='전체']+['공시 3건에 같은 비중을 주는 주 분석이다.']}
    for k,q,note in [('all',None,'전체 행 합산은 7/37에서 34/37이다. 표가 큰 공시의 영향이 커진다.'),('yes','O','정답 O인 25행에서 A가 항상 틀렸다. 공동 오답은 B의 오답 수와 같다.'),('no','X','정답 X인 12행에서 B가 항상 틀렸다. 공동 오답은 A의 오답 수와 같다.')]:
        def rate(c):
            sub=[x for x in margins if x['cond']==c and (q is None or x['y']==q)]
            return 100*sum(int(x['observed']) for x in sub)/sum(int(x['n']) for x in sub)
        sets[k]=[rate('W00'),rate('W11'),note]
    plot="""<section id="plot" class="panel"><h2>주변 표시가 바뀔 때 두 모델의 공동 오답률</h2>
    <div class="controls"><button data-group="equal">발행 건 동일 가중</button><button data-group="all">행 합산</button><button data-group="yes">정답 O 행</button><button data-group="no">정답 X 행</button></div>
    <div class="plotline">개별만 틀림<div class="track"><div id="bar0"></div></div><b id="value0"></b></div>
    <div class="plotline second">셋 모두 틀림<div class="track"><div id="bar1"></div></div><b id="value1"></b></div>
    <div aria-live="polite"><span id="change" class="big"></span><p id="basis"></p></div>
    <div class="box">3개 공시 · 결정 행 37개 · 같은 계열 모델 2개 · 개발 실험<br>공동 오답이 늘었다. 모델 간 오류 상관이 증가했다고 판단할 수는 없다.</div>
    </section>"""
    txt='<!doctype html><html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>공시 검증 연구 상세 설계</title><style>'+css+'</style></head><body>'
    txt+='<header><div><div class="eyebrow">HCLT · ASK 2027　　 /　　 2026.12.15</div><h1>한국어 IPO 공시 검증 연구</h1><p>상세설계 17건　·　반복 평가 18건　·　연구팀 내부 검토본</p></div></header>'
    txt+='<div class="page"><aside><nav>'+''.join(nav)+'</nav><select id="quick" aria-label="설계서 이동">'+''.join(opts)+'</select></aside><main style="min-width:0">'+plot+''.join(chapters)+'</main></div>'
    txt+='<script>const sets='+json.dumps(sets,ensure_ascii=False)+';'+script+'</script></body></html>'
    (BASE/'00_개정설계.html').write_text(txt,encoding='utf-8')
if __name__=='__main__':build()
