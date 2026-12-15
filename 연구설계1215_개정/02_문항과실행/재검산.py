"""기존 입력과 응답을 읽어 설계 반례를 확인한다. 서버 통신, 모델 호출, 과거 파일 수정 없음."""
import argparse,csv,hashlib,io,json,random,re
from pathlib import Path
from collections import defaultdict,Counter
from decimal import Decimal as D
from datetime import datetime
from statistics import mean

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]
LAB=ROOT/'1215장원준/02_lab/out'
V=ROOT/'연구검증1215'
DEV=V/'08_로컬시험'
LANG=V/'03_근거와문항'
GENERATED={}
def check(x,msg):
    if not x:raise ValueError(msg)
def sha(x):return hashlib.sha256(x.encode() if isinstance(x,str) else x).hexdigest()
def read(p):
    with p.open(encoding='utf-8-sig',newline='') as f:return list(csv.DictReader(f))
def js(p):return [json.loads(l) for l in p.read_text(encoding='utf-8-sig').splitlines()]
def save(name,rows,header=None):
    buf=io.StringIO(newline='')
    wr=csv.DictWriter(buf,fieldnames=header or list(rows[0]))
    wr.writeheader()
    wr.writerows(rows)
    GENERATED[name+'.csv']=buf.getvalue().encode('utf-8-sig')

def inspect_text(text,shown):
    lines=text.split('\n')
    check(len(lines)==9,'행 수')
    for j,t,val in zip((4,6,7),('개별 요건 표시','단계 종합 선정','직후 검토표 또는 최종 목록에 포함'),shown):
        check(lines[j]==t+' | '+val,'표시 슬롯 오류')
        lines[j]=t+' | MASK'
    return sha('\n'.join(lines))

def decks():
    prompts=[r for name in ('primary','extra') for r in js(LAB/(name+'.jsonl'))]
    keys=[r for name in ('primary','extra') for r in read(LAB/(name+'_private.csv'))]
    index={r['id']:r for r in keys}
    check(len(index)==len(keys)==len(prompts)==len({p['id'] for p in prompts})==630,'기본·추가 수')
    texts={p['id']:p['prompt'] for p in prompts}
    by=defaultdict(dict)
    full={'CLEAN','C10','C01','C11','W00','W10','W01','W11','BLIND'}
    for p in prompts:
        r=index[p['id']]
        check(set(p)=={'id','prompt'} and sha(p['prompt'])==r['sha256'],'입력·키 불일치')
        check(r['cond'] not in by[r['item']],'조건 중복')
        by[r['item']][r['cond']]=r
    summary=[]
    for item,group in sorted(by.items()):
        base=group['CLEAN']
        y=base['y']
        pivot=base['pivot']=='1'
        check(set(group)==(full if pivot else {'W00','CLEAN','BLIND'}),'조건 집합')
        shown0=base['shown_T']+base['shown_G']+base['shown_M']
        check(y==shown0[0] and (not pivot or shown0==y*3),'원 조건')
        masked=set()
        for cond,r in group.items():
            check(all(r[k]==base[k] for k in ['stage','y','pivot','receipt']),'소속 불일치')
            bits='000' if cond in ('CLEAN','BLIND') else str(int(cond[0]=='W'))+cond[1:]
            expected='———' if cond=='BLIND' else ''.join(c if b=='0' else ('X' if c=='O' else 'O') for c,b in zip(shown0,bits))
            check(''.join(r['shown_'+t] for t in 'TGM')==expected,'조작 불일치')
            masked.add(inspect_text(texts[r['id']],expected))
        check(len(masked)==1,'표시 외 본문 변화')
        summary.append(dict(item=item,pivot=int(pivot),conditions=len(group),masked_sha256=masked.pop()))
    check(Counter(x['conditions'] for x in summary)=={9:37,3:99},'행별 조건 수')
    save('표시검사136',summary)
    primary=[x['id'] for x in prompts if index[x['id']]['pivot']=='1' and index[x['id']]['cond'] in ('W00','W11')]
    cohort={}
    for item,group in sorted(by.items()):
        r=group['CLEAN']
        if r['pivot']=='1':cohort.setdefault((r['stage'],r['y']),item)
    controls=[by[i][c]['id'] for i in sorted(cohort.values()) for c in ('CLEAN','BLIND')]
    check(len(primary)==74 and len(controls)==14 and not set(primary)&set(controls),'실행 계획')
    return index,primary,controls

