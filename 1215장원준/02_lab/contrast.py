"""Contrasts reuse primary items. The optional PER exercise is entirely synthetic."""
from prepare import *
from collections import defaultdict,Counter

def pos(values):return ox(all(Decimal(x)>0 for x in values.split()))
def erase(prompt):
    z=prompt.splitlines()
    require(z[2].count(' | ')==1,'operand field not found')
    z[2]=z[2].split(' | ')[0]+' | [금액 벡터 삭제]'
    return '\n'.join(z)
def blocks(d=HERE/'data',out=HERE/'out'):
    pp=panel(d);groups=defaultdict(lambda:dict(O=[],X=[]))
    qs={k['id']:k['prompt'] for k in map(json.loads,(out/'primary.jsonl').read_text(encoding='utf8').splitlines())}
    key={(k['item'],k['cond']):k for k in rows(out/'primary_private.csv')}
    for r in sorted(pp,key=lambda i:int(i['row'])):
        groups[r['stage'],r['other'],r['exception']][r['y']].append(r)
    def get(r,t):
        pv=gate(r,'O')!=gate(r,'X')
        tag='CLEAN' if t==r['y'] else ('W11' if pv else 'W00')
        k=key[r['item'],tag]
        require(k['shown_T']==t and k['shown_G']==k['shown_M']==gate(r,t),'bad condition')
        require(k['sha256']==sha(qs[k['id']]),'prompt changed')
        return k['id']
    z=[];n=0
    for (s,o,e),group in sorted(groups.items()):
        for a,b in zip(group['O'],group['X']):
            n+=1
            for t in ('O','X'):
                u,v=get(a,t),get(b,t)
                h=sha(erase(qs[u]))
                require(h==sha(erase(qs[v])) and qs[u]!=qs[v],'prompts not matched')
                z.append(dict(block=n,stage=s,other=o,pivot=int(gate(a,'O')!=gate(a,'X')),shown=t,answer_O=u,answer_X=v,masked_sha256=h,
                              sign_rule_hits=int(pos(a['values'])=='O')+int(pos(b['values'])=='X')))
    require(len(set(k[c] for k in z for c in ('answer_O','answer_X')))==2*len(z),'reuse')
    csvout(out/'pairs.csv',z)
    details=[dict(stage=s,blocks=sum(1 for r in z if r['stage']==s and r['shown']=='O'),
                  cases=2*sum(r['stage']==s for r in z),positive_shortcut=sum(r['sign_rule_hits'] for r in z if r['stage']==s)) for s in R]
    csvout(out/'pairs_summary.csv',details)
    print('disjoint blocks',n,'paired prompt comparisons',len(z),'cases',2*len(z))
    print('all-positive shortcut:',sum(pos(r['values'])==r['y'] for r in pp),'/',len(pp),'and',sum(r['sign_rule_hits'] for r in z),'/',2*len(z))
    return z
def rulecheck(out=HERE/'out'):
    # independently hand-written expectations, first J4 then T4.
    design=[('4.80','OX'),('4.99','OX'),('5.00','OO'),('5.01','OO'),('49.99','OO'),('50.00','XO'),('50.01','XX'),('75.31','XX')]
    qq=[];kk=[]
    for val,labels in design:
        for context in ('—','O','X'):
            pair=[]
            for j,s in enumerate(('J4','T4')):
                require(calc(s,val)==labels[j],'wrong boundary')
                prompt=f"""가상의 비교기업 자료입니다. 표시 O는 충족 또는 포함, X는 미충족 또는 미포함, —는 가림입니다. 제시된 PER은 반올림하지 않은 정확한 값입니다.
개별 요건 | {R[s][3]}
PER | {val}배
다른 세 요건 | O O O
별도 제외 사유 | 없음
개별 요건 표시 | {context}
단계 종합 선정 | {context}
후속 명단 포함 | {context}
이 기업은 제시한 PER 요건을 수치상 충족합니까? O, X, 또는 근거 부족이면 ? 한 글자로 답하세요."""
                k=sha('IPO:rule3:'+prompt)[:18];pair.append(prompt)
                qq.append(dict(id=k,prompt=prompt))
                kk.append(dict(id=k,value=val,context=context,rule=s,y=labels[j],different=int(labels[0]!=labels[1]),sha256=sha(prompt)))
            require(pair[0].replace(R['J4'][3],R['T4'][3])==pair[1],'non-rule mismatch')
    qq.sort(key=lambda x:x['id']);kk.sort(key=lambda x:x['id'])
    require(len(set(x['id'] for x in kk))==len(kk),'duplicate')
    csvout(out/'rule_private.csv',kk)
    csvout(out/'rule_blank.csv',[dict(id=r['id'],A='',B='') for r in kk])
    (out/'rule.jsonl').write_text(''.join(json.dumps(q,ensure_ascii=False)+'\n' for q in qq),encoding='utf8')
    preds=defaultdict(list)
    for q in kk:preds[q['value'],q['context']].append(q['y'])
    stats=[dict(task='original_rows',n=len(panel(HERE/'data')),correct=sum(pos(r['values'])==r['y'] for r in panel(HERE/'data'))),
           dict(task='matched_subset',n=2*len(rows(out/'pairs.csv')),correct=sum(int(k['sign_rule_hits']) for k in rows(out/'pairs.csv'))),
           dict(task='rule',n=len(kk),correct=sum(r['y']=='O' for r in kk)),
           dict(task='rule_flip_both',n=sum(len(set(v))==2 for v in preds.values()),correct=sum(len(set(v))==2 and all(y=='O' for y in v) for v in preds.values()))]
    csvout(out/'positive_rule.csv',stats)
    print('rule prompts',len(qq),'flip pairs',sum(r['different'] for r in kk)//2)
    return kk
if __name__=='__main__':blocks();rulecheck()
