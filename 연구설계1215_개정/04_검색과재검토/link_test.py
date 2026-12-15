"""Exercise a strict LINK evaluator on previously used extracts and deliberate corruptions.
These are validation fixtures, not predictions from a retrieval system."""
from pathlib import Path
from decimal import Decimal
from collections import Counter
import csv, json,hashlib,re
HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]
SRC=ROOT/'연구검증1215/03_근거와문항'
def read(name):
    with (SRC/name).open(encoding='utf-8-sig',newline='') as f:return list(csv.DictReader(f))
def save(name,rows):
    with (HERE/name).open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.DictWriter(f,fieldnames=list(rows[0]));w.writeheader();w.writerows(rows)
def h(b):return hashlib.sha256(b).hexdigest()
def check(x,msg):
    if not x:raise ValueError(msg)
def validate_gold(allowed):
    if not allowed:return
    first=allowed[0]
    same=('receipt','file_sha','stage','candidate','criterion','period','scope','unit','numbers','y')
    check(first.get('stage') in cfg,'unsupported development format')
    _,headers,note,criterion,period,scope,unit=cfg[first['stage']]
    check((first.get('criterion'),first.get('period'),first.get('scope'),first.get('unit'))==(criterion,period,scope,unit),'stage context')
    require_roles={'headers','rule','row'} | ({'period_note'} if note else set())
    for option in allowed:
        check(all(k in option and option[k]==first[k] for k in same),'inequivalent alternatives')
        ev=option.get('evidence')
        check(type(ev)==dict and set(ev)==require_roles,'incomplete roles')
        check(isinstance(ev['headers'],list) and len(ev['headers'])==len(headers),'headers')
        refs=ev['headers']+[ev[r] for r in require_roles-{'headers'}]
        check(all(isinstance(v,str) and re.fullmatch('[0-9a-f]{64}',v) for v in refs),'bad anchor')
        check(len(refs)==len(set(refs)),'reused anchor for different roles')
def score(allowed,answer):
    """A successful positive must match ONE complete alternative, with no post-outcome supplement."""
    validate_gold(allowed)
    if answer is None:return 'missing'
    if not isinstance(answer,dict):return 'format'
    if answer.get('outcome')=='abstain':
        return ('absent_correct' if not allowed else 'abstain') if set(answer)=={'outcome'} else 'format'
    if not allowed:return 'unsupported'
    if answer.get('outcome')!='found':return 'format'
    if answer.get('forbidden') is not False:return 'leak'
    if answer.get('rank')!=1 or type(answer.get('rank'))!=int:return 'rank'
    fields=('receipt','file_sha','stage','candidate','criterion','evidence','period','scope','unit','numbers','y')
    possibilities=list(allowed)
    if set(answer)!=set(fields)|{'forbidden','rank','outcome'}:return 'format'
    for k in fields:
        possibilities=[a for a in possibilities if a[k]==answer[k]]
        if not possibilities:return k
    return 'pass'
def evaluate(ids,gold,pred):
    check(len(set(ids))==len(ids) and set(ids)==set(gold),'invalid universe')
    by={}
    for key,answer in pred:
        check(key in gold and key not in by,'unexpected/duplicate query')
        by[key]=answer
    return {i:score(gold[i],by.get(i)) for i in ids}
def dec(x):
    t=x.replace(',','')
    if t.startswith('('):t='-'+t[1:-1]
    return Decimal(t)