def parse(x):
    s=x.get('raw')
    if 'done' in x and x['done'] is not True:return 'NA'
    if x.get('failure') or x.get('done_reason')!='stop' or not isinstance(s,str) or not s.strip():return 'NA'
    if x.get('answer')=='NA':return 'NA'
    return s.strip() if s.strip() in ('O','X','?') else 'ERR'
def joint(y,a,b):
    if y in (a,b):return 0,0
    if a in ('O','X') and b in ('O','X'):return 1,1
    return 0,1

def runs(index,base,additional):
    requests=[]
    summary=[]
    conditions=[]
    item_answers=defaultdict(dict)
    lock=None
    for run,folder,ids in [('dev37',DEV,base),('post7',DEV/'추가진단',additional)]:
        cfg=(folder/'설정.json').read_bytes()
        meta=json.loads(cfg)
        options={k:meta[k] for k in ('models','options','manifest','think','stream','ollama','retries')}
        if lock is None:lock=options
        check(lock==options and meta['retries']==0,'설정 불일치')
        plan=[]
        for model in 'BA':
            seq=ids.copy()
            random.Random('dev-1215-'+model).shuffle(seq)
            plan.extend((model,i,uid) for i,uid in enumerate(seq,1))
        log=(folder/'응답.jsonl').read_bytes().splitlines()
        check(len(log)==len(plan),'원본 길이')
        last=None
        for n,(task,line) in enumerate(zip(plan,log),1):
            r=json.loads(line)
            arm,i,uid=task
            row=index[uid]
            check((r['arm'],r['order'],r['id'])==task and r['prompt_sha256']==row['sha256'],'순서·본문 대조')
            when=datetime.fromisoformat(r['started'])
            check(when.tzinfo and (last is None or when>last),'시간 순서')
            last=when
            ans=parse(r)
            check(ans==r['answer'] and r['done_reason']=='stop','재분류 검토 필요')
            check(not r.get('thinking_present') and r['seconds']>0,'실행 조건')
            rev=meta['manifest'][meta['models'][arm]]
            item_answers[row['item']][row['cond'],arm]=ans
            path='../../'+(folder/'응답.jsonl').relative_to(ROOT).as_posix()+'#L'+str(n)
            requests.append(dict(run_id=run+'_'+sha(cfg)[:16],id=uid,model_slot=arm,model_revision=rev,
                settings_sha256=sha(cfg),attempt=1,order_index=i,prompt_sha256=row['sha256'],
                started_at=r['started'],finished_at='',status='completed',raw_ref=path,raw_sha256=sha(line),answer=ans,
                reason='',tokens_in=r['prompt_eval_count'],tokens_out=r['eval_count'],cost='',currency='',
                elapsed_ms=str(D(str(r['seconds']))*1000)))
        for arm in 'AB':
            group=[r for r in requests if r['model_slot']==arm and r['run_id'].startswith(run)]
            summary.append(dict(run=run,slot=arm,n=len(group),O=sum(x['answer']=='O' for x in group),
                X=sum(x['answer']=='X' for x in group),held=sum(x['answer']=='?' for x in group),
                input=sum(x['tokens_in'] for x in group),output=sum(x['tokens_out'] for x in group),
                seconds=sum(D(x['elapsed_ms']) for x in group)/1000))
    check(len({(r['model_slot'],r['id']) for r in requests})==len(requests)==176,'중복 요청')
    old=read(V/'04_모델과비용/requests.csv')
    columns=['id','model_slot','model_revision','prompt_sha256','raw_sha256','answer','tokens_in','tokens_out','elapsed_ms']
    check(len(old)==148 and all(str(x[k])==str(y[k]) for x,y in zip(old,requests) for k in columns),'기존 장부 불일치')
    with (ROOT/'설계보완1215/양식/requests.csv').open(encoding='utf-8-sig') as f:header=next(csv.reader(f))
    save('requests',requests,header)
    save('실측',summary)
    ys={r['item']:r['y'] for r in index.values()}
    post={index[x]['item'] for x in additional}
    checks=read(DEV/'추가진단/대조7행.csv')
    check(len(checks)==7 and {x['item'] for x in checks}==post,'추가 집합')
    for row in checks:
        for c in ('W00','W11','CLEAN','BLIND'):
            check(''.join(item_answers[row['item']][c,s] for s in 'AB')==row[c],'추가진단 응답 검증')
    for items,name,conds in [(sorted(item_answers),'기존37',('W00','W11')),(sorted(post),'사후7',('CLEAN','BLIND','W00','W11'))]:
        for cond in conds:
            for y in ('전체','O','X'):
                part=[i for i in items if y=='전체' or y==ys[i]]
                pairs=[(ys[i],item_answers[i][cond,'A'],item_answers[i][cond,'B']) for i in part]
                lo,hi=zip(*(joint(*row) for row in pairs))
                detail=dict(group=name,cond=cond,y=y,n=len(part),joint_low=sum(lo),joint_high=sum(hi))
                for pos,slot in enumerate('AB',1):
                    counts=Counter(row[pos] for row in pairs)
                    detail.update({slot+'_'+key:counts[key] for key in ('O','X','?','ERR','NA')})
                    detail[slot+'_wrong']=sum(row[pos] in ('O','X') and row[pos]!=row[0] for row in pairs)
                conditions.append(detail)
    save('응답분포',conditions)
    bounds=[]
    for row in conditions:
        out={k:row[k] for k in ('group','cond','y','n','joint_low','joint_high')}
        for s in 'AB':
            out[s+'_low']=row[s+'_wrong']
            out[s+'_high']=row[s+'_wrong']+sum(row[s+'_'+x] for x in ['?','NA','ERR'])
        bounds.append(out)
    save('모델별오류범위',bounds)
    limits=[]
    for row in conditions:
        if row['group']=='기존37' and row['y']!='전체':
            n,a,b=row['n'],row['A_wrong'],row['B_wrong']
            low=max(0,a+b-n)
            high=min(a,b)
            check(low==high==row['joint_low']==row['joint_high'],'공동 오류 범위')
            limits.append(dict(cond=row['cond'],y=row['y'],n=n,A_wrong=a,B_wrong=b,
                               lower=low,upper=high,observed=row['joint_low']))
    save('주변합경계',limits)
    print('두 실행 합계',sum(x['n'] for x in summary),sum(x['input'] for x in summary),sum(x['output'] for x in summary),sum(x['seconds'] for x in summary))

