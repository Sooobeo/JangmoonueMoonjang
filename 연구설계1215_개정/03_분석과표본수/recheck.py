"""Offline audit of saved 176 response records and synthetic edge cases. Standard library only."""
from pathlib import Path
from collections import defaultdict, Counter
from fractions import Fraction as F
from hashlib import sha256
from itertools import product
from statistics import NormalDist
import csv, json, math, random
HERE=Path(__file__).resolve().parent
PROJECT=HERE.parents[1]
LAB=PROJECT/'1215장원준/02_lab/out'
OLD=PROJECT/'연구검증1215/08_로컬시험'
ARMS='AB'
VALID={'O','X','?','ERR','NA'}
def csvread(p):
    with p.open(encoding='utf-8-sig',newline='') as f:return list(csv.DictReader(f))
def stream(p):return [json.loads(x) for x in p.read_text('utf-8-sig').splitlines()]
def write(name,data):
    with (HERE/name).open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.DictWriter(f,fieldnames=list(data[0]));w.writeheader();w.writerows(data)
def check(ok,label):
    if not ok:raise ValueError(label)
def parse(r):
    s=(r.get('raw') or '').strip()
    if r.get('failure') or r.get('done',True) is not True or r.get('done_reason')!='stop' or not s:return 'NA'
    return s if s in ('O','X','?') else 'ERR'
def one(y,z):return (int(z in 'OX' and z!=y),int(z!=y))
def joint(y,ab):
    check(y in ('O','X') and len(ab)==2 and all(z in VALID for z in ab),'invalid outcome')
    a,b=(one(y,z) for z in ab)
    return (a[0]*b[0],a[1]*b[1])
def compare(y,a,b):
    al,ah=joint(y,a);bl,bh=joint(y,b)
    return bl-ah,bh-al
def mean(seq):
    z=list(seq);return sum(z,F(0))/len(z)
def pp(x):return round(100*float(x),6)
def group(rows,k):
    v=defaultdict(list)
    for r in rows:v[r[k]].append(r)
    return v
def load_entries(keys,entries):
    seen={}
    for r in entries:
        k=(r['id'],r['arm'])
        check(r['id'] in keys and r['arm'] in ARMS and k not in seen,'bad or duplicate id')
        check(r['prompt_sha256']==keys[r['id']]['sha256'],'prompt hash')
        v=parse(r)
        check(v==r['answer'],'recorded parse')
        seen[k]=v
    return seen
def leftjoin(keys,entries):
    """keys map one blinded request ID to metadata. Each ID has exactly A and B slots."""
    seen=load_entries(keys,entries)
    missing=[(id_,m) for id_ in keys for m in ARMS if (id_,m) not in seen]
    result=[dict(issue=r['receipt'],item=r['item'],cond=r['cond'],y=r['y'],
                 ans=tuple(seen.get((id_,m),'NA') for m in ARMS)) for id_,r in keys.items()]
    return result,missing
def source():
    prompts=stream(LAB/'primary.jsonl')
    p={r['id']:r['prompt'] for r in prompts}
    check(len(p)==len(prompts),'duplicate prompt')
    labels=[r for r in csvread(LAB/'primary_private.csv') if r['pivot']=='1' and r['cond'] in ['W00','W11','CLEAN','BLIND']]
    keyed=group(labels,'item')
    check(len(keyed)==37 and len(labels)==148,'pivot scope')
    chosen={}
    for item,rs in sorted(keyed.items()):
        z=rs[0]
        chosen.setdefault((z['stage'],z['y']),item)
        check(len(rs)==4 and len({(r['receipt'],r['stage'],r['y']) for r in rs})==1 and len({r['cond'] for r in rs})==4,'paired condition')
        y=z['y'];f='X' if y=='O' else 'O'
        for r in rs:
            marks=''.join(r['shown_'+m] for m in 'TGM')
            check(marks=={'W00':f+y+y,'W11':f*3,'CLEAN':y*3,'BLIND':'—'*3}[r['cond']],'marks')
            check(sha256(p[r['id']].encode()).hexdigest()==r['sha256'],'prompt label hash')
    allrows=[];trace=[]
    for control,file in [(False,OLD/'응답.jsonl'),(True,OLD/'추가진단/응답.jsonl')]:
        ks=[r for r in labels if (r['cond'] in ('W00','W11') if not control else r['cond'] in ('CLEAN','BLIND') and r['item'] in chosen.values())]
        keys={r['id']:r for r in ks}
        check(len(keys)==len(ks)==(14 if control else 74),'key count')
        obj=stream(file);expanded,missing=leftjoin(keys,obj)
        check(not missing,'saved archive does not match expected 176 records')
        trace.append(dict(source=str(file.relative_to(PROJECT).as_posix()),n=len(obj),sha256=sha256(file.read_bytes()).hexdigest()))
        allrows.extend(expanded)
    return allrows,set(chosen.values()),trace