cfg={
'E2':(315,[317,318],None,'EBITDA','2025FY+2026H1_LTM','표 EBITDA','백만원'),
'J4':(1311,[1313],1320,'PER','2023FY_PROVISIONAL','연결지배지분','배'),
'T3':(515,[516],None,'영업·순익','2025FY+2026Q2_표기+2026Q2_LTM','표 영업·당기순익','부호 한정'),
'T4':(534,[536],546,'PER','2026Q2_LTM','표 PER','배')}
def run():
    docs={}
    for x in read('근거파일.csv'):
        b=(ROOT/x['path']).read_bytes()
        check(h(b)==x['sha256'],'extract changed')
        docs[x['receipt']]=(h(b),b.decode('utf-8-sig').splitlines())
    frames=[]; cases={}; audit=[];correct=[]; private=[]
    source=read('개발136_대조.csv')
    evidence_catalog={}
    for r in source:
        stage=r['stage'];num=int(r['source_line']);rcp=r['receipt'];sha,lines=docs[rcp]
        rule,head,note,criterion,period,scope,unit=cfg[stage]
        q=[c.strip() for c in lines[num-1].strip('|').split('|')]
        check(q[int(stage=='T3')]==r['candidate'],'candidate')
        if stage in ('J4','T4'):
            raw=[re.search(r'\(([\d.]+)',q[4])[1]]
        else:raw=q[3:5] if stage=='E2' else q[2:8]
        values=[dec(q) for q in raw]
        check(values==list(map(Decimal,r['numbers'].split())),'display units')
        expected=values[0]<50 if stage=='J4' else 5<=values[0]<=50 if stage=='T4' else min(values)>0
        check(r['y']==('O' if expected else 'X'),'incorrect y')
        def anchor(n):
            key=h((sha+'|'+str(n)+'|'+lines[n-1]).encode())
            evidence_catalog[key]=dict(anchor_id=key,receipt=rcp,member_sha=sha,line=n,raw_line_sha=h(lines[n-1].encode()))
            return key
        ev={'rule':anchor(rule),'headers':[anchor(v) for v in head],'row':anchor(num)}
        if note:ev['period_note']=anchor(note)
        # The KZ exclusion note concerns G and is not a required premise for the T question.
        query=h('|'.join([rcp,stage,r['candidate'],criterion]).encode())[:16]
        record=dict(receipt=rcp,file_sha=sha,stage=stage,candidate=r['candidate'],criterion=criterion,evidence=ev,
                    period=period,scope=scope,unit=unit,numbers=[str(x) for x in values],y=r['y'])
        frames.append(dict(query_id=query,receipt=rcp,stage=stage,candidate=r['candidate'],criterion=criterion))
        cases[query]=[record];private.append(dict(query_id=query,expected='positive',allowed=[record]))
        correct.append((query,dict(record,rank=1,outcome='found',forbidden=False)))
    ids=list(cases)
    check(len(ids)==136 and Counter(evaluate(ids,cases,correct).values())=={'pass':136},'fixtures')
    def case(title,expected,actual,n=1):
        check(expected==actual,title)
        audit.append(dict(case=title,expected=expected,observed=actual,n=n))
    case('개발 전사 기준선 재구성','pass','pass',136)
    for f,wrong in [('receipt','20260923000255'),('file_sha','z'),('candidate','다른회사'),('criterion','PBR'),
        ('scope','다른 범위'),('period','미지정'),('unit','천원'),('stage','다른 단계'),('numbers',[]),('evidence',{}),('y','?'),
        ('rank',2),('forbidden',True)]:
        error='leak' if f=='forbidden' else f
        subset=[(k,dict(v,**{f:wrong})) for k,v in correct]
        ct=Counter(evaluate(ids,cases,subset).values())
        check(ct=={error:136},f)
        case('필드 변경 '+f,error,next(iter(ct)),136)
    a,b=[v for k,v in correct if v['stage']=='J4' and v['numbers']==['30.46']]
    case('동일 PER 타사 근거 교체','evidence',score([a],dict(a,evidence=b['evidence'])))
    # Artificial substitute with SAME facts and complete roles. Never added to actual gold.
    alt=dict(a,evidence=dict(a['evidence'],rule=h(b'fixture-rule'),row=h(b'fixture-row')))
    mixed=dict(a,evidence=dict(a['evidence'],row=alt['evidence']['row']))
    case('서로 다른 허용안의 조각 혼합','evidence',score([a,alt],mixed))
    case('온전한 두 번째 허용안','pass',score([a,alt],alt))
    for bad,reason in [(dict(alt,period='other'),'다른 기간'),(dict(alt,evidence={'rule':h(b'x')}),'필수 역할 누락'),
                       (dict(alt,receipt='other'),'다른 판본'),(dict(alt,numbers=['30.45']),'다른 값'),
                       (dict(alt,evidence=dict(alt['evidence'],row=alt['evidence']['rule'])),'같은 좌표 중복')]:
        try:score([a,bad],bad)
        except ValueError:case('허용안 차단 '+reason,'blocked','blocked')
        else:raise AssertionError('invalid gold accepted')
    case('정답 없는 질의에 추측','unsupported',score([],a))
    case('정답 없는 질의에 보류','absent_correct',score([],dict(outcome='abstain')))
    case('통신누락을 부재 정답으로 인정하지 않음','missing',score([],None))
    case('기간 각주 누락','evidence',score([a],dict(a,evidence={k:v for k,v in a['evidence'].items() if k!='period_note'})))
    case('가림 뒤에 추가된 정답표','format',score([a],dict(a,label='O')))
    case('누락 행 분모 유지','missing',evaluate(ids,cases,correct[1:])[ids[0]])
    for typ,pred in [('duplicate',correct+[correct[-1]]),('foreign',correct+[('extra',a)])]:
        try:evaluate(ids,cases,pred)
        except ValueError:case(typ,'blocked','blocked')
        else:raise AssertionError('bad key')
    save('LINK_개발질의.csv',frames)
    save('LINK_근거위치.csv',list(evidence_catalog.values()))
    save('LINK_채점시험.csv',audit)
    (HERE/'LINK_개발검산전용.jsonl').write_text(''.join(json.dumps(x,ensure_ascii=False)+'\n' for x in private),encoding='utf-8')
    print('queries',len(ids),'anchors',len(evidence_catalog),'tests',len(audit),'mutated checks',136*13)
if __name__=='__main__':run()