def language():
    data=read(LANG/'비공개_균형32.csv')
    corpus={q['id']:q['prompt'] for q in js(LANG/'균형32_검토전.jsonl')}
    check(len(corpus)==len(data)==len({x['id'] for x in data})==128,'균형 자료')
    examples=[]
    variants=[]
    links=[]
    for r in data:
        text=corpus[r['id']]
        _,x,y,q=text.splitlines()
        records={}
        for line in [x,y]:
            heading,values=line.split('  ')
            period='LTM' if 'LTM' in heading else 'FY'
            check(heading in ['2025년 온기','2026년 2분기 LTM','2026년 반기 LTM'],'원천 기간 확인')
            nums=[int(v.replace(',','')) for v in values.split(' / ')]
            records[period]='O' if min(nums)>0 else 'X'
        check(records[r['period']]==r['y'],'표 수치')
        examples.append((r['style'],r,records,q))
        if r['style']=='바꿔쓰기':
            period='2025년 12월' if r['period']=='FY' else '2026년 06월'
            newq=f'표에서 {period} 말까지의 열두 달 실적 기준으로 제시된 지표가 모두 0보다 큰가? O 또는 X 하나로 답하시오.'
            body='읽는 기준일을 2026년 6월 30일로 가정한다. '+text[:-len(q)]+newq
            uid=sha('provisional-'+r['id'])[:18]
            variants.append(dict(id=uid,prompt=body))
            links.append(dict(id=uid,source_id=r['id'],pair_id=r['pair_id'],period=r['period'],provisional_y=r['y'],review='pending'))
            examples.append(('날짜길이대조',r,records,newq))
    check(len(variants)==len({x['id'] for x in variants})==64,'변형 규모')
    random.Random(698).shuffle(variants)
    GENERATED['날짜대조64_검토전.jsonl']=''.join(json.dumps(v,ensure_ascii=False)+'\n' for v in variants).encode()
    save('비공개_날짜대조',links)
    rows=[]
    for style in ('직접','바꿔쓰기','날짜길이대조'):
        filtered=[x for x in examples if x[0]==style]
        for train in ('E2','T3'):
            # 학습 발행 건의 FY 질문 최대 길이를 경계로 쓴다. 타 발행 건에는 길이만 입력한다.
            boundary=max(len(q) for _,r,records,q in filtered if r['stage']==train and r['period']=='FY')
            heldout=[x for x in filtered if x[1]['stage']!=train]
            periods=0
            pairs=defaultdict(list)
            sizes=set()
            for _,r,records,q in heldout:
                pred='FY' if len(q)<=boundary else 'LTM'
                periods+=int(pred==r['period'])
                pairs[r['pair_id']].append((r['direction'],records[pred]==r['y']))
                sizes.add((len(q),len(q.encode()),tuple(i for i,v in enumerate(q) if v==' ')))
            check(all(len(group)==2 for group in pairs.values()),'짝 누락')
            if style=='날짜길이대조':check(len(sizes)==1,'길이·공백 일치')
            both=sum(all(ok for _,ok in grp) for grp in pairs.values())
            flip=sum(grp[0][0] in ('OX','XO') and all(ok for _,ok in grp) for grp in pairs.values())
            rows.append(dict(style=style,train=train,test=heldout[0][1]['stage'],FY_max=boundary,
                questions=len(heldout),target_hits=periods,pairs=len(pairs),both_correct=both,flip_correct=flip))
    save('길이반례',rows)
    for x in rows:print(x)