def crosscheck_ledger():
    folder=HERE.parent/'02_문항과실행'
    ledger=csvread(folder/'requests.csv')
    by_ref={r['raw_ref']:r for r in ledger}
    check(len(ledger)==len(by_ref)==176,'request references')
    used=set();runs=set();keys=set()
    for p in [OLD/'응답.jsonl',OLD/'추가진단/응답.jsonl']:
        cfg=(p.parent/'설정.json').read_bytes()
        settings=json.loads(cfg)
        for n,line in enumerate(p.read_bytes().splitlines(),1):
            ref='../../'+p.relative_to(PROJECT).as_posix()+'#L'+str(n)
            x=by_ref[ref];r=json.loads(line)
            used.add(ref);runs.add(x['run_id'])
            key=(x['run_id'],x['id'],x['model_slot'],x['attempt'])
            check(key not in keys and x['attempt']=='1' and x['status']=='completed','attempt')
            keys.add(key)
            check(x['id']==r['id'] and x['model_slot']==r['arm'] and x['answer']==parse(r) and int(x['order_index'])==r['order'],'slot')
            check(x['raw_sha256']==sha256(line).hexdigest() and x['prompt_sha256']==r['prompt_sha256'],'line or prompt hash')
            check(x['settings_sha256']==sha256(cfg).hexdigest() and x['model_revision']==settings['manifest'][settings['models'][r['arm']]],'settings or manifest')
    check(set(by_ref)==used and len(runs)==2,'distinct runs')
    return len(used)
def combine(rows):
    result=[]
    for (issue,item),values in keyed_rows(rows).items():
        d={s['cond']:s for s in values if s['cond'] in ('W00','W11')}
        check(len(d)==2,'expected paired inputs')
        a,b=d['W00'],d['W11']
        check(a['y']==b['y'],'gold mismatch')
        result.append(dict(issue=issue,item=item,cluster='',y=a['y'],a=a['ans'],b=b['ans']))
    return result
def keyed_rows(rows):
    g=defaultdict(list);used=set()
    for s in rows:
        k=(s['issue'],s['item'],s['cond'])
        check(k not in used,'duplicate row');used.add(k)
        g[k[:2]].append(s)
    return g
def verify_rows(rows):
    check(bool(rows),'no eligible rows')
    known={};items=set()
    for r in rows:
        k=(r['issue'],r['item'])
        check(all(k) and k not in items,'duplicate issue-item')
        items.add(k)
        check(known.setdefault(k[0],r['cluster'])==r['cluster'],'cluster conflict')
        compare(r['y'],r['a'],r['b'])
def summary(rows,scope):
    verify_rows(rows)
    byissue=group(rows,'issue')
    def stat(g):
        return [mean(compare(r['y'],r['a'],r['b'])[i] for r in g) for i in (0,1)]
    raw=stat(rows);issue=[stat(g) for g in byissue.values()]
    trans=Counter();full=[]
    for r in rows:
        x,z=(joint(r['y'],r[k]) for k in ('a','b'))
        trans[str(x[0])+str(z[0]) if x[0]==x[1] and z[0]==z[1] else '?']+=1
        if all(c in ('O','X') for c in r['a']+r['b']):full.append(r)
    complete=group(full,'issue')
    return dict(scope=scope,issues=len(byissue),items=len(rows),**{'n'+k:trans[k] for k in ['00','01','10','11','?']},
        complete=len(full),empty_complete_issues=len(byissue)-len(complete),
        complete_pp=pp(mean(stat(q)[0] for q in complete.values())) if complete else '',
        weighted_L=pp(mean(x[0] for x in issue)),weighted_H=pp(mean(x[1] for x in issue)),pooled_L=pp(raw[0]),pooled_H=pp(raw[1]))
