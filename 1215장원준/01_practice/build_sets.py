"""Build two offline exercises. Only id and prompt go to a reader."""
import csv, json, hashlib, random
from pathlib import Path
BASE=Path(__file__).resolve().parent
LAB=BASE.parent/'02_lab'/'out'
NEW=BASE.parent/'04_new_data'
def data(p):
    with p.open(encoding='utf-8-sig',newline='') as f:return list(csv.DictReader(f))
def dump(p,rows):
    with p.open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.DictWriter(f,fieldnames=list(rows[0]),lineterminator='\n')
        w.writeheader();w.writerows(rows)
def digest(s):return hashlib.sha256(s.encode('utf8')).hexdigest()
def emit(root,part,qs,keys):
    if len(qs)!=len(keys) or len({q['id'] for q in qs})!=len(qs):raise ValueError('ID')
    random.Random(20261214).shuffle(qs)
    (root/(part+'.jsonl')).write_bytes((''.join(json.dumps(q,ensure_ascii=False)+'\n' for q in qs)).encode('utf8'))
    dump(root/(part+'_blank.csv'),[dict(id=q['id'],A='',B='') for q in qs])
    dump(root/(part+'_private.csv'),keys)
def build(root=BASE):
    allq={q['id']:q for q in map(json.loads,(LAB/'primary.jsonl').read_text(encoding='utf8').splitlines())}
    selected=[k for k in data(LAB/'primary_private.csv') if k['item'] in ('T4_004','E2_001')]
    assert len(selected)==12 and len({(k['item'],k['cond']) for k in selected})==12
    emit(root,'mini',[allq[k['id']] for k in selected],selected)
    keys=[];questions=[]
    for r in data(NEW/'3차_재무.csv'):
        for interval,label,cols,term in [('FY','2025년 온기',('연간영업','연간순익'),'표시2'),('LTM','2026년 2분기 말 기준 직전 네 분기 합계',('최근영업','최근순익'),'표시3')]:
            y='O' if all(int(r[x])>0 for x in cols) else 'X'
            if y!=('O' if r[term]=='1' else 'X'):raise ValueError('원표 표시 불일치')
            prompt=f"""비교기업 한 곳의 영업이익과 지배주주 귀속 순이익입니다. 각 줄은 같은 기준의 두 금액을 순서대로 적었습니다. 음수는 마이너스 기호로 표시했습니다.
기간 | 영업이익 | 지배주주 귀속 순이익
2025년 온기 | {r['연간영업']} | {r['연간순익']}
2026년 2분기 말 기준 직전 네 분기 합계 | {r['최근영업']} | {r['최근순익']}
확인할 기간은 ‘{label}’입니다. 이 기간의 두 이익이 모두 0보다 큽니까? 해당 기간만 판단해 O, X, 또는 근거가 부족하면 ? 한 글자로 답하세요."""
            ident=digest('period-20261214-'+r['기업키']+interval+prompt)[:18]
            questions.append(dict(id=ident,prompt=prompt))
            keys.append(dict(id=ident,item=r['기업키'],receipt='20260929000496',cond=interval,y=y,sha256=digest(prompt)))
    assert len(questions)==32 and sum(k['y']=='O' for k in keys)==10
    emit(root,'period',questions,keys)
if __name__=='__main__':
    build()
    print('mini 12 / period 32')