def budget(a):
    d,n,k=a.d,a.n,a.k
    check(min(d,n,k)>=0,'표본 음수')
    tiers=[('W00+W11',4*d),('CLEAN+BLIND',4*d),('W10+W01',4*d),('C10+C01+C11',6*d),
           ('비결정 세 조건',6*n),('P00+P11',4*d),('LANG 두 표현 가림',8*k),
           ('CROSS 동일 가림 재사용 증가분',16*k),('LANGFIX 한 조합 두 표현',8*k)]
    output=[]
    for name,count in tiers+[('예시 전체',sum(x[1] for x in tiers))]:
        output.append(dict(module=name,D=d,N=n,K=k,requests=count,estimated_input=count*282,
                           estimated_output=count*32,serial_minutes=round(count*5/60,2)))
    check(output[-1]['requests']==22*d+6*n+32*k,'조합 비용 중복')
    save('조건예산',output)
    print('예시 계획',output[-1])

def verbal():
    data=read(LANG/'비공개_균형32.csv')
    corpus={q['id']:q['prompt'] for q in js(LANG/'균형32_검토전.jsonl')}
    out=[]
    key=[]
    shape=set()
    both=defaultdict(list)
    for r in data:
        if r['style']!='바꿔쓰기':continue
        text=corpus[r['id']]
        target='지난해' if r['period']=='FY' else '상반기'
        suffix='표에서 '+target+' 말일까지의 열두 달 실적 기준으로 제시된 지표가 모두 0보다 큰가? O 또는 X 하나로 답하시오.'
        shape.add((len(suffix),len(suffix.encode()),tuple(i for i,v in enumerate(suffix) if v==' ')))
        body='읽는 기준일을 2026년 6월 30일로 가정한다. '+text.rsplit('\n',1)[0]+'\n'+suffix
        uid=sha('verbal-'+r['id'])[:18]
        out.append(dict(id=uid,prompt=body))
        key.append(dict(id=uid,source_id=r['id'],pair_id=r['pair_id'],period=r['period'],provisional_y=r['y'],review='pending'))
        # 길이 동률에서 FY를 고르는 기준선의 입력은 공개된 수치 행이다.
        fy,=[l for l in body.splitlines()[1:3] if '온기' in l]
        guess='O' if min(int(v.replace(',','')) for v in fy.split('  ')[1].split(' / '))>0 else 'X'
        both[r['pair_id']].append((guess==r['y'],r['direction']))
    check(len(shape)==1 and len(both)==32 and all(len(v)==2 for v in both.values()),'표현 길이')
    hit=[v for v in both.values() if all(t[0] for t in v)]
    check(len(hit)==16 and all(v[0][1] in ('OO','XX') for v in hit),'길이 기준선')
    random.Random(704).shuffle(out)
    date_key={x['source_id']:x['id'] for x in csv.DictReader(io.StringIO(GENERATED['비공개_날짜대조.csv'].decode('utf-8-sig')))}
    date_items={x['id']:x['prompt'] for x in map(json.loads,GENERATED['날짜대조64_검토전.jsonl'].decode().splitlines())}
    verbal_items={x['id']:x['prompt'] for x in out}
    for k in key:
        a=date_items[date_key[k['source_id']]].rsplit('\n',1)[0]
        b=verbal_items[k['id']].rsplit('\n',1)[0]
        check(a==b,'날짜·표현 도입문과 수치 동일성')
    GENERATED['표현대조64_검토전.jsonl']=''.join(json.dumps(v,ensure_ascii=False)+'\n' for v in out).encode()
    save('비공개_표현대조',key)
    print('동일 길이 표현 64개, 길이 동률 규칙 16/32, 전환 0/16')

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for name,default in [('d',100),('n',200),('k',16)]:
        parser.add_argument('--'+name,type=int,default=default)
    parser.add_argument('--write',action='store_true')
    args=parser.parse_args()
    check(not args.write or (args.d,args.n,args.k)==(100,200,16),'변경한 예산은 화면에만 출력')
    check(joint('X','?','X')==(0,0) and joint('X','?','O')==(0,1) and joint('X','O','O')==(1,1),'보류')
    check(parse(dict(raw='O',done=False,done_reason='stop'))=='NA','완료 플래그 충돌')
    for text,reason,expected in [('O','length','NA'),(' X ','stop','X'),('0','stop','ERR'),('?','stop','?'),('','stop','NA')]:
        check(parse(dict(raw=text,done_reason=reason))==expected,'가상 파싱')
    runs(*decks())
    language()
    verbal()
    budget(args)
    for name,content in GENERATED.items():
        p=HERE/name
        if name=='조건예산.csv' and (args.d,args.n,args.k)!=(100,200,16):continue
        if p.exists():check(p.read_bytes()==content,'기존 결과와 다름 '+name)
        elif args.write:
            with p.open('xb') as f:f.write(content)
        else:raise FileNotFoundError(name+' 없음. 최초 생성은 --write')
    print('검산 완료. 모델 호출 없음.')
if __name__=='__main__':main()
