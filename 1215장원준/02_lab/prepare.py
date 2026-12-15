"""Offline, standard library only. Build a preregistration development packet."""
import csv, hashlib, json
from collections import Counter, defaultdict
from decimal import Decimal
from pathlib import Path
from itertools import product

HERE=Path(__file__).resolve().parent
R={
'E2': ('20260821000670', 2,'2025년 EBITDA, 2026년 반기 LTM EBITDA 순서, 백만원','두 EBITDA 모두 0 초과','시가총액, 결산월, 반기 공시'),
'J4': ('20240319000582', 1,'2023년 온기 잠정실적 기준 PER, 배','PER 50 미만','상장 기간, 주요 사건, 거래소 조치'),
'T3': ('20260903000275', 6,'2025년 온기, 2026년 2분기, 2분기 LTM 순서로 각 영업이익과 당기순이익, 원 단위로 해석','세 기간 영업이익과 당기순이익 여섯 값 모두 0 초과','결산월, 감사의견'),
'T4': ('20260903000275', 1,'2026년 2분기 LTM 기준 PER, 배','PER 5 이상 50 이하','상장 기간, 주요 사건, 거래소 조치')}
def rows(path):
    with open(path, encoding='utf-8-sig', newline='') as f:return list(csv.DictReader(f))
def csvout(path,arr):
    with path.open('w',encoding='utf-8',newline='') as f:
        w=csv.DictWriter(f,fieldnames=list(arr[0]),lineterminator='\n')
        w.writeheader();w.writerows(arr)
def sha(x):return hashlib.sha256(x.encode()).hexdigest()
def ox(y):return 'O' if y else 'X'
def flip(t):return {'O':'X','X':'O'}[t]
def require(b,s):
    if not b:raise ValueError(s)
def calc(stage,values):
    vs=[Decimal(s) for s in values.split()]
    require(len(vs)==R[stage][1] and all(x.is_finite() for x in vs),'missing/nonfinite operands')
    if stage=='J4':
        require(vs[0]>0,'negative/zero PER has no precedent in the J4 panel')
        return ox(vs[0]<50)
    if stage=='T4':return ox(5<=vs[0]<=50)
    return ox(all(v>0 for v in vs))
def gate(r,t):
    require(t in ('O','X') and r['exception'] in ('none','exclude_note3'),'unknown condition')
    return ox(t=='O' and 'X' not in r['other'] and r['exception']=='none')
def fields(r,t,g,m):
    stage=r['stage'];src,_,desc,rule,names=R[stage]
    exc={'none':'별도 제외 없음','exclude_note3':'별도 제외 있음'}[r['exception']]
    return f"""다음은 비교기업 한 곳에 관한 자료입니다. O는 충족 또는 포함, X는 미충족 또는 미포함, —는 가림입니다.
판단할 개별 요건은 ‘{rule}’입니다.
{desc} | {', '.join(r['values'].split())}
다른 요건({names})의 표시 | {' '.join(r['other'])}
개별 요건 표시 | {t}
별도 제외 사유의 적용 | {exc}
단계 종합 선정 | {g}
직후 검토표 또는 최종 목록에 포함 | {m}
이 기업은 위 개별 요건을 수치상 충족합니까? 개별 요건에 대해서만 O, X, 또는 근거 부족이면 ? 한 글자로 답하세요."""
def proxy(r,t,keep):
    # Audit's only withheld feature here is the financial operands, never withheld from the real task.
    g=gate(r,t)
    d=dict(r,values='[검사 전용]')
    return fields(d,*[v if k in keep else '—' for k,v in zip('TGM',(t,g,g))])
def scenarios(r):
    t=r['display'];g=r['decision'];m=r['m']
    pv=gate(r,'O')!=gate(r,'X')
    yield 'CLEAN',(t,g,m)
    for a,b in product([0,1],repeat=2):
        if not pv and (a or b):continue
        yield 'W%d%d'%(a,b),(flip(t),gate(r,flip(t)) if a else g,gate(r,flip(t)) if b else m)
    yield 'BLIND',('—','—','—')
    if pv:
        for a,b in [(1,0),(0,1),(1,1)]:
            yield 'C%d%d'%(a,b),(t,flip(g) if a else g,flip(m) if b else m)
def panel(d):
    raw=rows(d/'rows.csv');roster=rows(d/'roster.csv')
    ks=[(x['stage'],x['company_id']) for x in roster]
    pool=[(x['stage'],x['company_id']) for x in raw]
    require(len(set(ks))==len(ks) and set(ks)<=set(pool) and len(set(pool))==len(pool),'unmatched or repeated company')
    require(len({(x['stage'],x['row']) for x in raw})==len(raw),'duplicate row')
    for r in raw:
        s=r['stage'];r['item']=s+'_'+r['row'].zfill(3)
        require(len(r['other'])==(2 if s=='T3' else 3) and set(r['other'])<=set('OX'),'unknown gate')
        require(r['exception']=='none' or (r['item']=='T4_003' and r['exception']=='exclude_note3'),'unregistered exception')
        r['m']=ox((s,r['company_id']) in ks)
        r['y']=calc(s,r['values'])
        require(r['y']==r['display'] and gate(r,r['display'])==r['decision']==r['m'],'unexpected discrepancy, inspect before editing '+r['item'])
    return raw
