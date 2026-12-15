"""Explore failure modes in RANK and HUMAN with fixtures only. Does not read the real model answers."""
from pathlib import Path
import csv, hashlib, itertools as it, random, json, importlib.util, unicodedata
from fractions import Fraction as F
from statistics import mean
from collections import defaultdict
from math import prod
HERE=Path(__file__).resolve().parent
RANK=HERE.parents[1]/'1215장원준/02_lab/ranking'
def require(ok,reason):
    if not ok:raise ValueError(reason)
def read(p):
    with p.open(encoding='utf-8-sig') as f:return list(csv.DictReader(f))
def seal(obj):return hashlib.sha256(json.dumps(obj,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()).hexdigest()
def binding(frame):
    """Map an opaque surrogate to exactly one (receipt, item) prior to ranking."""
    require(all(type(k)==str and k.strip() and len(v)==2 and all(type(f)==str and f.strip() for f in v) for k,v in frame.items()),'bad surrogate')
    require(len(set(tuple(x) for x in frame.values()))==len(frame),'same source twice')
    return seal(frame)
def list_digest(items):
    require(len(set(items))==len(items) and items,'empty or duplicate roster')
    return seal(sorted(items))
def build_u(frame,attempts):
    all_slots={(k,s) for k in frame for s in 'AB'};seen={}
    for a in attempts:
        require(a['study']=='natural' and a['trial_id']=='RANK' and a['target']=='T','wrong experiment')
        key=(a['id'],a['slot'])
        require(key in all_slots and key not in seen,'duplicate/foreign')
        require(a['verdict'] in ('accept','reject','conditional','hold','invalid','missing'),'not an endorsement')
        require(a['receipt']==frame[a['id']],'receipt mismatch')
        require(type(a['evidence_valid'])==bool,'bool')
        seen[key]=a['verdict']=='accept' and a['evidence_valid'] and bool(a['ref'].strip())
    require(all_slots==set(seen),'missing manifest slot')
    return sorted(k for k in frame if seen[k,'A'] and seen[k,'B'])
def distribute(xs,k,front):
    require(0<=k<=len(xs),'bad K')
    groups=defaultdict(list)
    for i,x in enumerate(xs):groups[(int(x is None)==int(front),x or 0)].append(i)
    ans=[F(0)]*len(xs);left=k
    for group in sorted(groups,reverse=True):
        place=groups[group];r=min(left,len(place));left-=r
        for i in place:ans[i]=F(r,len(place))
    require(sum(ans)==k,'K')
    return ans
def unknown_range(net,m,diffs):
    if m==0:return None,None
    ordered=sorted(diffs)
    scenarios=[(net+sum(order[:j]))/(m+j) for order in (ordered,ordered[::-1]) for j in range(len(ordered)+1)]
    return min(scenarios),max(scenarios)
def rank_trial(rows,gold,percent,front):
    ids=[x['item_id'] for x in rows]
    require(len(set(ids))==len(rows) and set(ids)==set(gold),'rank ids')
    require(all(v in ['match','conflict','unknown'] for v in gold.values()),'gold')
    n=len(ids); k=max(1,(n*percent+50)//100) if n else 0
    def parse(s,method):
        require(len(s)==8 and set(s)<=set('NY?' if method=='p8' else 'CM?'),'bad vector')
        if '?' in s:return None
        return sum(x!=y for x,y in zip('NNYYNNYY',s)) if method=='p8' else s.count('C')
    inputs=[[parse(x[m],m) for x in rows] for m in ('p8','r8')]
    a,b=[distribute(v,k,front) for v in inputs]
    status=[gold[i] for i in ids];m=status.count('conflict')
    pos=[i for i,t in enumerate(status) if t=='conflict']
    add=sum((max(a[i]-b[i],F(0)) for i in pos),F(0))
    drop=sum((max(b[i]-a[i],F(0)) for i in pos),F(0))
    diffs=[a[i]-b[i] for i,t in enumerate(status) if t=='unknown']
    lo,hi=unknown_range(add-drop,m,diffs)
    if m and len(diffs)<=12:
        brute=[(add-drop+sum(c))/(m+j) for j in range(len(diffs)+1) for c in it.combinations(diffs,j)]
        require((lo,hi)==(min(brute),max(brute)),'unknown extrema')
    flags=[]
    if not n:flags.append('empty')
    if not m:flags.append('no_conflict')
    if k==n:flags.append('exhaustive')
    if 'match' not in status:flags.append('no_match')
    if any(all(t is None for t in x) for x in inputs):flags.append('unscored')
    percent_value=lambda z:round(100*float(z),5) if z is not None else None
    return dict(n=n,k=k,confirmed=m,added=str(add),displaced=str(drop),gain=str(add-drop),
        delta_pp=percent_value((add-drop)/m if m else None),low_pp=percent_value(lo),high_pp=percent_value(hi),
        unidentified_masses=[str(sum((w[j] for j,v in enumerate(status) if v=='unknown'),F(0)))for w in [a,b]],flags=flags)
def summarize(sessions,seed=9208):
    # One row per session after clock/review adjudication, independent matched pairs.
    seen=set();groups=defaultdict(dict);bylist=defaultdict(list)
    for s in sessions:
        who=unicodedata.normalize('NFKC',s['who']).strip().casefold()
        require(who and who not in seen,'person reused');seen.add(who)
        require(s['method'] in ['P','R8'],'arm')
        key=s['list'],s['block']
        require(s['method'] not in groups[key],'pair invalid')
        require(all(type(s[f])==int and s[f]>=0 for f in ('max_hit','max_false')),'invalid maximum')
        require(type(s['lost'])==bool,'lost status')
        if s['lost']:require(s['hit'] is None and s['false'] is None,'lost encoded as zero')
        else:
            for field in ['hit','false']:
                require(type(s[field])==int and 0<=s[field]<=s['max_'+field],'invalid count')
        groups[key][s['method']]=s
    require(groups,'no list')
    for (lid,_),g in groups.items():
        require(set(g)=={'P','R8'},'incomplete pair')
        bylist[lid].append(g)
    require(all(len({(s['max_hit'],s['max_false'],list_digest(s['items']),s['rank_lock']) for g in gs for s in g.values()})==1 for gs in bylist.values()),'different list universe')
    seen_items=set()
    for gs in bylist.values():
        p=gs[0]['P']
        require(len(p['items'])>=p['max_hit']+p['max_false'] and bool(p['rank_lock']),'invalid list scope')
        require(not set(p['items'])&seen_items,'one item across lists')
        seen_items.update(p['items'])
    def endpoint(field):
        low=F(0);high=F(0);changes=[]
        for gs in bylist.values():
            wt=F(1,len(bylist)*len(gs))
            for pair in gs:
                def span(s):return (0,s['max_'+field]) if s['lost'] else (s[field],s[field])
                pl,pu=span(pair['P']);rl,ru=span(pair['R8'])
                low+=(pl-ru)*wt;high+=(pu-rl)*wt;changes.append((pl-ru)*wt)
        if any(s['lost'] for s in sessions):return [str(low),str(high),None]
        # Integer lattice avoids comparing nearly-equal floats in permutation tails.
        from math import lcm
        fac=lcm(*(v.denominator for v in changes))
        delta=[int(v*fac) for v in changes];observed=abs(sum(delta));b=len(delta)
        if 2**b<=10000:
            extreme=sum(abs(sum(a*x for a,x in zip(signs,delta)))>=observed for signs in it.product([1,-1],repeat=b))
            p=F(extreme,2**b)
        else:
            rng=random.Random(seed)
            extreme=sum(abs(sum(rng.choice([-1,1])*x for x in delta))>=observed for _ in range(10000))
            p=F(1+extreme,10001)
        return [str(low),str(high),str(p)]
    return dict(lists=len(bylist),blocks=len(groups),hit=endpoint('hit'),false=endpoint('false'))
def adjudicate(entries,t,roster):
    # Times are integer active seconds after subtracting the union of authorized pauses.
    seen=set();counts=defaultdict(int);list_digest(roster)
    for e in sorted(entries,key=lambda x:x['seconds']):
        require(type(e['sufficient']) is bool and e['item'] in roster,'invalid evidence or item')
        require(type(e['seconds'])==int and e['seconds']>=0,'negative time')
        if e['seconds']>t or not e['sufficient'] or e['item'] in seen:continue
        require(e['label'] in ('conflict','match','unknown'),'label')
        seen.add(e['item']);counts[e['label']]+=1
    return dict(counts)
def main():
    report={}; attacks=[]
    def block(label,fn):
        try:fn()
        except ValueError:attacks.append(label)
        else:raise AssertionError(label)
    base=read(RANK/'toy_path.csv');gold={x['item_id']:x['gold'] for x in read(RANK/'toy_gold.csv')}
    frame={k:'fixture' for k in gold}; trial=[dict(id=k,slot=s,verdict='accept',study='natural',trial_id='RANK',target='T',evidence_valid=True,ref='fixture',receipt='fixture') for k in frame for s in 'AB']
    bound={k:(v,k) for k,v in frame.items()}
    report['fixture_join_sha256']=binding(bound)
    block('double coding',lambda:binding(dict(bound,copy=bound['I01'])))
    require(binding(dict(bound,I01=('another','I01')))!=binding(bound),'version drift')
    require(len(build_u(frame,trial))==20,'U')
    for f,value in [('study','controlled'),('trial_id','H1'),('target','G'),('verdict','O'),('receipt','amended'),('evidence_valid','0')]:
        block('reject:'+f,lambda:build_u(frame,[dict(trial[0],**{f:value})]+trial[1:]))
    block('missing slot',lambda:build_u(frame,trial[:-1]))
    block('duplicate slot',lambda:build_u(frame,trial+trial[:1]))
    require(len(build_u(frame,[dict(t,verdict='hold') for t in trial]))==0,'empty U')
    require(len(build_u(frame,[dict(trial[0],evidence_valid=False)]+trial[1:]))==19,'citation excluded')
    paths={}
    mod=importlib.util.spec_from_file_location('old_ranking',RANK/'rank_path.py')
    old=importlib.util.module_from_spec(mod);mod.loader.exec_module(old)
    for n in [1,2,3,4,5]:
        for v in it.product([None,0,1],repeat=n):
            for k in range(n+1):
                for front in [True,False]:
                    ref=old.weights([None if a is None else [a] for a in v],k,front)
                    require(distribute(v,k,front)==ref,'tie reference')
    for p in [10,20]:
        for front in (False,True):paths[f'{p}_'+('first' if front else 'last')]=rank_trial(base,gold,p,front)
    report['synthetic_rank']=paths
    report['tie_checks']=sum((3**n)*(n+1)*2 for n in range(1,6))
    report['zero']=rank_trial([],{},10,False)
    require(rank_trial(base,dict.fromkeys(frame,'match'),10,False)['delta_pp'] is None,'zero conflicts')
    block('score duplicate',lambda:rank_trial(base+base[:1],gold,10,False))
    block('partial vector',lambda:rank_trial([dict(base[0],p8='NNYY')]+base[1:],gold,10,False))
    def pair(n):
        return [dict(who=f'{i}{m}',method=m,block=i,list='a' if i==0 else 'b',max_hit=4,max_false=7,
                 rank_lock='mock-lock-v1',items=[('a' if i==0 else 'b')+str(j) for j in range(11)],
                 lost=False,hit=2 if m=='P' else 1,false=0) for i in range(n) for m in ['P','R8']]
    report['synthetic_human']={str(n):summarize(pair(n)) for n in (2,5,6,14)}
    require(summarize(pair(5))['hit'][2]=='1/16' and summarize(pair(6))['hit'][2]=='1/32','sign flip')
    lost=pair(3);lost[0].update(hit=None,false=None,lost=True)
    report['lost_example']=summarize(lost)
    require(report['lost_example']['hit']==['0','2',None],'lost range')
    block('participant reused',lambda:summarize([dict(pair(2)[0],who=' 0r8 ')]+pair(2)[1:]))
    block('pair missing',lambda:summarize(pair(2)[:-1]))
    block('lost as zero',lambda:summarize([dict(lost[0],hit=0)]+lost[1:]))
    block('overcount',lambda:summarize([dict(pair(2)[0],hit=8)]+pair(2)[1:]))
    events=[dict(item=i,seconds=t,label=v,sufficient=c) for i,t,v,c in [('a',45,'conflict',False),('a',46,'conflict',True),
            ('a',61,'conflict',True),('b',90,'unknown',True),('c',120,'match',True),('d',121,'conflict',True)]]
    require(adjudicate(events,120,list('abcd'))=={'conflict':1,'unknown':1,'match':1},'time and duplicates')
    block('unregistered item',lambda:adjudicate(events,120,list('abc')))
    block('string classified as true',lambda:adjudicate([dict(events[0],sufficient='0')],120,list('abcd')))
    block('same size different list',lambda:summarize([dict(pair(2)[0],items=['foreign']+pair(2)[0]['items'][1:])]+pair(2)[1:]))
    block('different rank lock',lambda:summarize([dict(pair(2)[0],rank_lock='different')]+pair(2)[1:]))
    require(list_digest(['a','b'])==list_digest(['b','a']),'order insensitive')
    report['stopped_as_expected']=attacks
    report['fixture_sha256']={f:hashlib.sha256((RANK/f).read_bytes()).hexdigest() for f in ['toy_gold.csv','toy_path.csv','rank_path.py']}
    (HERE/'순위와사람_합성검산.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    print(paths,report['tie_checks'],len(attacks))
if __name__=='__main__':main()