def totals(rows,scope,condition):
    z=[r for r in rows if r['cond']==condition];issues=group(z,'issue')
    def rates(fn):return pp(mean(mean(fn(r) for r in g) for g in issues.values()))
    v=dict(scope=scope,condition=condition,issues=len(issues),n=len(z))
    for i,model in enumerate(ARMS):
        for token in ('O','X','?','ERR','NA'):v[model+'_'+token]=sum(r['ans'][i]==token for r in z)
        for j,side in enumerate('LH'):
            v[model+'_wrong_'+side]=sum(one(r['y'],r['ans'][i])[j] for r in z)
            v[model+'_weighted_'+side]=rates(lambda r:one(r['y'],r['ans'][i])[j])
            v[model+'_only_weighted_'+side]=rates(lambda r:one(r['y'],r['ans'][i])[j]*(1-one(r['y'],r['ans'][1-i])[1-j]))
    for j,side in enumerate('LH'):
        v['J_'+side]=sum(joint(r['y'],r['ans'])[j] for r in z)
        v['J_weighted_'+side]=rates(lambda r:joint(r['y'],r['ans'])[j])
    for k in ('00','10','01','11','?'):v['error_pair_'+k]=0
    for r in z:
        e=''.join(str(int(t!=r['y'])) for t in r['ans']) if all(t in ('O','X') for t in r['ans']) else '?'
        v['error_pair_'+e]+=1
    return v
def margins(rows):
    """Use within-issue complete four-slot rows. Distinguish composition and dependence."""
    report=[]
    for y in ['전체','O','X']:
        matched=[r for r in rows if (y=='전체' or r['y']==y) and all(z in ('O','X') for z in r['a']+r['b'])]
        for k,cond in [('a','W00'),('b','W11')]:
            pieces=[]
            for i,g in sorted(group(matched,'issue').items()):
                n=len(g)
                a,b=(sum(r[k][j]!=r['y'] for r in g) for j in (0,1))
                j=sum(joint(r['y'],r[k])[0] for r in g)
                low=max(0,a+b-n);high=min(a,b)
                check(low<=j<=high,'intersection')
                if y!='전체':check(low==high,'degenerate margin')
                pieces.append([F(x,n) for x in (a,b,j,low,high)]+[F(a*b,n*n),F(j*n-a*b,n*n)])
            values=[pp(mean(t)) for t in zip(*pieces)]
            report.append(dict(y=y,cond=cond,issues=len(pieces),complete_rows=len(matched),
                **dict(zip(['A_pct','B_pct','J_pct','min_J_pct','max_J_pct','product_pct','gap_pp'],values))))
    return report