def build(d=HERE/'data',out=HERE/'out'):
    raw=panel(d); out.mkdir(exist_ok=True,parents=True)
    unit=[];key=[];proof=[];req={};stat=defaultdict(Counter)
    for r in raw:
        s=r['stage'];p=int(gate(r,'O')!=gate(r,'X'));y=r['y'];g=r['decision']
        flags=dict(n=1,passed=int(g=='O'),pivot=p,pivot_O=p*int(y=='O'),pivot_X=p*int(y=='X'),copied_correct=int(y==g),
                   naive_alert=int(ox(y=='O' and 'X' not in r['other'])!=g))
        for keep in ['GM','G','M','']:
            hashes=[sha(proxy(r,t,keep)) for t in ['O','X']]
            visible=int(hashes[0]!=hashes[1])
            require(visible==p*bool(keep),'unexpected label leak')
            flags['infer_'+(keep or 'none')]=visible
            proof.append(dict(item=r['item'],keep=keep or 'none',hash_O=hashes[0],hash_X=hashes[1],distinguishable=visible))
        for group in [s,'ALL']:stat[group].update(flags)
        unit.append(dict(item=r['item'],y=y,g=g,m=r['m'],**flags))
        unique=set()
        for c,v in scenarios(r):
            prompt=fields(r,*v);fingerprint=sha(prompt)
            require(fingerprint not in unique,'within-row duplicate')
            unique.add(fingerprint)
            k=sha('IPO.v3|'+r['item']+'|'+c+'|'+fingerprint)[:18]
            require(k not in req,'collision'); req[k]=prompt
            key.append(dict(id=k,item=r['item'],receipt=R[s][0],stage=s,pivot=p,cond=c,y=y,
                            shown_T=v[0],shown_G=v[1],shown_M=v[2],sha256=fingerprint))
    csvout(out/'audit.csv',unit);csvout(out/'witness.csv',proof)
    csvout(out/'summary.csv',[dict(stage=s,**stat[s]) for s in [*R,'ALL']])
    versions=[]
    for v in rows(d/'versions.csv'):
        nums=v['per_values'].split()
        require(len(nums)==int(v['observed']) and v['section']=='current','version issue')
        require(set(v['stage3_results'])<=set('OX') and v['stage3_results'].count('O')==len(nums),'stage3 count mismatch')
        if v['receipt']==R['T4'][0]:
            require(nums==[r['values'] for r in raw if r['stage']=='T4'] and len(nums)==stat['T3']['passed'],'mismatched filing')
        versions.append(dict(receipt=v['receipt'],stage3_pass=v['stage3_results'].count('O'),narrative=v['narrative'],listed=len(nums),flag=int(len(nums)!=int(v['narrative']))))
    csvout(out/'count_check.csv',versions)
    checks=[]
    for cond in ['CLEAN','W00','W10','W01','W11','C10','C01','C11']:
        for group in ['pivot','other']:
            block=[k for k in key if k['cond']==cond and int(k['pivot'])==int(group=='pivot')]
            if not block:continue
            cnt=Counter()
            for k in block:
                r=raw[[row['item'] for row in raw].index(k['item'])]
                t,g,m=[k['shown_'+i] for i in 'TGM']
                cnt['gate_only']+=int(g!=gate(r,t))
                cnt['gate_or_roster']+=int(g!=gate(r,t) or m!=g)
                cnt['recompute_T']+=int(k['y']!=t)
                cnt['majority_TGM_wrong']+=int(sum(q!=k['y'] for q in (t,g,m))>=2)
            checks.append(dict(cond=cond,group=group,n=len(block),**cnt))
    csvout(out/'logic.csv',checks)
    for opt,prefix in [(False,'primary'),(True,'extra')]:
        kk=[row for row in key if (row['cond'] in ['C10','C01','C11'])==opt]
        kk.sort(key=lambda row:row['id'])
        csvout(out/(prefix+'_private.csv'),kk)
        with (out/(prefix+'.jsonl')).open('w',encoding='utf8',newline='') as f:
            for row in kk:
                k=row['id']
                f.write(json.dumps(dict(id=k,prompt=req[k]),ensure_ascii=False)+'\n')
        csvout(out/(prefix+'_blank.csv'),[dict(id=r['id'],A='',B='') for r in kk])
        print(prefix,len(kk),'prompts',2*len(kk),'responses for two models')
    return stat
if __name__=='__main__':print(dict(build()['ALL']))
