"""Cross-check the revision with stored data only. Does not make any LLM or network calls."""
from pathlib import Path
from collections import Counter,defaultdict
from datetime import datetime
import csv,hashlib,json,re,subprocess,sys,os
from urllib.parse import unquote
HERE=Path(__file__).resolve().parent;BASE=HERE.parent;ROOT=BASE.parent
def folder(n):return next(BASE.glob(f'{n:02d}_*'))
def read(f):
    with f.open(encoding='utf-8-sig',newline='') as fp:return list(csv.DictReader(fp))
def j(f):return json.loads(f.read_text(encoding='utf-8-sig'))
def sha(f):return hashlib.sha256(f.read_bytes()).hexdigest()
def lines(f):return list(map(json.loads,f.read_text(encoding='utf-8-sig').splitlines()))
def save(p,x):
    with p.open('w',encoding='utf-8-sig',newline='') as fp:
        w=csv.DictWriter(fp,fieldnames=list(x[0]));w.writeheader();w.writerows(x)
def main(full=True):
    if sys.flags.optimize:raise ValueError('Assertions are required')
    record=[]
    def check(name,condition,details=''):
        if not condition:raise AssertionError(name+' '+str(details))
        record.append(dict(check=name,result='PASS',details=details))
    if full:
        jobs=[(4,'link_test.py'),(4,'followup_test.py'),(1,'gates.py'),(2,'재검산.py'),(3,'recheck.py'),(2,'연결검산.py'),(6,'plan_gate.py')]
        for d,job in jobs:
            result=subprocess.run([sys.executable,'-B','-X','utf8',str(folder(d)/job)],cwd=ROOT,encoding='utf8',capture_output=True)
            check('재실행 '+job,result.returncode==0,result.stderr[-1200:] if result.returncode else '완료')
    a,b,c,d,e,h=[folder(n) for n in range(1,7)]
    graph=j(a/'checks.json'); real=graph['actual']
    check('노출 분리와 선별 상태',[real[k] for k in ['queue','name_exclusion_ceiling','unassigned','eligible_verified']]==[15,10,15,0])
    check('최초본과 파생 판본',sum(real['unopened_metadata_versions'].values())==70 and real['web_rows_compared']==282)
    check('독립 검토와 잠금 반례',all(x['pass'] for x in graph['synthetic']),graph['synthetic_count'])
    check('실제 이중 검수는 미완료',not any(real['blank_template_finished_counts'].values()))
    requests=read(b/'requests.csv')
    check('실제 요청·토큰 대조',len(requests)==176 and [sum(int(x[k]) for x in requests) for k in ['tokens_in','tokens_out']]==[42956,352])
    check('원시 시도 중복 없음',len({(x['run_id'],x['id'],x['model_slot'],x['attempt']) for x in requests})==176)
    times=sum(float(v['seconds']) for v in read(b/'실측.csv'))
    check('실제 요청 총 시간',abs(times-891.2544)<.0001,round(times,4))
    audit=j(c/'검사결과.json');desc=audit['descriptive']
    check('코드별 분석 분모',audit['raw']==audit['ledger_match']==len(requests) and desc['items']==37 and desc['issues']==3)
    check('세 건 동일 가중과 행 합산',abs(desc['weighted_L']-100*(2/4+11/14+14/19)/3)<1e-6 and abs(desc['pooled_L']-2700/37)<1e-6)
    check('미정 처리 상태와 전이',audit['four_slot_cases']==1250 and [desc['n00'],desc['n01'],desc['n10'],desc['n11']]==[3,27,0,7])
    margins=read(b/'주변합경계.csv')
    check('정답층별 공동 오답의 상하한',len(margins)==4 and all(int(r['lower'])==int(r['upper'])==int(r['observed'])==max(0,int(r['A_wrong'])+int(r['B_wrong'])-int(r['n']))==min(int(r['A_wrong']),int(r['B_wrong'])) for r in margins))
    check('정답 방향별 독립 재검산',all(float(x['gap_pp'])==0 for x in read(c/'정답층_주변합.csv') if x['y']!='전체'))
    check('모의 검증과 확증 분리',audit['wilson']['audited']==576 and not audit['confirmatory'])
    tests=[]
    for kind in ('날짜','표현'):
        inputs=lines(b/(kind+'대조64_검토전.jsonl'))
        keys=read(b/('비공개_'+kind+'대조.csv'))
        text={x['id']:x['prompt'].splitlines() for x in inputs}
        check(kind+' 비공개 키와 입력 분리',len(text)==len(inputs)==len(keys)==64 and all(set(r)=={'id','prompt'} for r in inputs) and all(x['review']=='pending' and x['id'] in text for x in keys))
        paired=defaultdict(dict)
        for row in keys:paired[row['pair_id']][row['period']]=(text[row['id']],row['provisional_y'])
        def features(body):
            last=body[-1]
            return len(last),len(last.encode('utf8')),tuple(k for k,v in enumerate(last) if v.isspace())
        check(kind+' 질문 길이 및 동일 본문',len(paired)==32 and all(x['FY'][0][:-1]==x['LTM'][0][:-1] and features(x['FY'][0])==features(x['LTM'][0]) and x['FY'][0][-1]!=x['LTM'][0][-1] for x in paired.values()))
        ct=Counter(v['FY'][1]+v['LTM'][1] for v in paired.values())
        check(kind+' 방향 균형',ct=={'OO':8,'XX':8,'OX':8,'XO':8})
        tests.append({(p,t):v[t][0][:-1] for p,v in paired.items() for t in ('FY','LTM')})
    check('두 문체가 공유하는 수치와 도입문',tests[0]==tests[1])
    checks=read(d/'LINK_채점시험.csv')
    check('근거 검증과 허용안 재시험',len(checks)==30 and all(x['expected']==x['observed'] for x in checks))
    check('최초본 근거의 의도된 변경 수',sum(int(x['n'])for x in checks if x['case'].startswith('필드 변경'))==1768)
    inp=read(d/'LINK_개발질의.csv');allowed=lines(d/'LINK_개발검산전용.jsonl')
    check('LINK 허용 입력과 검산표 분리',set(inp[0])=={'query_id','receipt','stage','candidate','criterion'} and len(inp)==len(allowed)==136 and {x['query_id']for x in inp}=={x['query_id'] for x in allowed})
    catalog={x['anchor_id']:x for x in read(d/'LINK_근거위치.csv')}
    def trace(x):
        a=x['allowed'][0];ev=a['evidence']
        refs=ev['headers']+[v for k,v in ev.items() if k!='headers']
        return all(catalog[r]['receipt']==a['receipt'] and catalog[r]['member_sha']==a['file_sha'] for r in refs)
    check('근거 좌표가 같은 판본을 참조',len(catalog)==147 and all(trace(x) for x in allowed))
    f=j(d/'순위와사람_합성검산.json')
    check('순위 방향 반전 및 동점',f['tie_checks']==4008 and f['synthetic_rank']['10_first']['delta_pp']>0>f['synthetic_rank']['10_last']['delta_pp'])
    check('사람 목록·소실 검산',len(f['stopped_as_expected'])==19 and f['lost_example']['hit']==['0','2',None])
    pr=j(h/'등록점검.json')
    check('미잠금 계획의 확증 보류',all(not val['ready_for_review'] for val in pr['preflight'].values()) and len(pr['negative_tests'])>=149,len(pr['negative_tests']))
    if not full:return
    docs=sorted(BASE.rglob('*.md'))
    ids={f.stem for f in docs if f.stem!='README'}
    check('상세 설계 항목',ids=={f'{k}{i:02d}' for k,n in zip('ABCDEF',[3,3,2,3,4,2]) for i in range(1,n+1)},len(ids))
    links=[];broken=[]
    for p in docs:
        md=p.read_text(encoding='utf-8-sig')
        check(p.parent.name+' / '+p.name,len(re.findall(r'^# ',md,re.M))==1)
        for ref in re.findall(r'\]\(([^)]+)\)',md):
            if ref.startswith(('http:','https:','#')):continue
            f=(p.parent/unquote(ref.split('#')[0])).resolve();links.append(f)
            if not f.exists() or not f.is_relative_to(ROOT):broken.append(str(f))
    check('내부 파일 참조',not broken,broken or len(links))
    check('ZIP 없음',not list(BASE.rglob('*.zip')))
    save(HERE/'전체검산.csv',record)
    print('PASS',len(record),'documents',len(docs),'internal refs',len(links))
if __name__=='__main__':main('--quick' not in sys.argv)