def bounds(rows,B=5000,level=950,seed=1215):
    """Diagnostic only. CIs are disabled unless at least two verified cluster labels are supplied."""
    verify_rows(rows)
    groups=group(rows,'cluster')
    if '' in groups or len(groups)<2:return {'decision':'산출 보류'}
    check(B>=1 and level in [950,975,990],'interval spec')
    ag=[]
    for _,group_ in sorted(groups.items()):
        series=group(group_,'issue')
        ag.append((len(series),*[sum(mean(compare(r['y'],r['a'],r['b'])[j] for r in q) for q in series.values()) for j in (0,1)]))
    g=len(ag);rng=random.Random(seed)
    def ratio(s):
        n,l,h=map(sum,zip(*s))
        return l/n,h/n
    boot=[ratio([ag[rng.randrange(g)] for _ in range(g)]) for _ in range(B)]
    l,h=(sorted(x[i] for x in boot)[(B*a+1999)//2000-1] for i,a in enumerate([1000-level,1000+level]))
    loo=[ratio(ag[:i]+ag[i+1:]) for i in range(g)]
    return dict(g=g,low=pp(l),high=pp(h),loo_min=pp(min(a for a,b in loo)),loo_max=pp(max(b for a,b in loo)),
        decision='증가' if l>0 and all(a>0 for a,b in loo) else '감소' if h<0 and all(b<0 for a,b in loo) else '방향 미확정')
def calibrate(issues,target,smoothing):
    """Expected effect under discordant-pair log odds tilt. issues=(n, new, resolved), not observed pooled totals."""
    check(bool(issues),'empty calibration')
    for n,a,b in issues:check(n>0 and a>=0 and b>=0 and a+b<=n,'bad transition')
    q=[(a+b)/n for n,a,b in issues]
    p=[(a+smoothing)/(a+b+2*smoothing) if a+b else .5 for n,a,b in issues]
    low=sum(x*(1 if y==1 else -1) for x,y in zip(q,p))/len(q)
    high=sum(x*(-1 if y==0 else 1) for x,y in zip(q,p))/len(q)
    if low==high==target:return dict(min_pp=pp(low),max_pp=pp(high),status='고정값 일치·이동 식별불가',lambda_=None,recovered=pp(low))
    if not low<target<high:return dict(min_pp=pp(low),max_pp=pp(high),status='이동 불가',lambda_=None,recovered=None)
    def f(t):
        def shift(y):
            if y in (0,1):return y
            z=math.log(y/(1-y))+t
            return 1/(1+math.exp(-z)) if z>=0 else math.exp(z)/(1+math.exp(z))
        return sum(x*(2*shift(y)-1) for x,y in zip(q,p))/len(q)
    l,h=-100.,100.
    check(f(l)<target<f(h),'bracket')
    for _ in range(100):
        t=(l+h)/2
        if f(t)<target:l=t
        else:h=t
    check(abs(f(t)-target)<1e-10,'calibration')
    return dict(min_pp=pp(low),max_pp=pp(high),status='수학적 이동 가능',lambda_=round(t,6),recovered=pp(f(t)))
def examples():
    def mock(name,deltas):
        return [dict(issue=str(i),item=str(j),cluster=cl,y='O',a=('X','X') if z=='-' else ('O','O') if z!='?' else ('NA','ERR'),
                     b=('X','X') if z=='+' else ('O','O') if z!='?' else ('?','NA'))
                for i,(cl,cells) in enumerate(deltas) for j,z in enumerate(cells)]
    cases=[('한묶음',[('c','+'),('c','-')],(0,0,'산출 보류')),
           ('전부미정',[('c','?'),('d','?')],(-100,100,'방향 미확정')),
           ('완전행소실',[('c','?'),('d','+')],(0,100,'방향 미확정')),
           ('가중역전',[('c','+'),('d','+'),('e','-----')],(33.333333,33.333333,'방향 미확정')),
           ('한묶음집중',[('c','+'),('c','+'),('c','+'),('d','-')],(50,50,'방향 미확정')),
           ('전부증가',[('c','+'),('d','+'),('e','+')],(100,100,'증가')),
           ('전부감소',[('c','-'),('d','-'),('e','-')],(-100,-100,'감소')),
           ('양방향상쇄',[('c','+-'),('d','-+')],(0,0,'방향 미확정'))]
    out=[]
    for name,deltas,expected in cases:
        m=mock(name,deltas)
        x=summary(m,name);z=bounds(m)
        check((x['weighted_L'],x['weighted_H'],z['decision'])==expected,name)
        if name=='가중역전':check(x['pooled_L']<0,'reversal')
        if name=='한묶음집중':check(z['loo_min']==-100 and z['loo_max']==100,'cluster weighting')
        out.append(dict(**x,boot_low=z.get('low',''),boot_high=z.get('high',''),loo_min=z.get('loo_min',''),loo_max=z.get('loo_max',''),diagnostic=z['decision']))
    tests=0
    for y,a,b,c,d in product('OX',sorted(VALID),sorted(VALID),sorted(VALID),sorted(VALID)):
        vals=[int(z!=y and w!=y)-int(x!=y and t!=y) for x,t,z,w in product(*[v if v in ('O','X') else 'OX' for v in (a,b,c,d)])]
        check(compare(y,(a,b),(c,d))==(min(vals),max(vals)),'completion bounds')
        tests+=1
    def throws(f):
        try:f()
        except ValueError:return True
        return False
    check(throws(lambda:verify_rows([m[0],m[0]])),'duplicate rejection')
    check(throws(lambda:verify_rows([m[0],dict(m[1],cluster='invalid')])),'cluster mismatch')
    check(parse(dict(raw='O',done_reason='length'))=='NA' and parse(dict(raw='O입니다',done_reason='stop'))=='ERR','parser')
    check(parse(dict(raw='O',done=False,done_reason='stop'))=='NA','done conflict')
    check(throws(lambda:load_entries({'x':{'sha256':'a'}},[dict(id='x',arm='A',prompt_sha256='b')])),'unverified hash')
    keys={c:dict(receipt='z',item='r',cond=c,y='O',sha256='abc') for c in ['W00','W11']}
    one_call=dict(id='W00',arm='A',prompt_sha256='abc',answer='O',raw='O',done_reason='stop')
    check(throws(lambda:leftjoin(keys,[one_call,one_call])),'duplicate answer')
    data,missing=leftjoin(keys,[one_call])
    m=summary(combine(data),'partial')
    check(len(missing)==3 and (m['weighted_L'],m['weighted_H'])==(0,100),'left join missing')
    data,missing=leftjoin(keys,[])
    m=summary(combine(data),'all')
    check(len(missing)==4 and (m['weighted_L'],m['weighted_H'])==(-100,100),'all missing')
    return out,tests
def wilson(k,n):
    z=NormalDist().inv_cdf(.975)
    mid=k+z*z/2
    half=z*math.sqrt(k*(1-k/n)+z*z/4)
    return (mid-half)/(n+z*z),(mid+half)/(n+z*z)
def audit_power():
    src=OLD.parent/'05_검출력'
    summaries=[];count=0
    for filename in ['설계민감도.csv','독립시드재검.csv','15묶음_추가진단.csv','16묶음_추가진단.csv']:
        for v in csvread(src/filename):
            g,n,d=map(int,[v['clusters'],v['studies'],v['delta_pp']])
            pos,neg=int(v['positive']),int(v['negative'])
            k=pos+neg if not d else pos if d>0 else neg
            l,h=wilson(k,n)
            test=h<=.05 if d==0 else l>=.8
            needed=g+(2*((g+4)//5) if v['scenario'] in ('집중','복합') else 0)
            check(needed==int(v['issues']) and n==2000 and k==int(v['events']),'legacy counts')
            check(round(100*l,4)==float(v['wilson_low']) and round(100*h,4)==float(v['wilson_high']),'legacy interval')
            check(test==(v['check']=='PASS') and 100*k/n==float(v['rate_pct']),'legacy decision')
            count+=1
            if int(v['seed'])==8191215 and float(v['level'])==97.5 and (g==15 or g==144):
                summaries.append(dict(file=filename,scenario=v['scenario'],g=g,issues=needed,delta=d,events=k,n=n,
                    rate_pct=round(100*k/n,3),lower_pct=round(100*l,4),upper_pct=round(100*h,4),
                    within_15=int(needed<=15),rate_gate=int(test)))
    check(len(summaries)==24,'selected scenarios')
    n=2000
    return summaries,dict(audited=count,n=n,max_false=max(k for k in range(n+1) if wilson(k,n)[1]<=.05),
        min_correct=min(k for k in range(n+1) if wilson(k,n)[0]>=.8),false_100_upper_pct=pp(wilson(100,n)[1]))
def main():
    rs,ids,trace=source();h=combine(rs)
    check(len(h)==37 and len(ids)==7 and bounds(h)['decision']=='산출 보류','development cohort')
    groups=group(h,'issue')
    parts=[summary(h,'개발전체')]
    tr=[]
    for name,q in sorted(groups.items()):
        s=summary(q,name);parts.append(s)
        tr.append((s['items'],s['n01'],s['n10']))
        parts.append(summary([x for x in h if x['issue']!=name],'제외_'+name))
    parts.extend(summary([r for r in h if r['y']==y],'정답_'+y) for y in 'OX')
    controls=[r for r in rs if r['item'] in ids]
    checks=[totals(rs,'주비교',c) for c in ['W00','W11']]+[totals(controls,'사후7행',c) for c in ['W00','W11','CLEAN','BLIND']]
    check((parts[0]['n01'],parts[0]['n10'],parts[0]['weighted_L'])==(27,0,67.418546),'transition')
    check((checks[-1]['J_L'],checks[-1]['J_H'])==(0,2),'blind')
    examples_,n=examples()
    calibration=[]
    for name,counts in [('개발3건',tr),('가상20%',[(20,2,2)]),('가상상쇄',[(8,3,0),(8,0,3)]),('가상무전이',[(20,0,0)])]:
        for s in [0,.5]:
            for target in [0,.05,-.05,.2,.65,.7]:
                c=calibrate(counts,target,s)
                calibration.append(dict(case=name,smoothing=s,target_pp=pp(target),**c))
    check(sum(r['status']=='수학적 이동 가능' for r in calibration if r['case']=='개발3건' and r['smoothing']==.5)==5,'smoothed')
    check(all(r['lambda_'] is None for r in calibration if r['case']=='개발3건' and r['smoothing']==0),'raw')
    check(all(r['recovered'] is None for r in calibration if r['case']=='가상20%' and r['target_pp']>=20),'open endpoints')
    power,thresholds=audit_power()
    audited=crosscheck_ledger()
    write('정답층_주변합.csv',margins(h))
    for name,data in [('발행건_전이.csv',parts),('조건별_오류.csv',checks),('합성_반례.csv',examples_),('이동_가능범위.csv',calibration),('원응답_해시.csv',trace),('기존모의_재검산.csv',power)]:
        write(name,data)
    audit=dict(raw=sum(z['n'] for z in trace),ledger_match=audited,four_slot_cases=n,synthetic_cases=len(examples_),descriptive=parts[0],
        calibration_cases=len(calibration),wilson=thresholds,development_interval=bounds(h)['decision'],confirmatory=False)
    (HERE/'검사결과.json').write_text(json.dumps(audit,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(audit)
if __name__=='__main__':main()
