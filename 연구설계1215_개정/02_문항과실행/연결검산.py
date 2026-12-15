"""01, 02, 03의 기존 집계와 재개 시도 규약을 대조한다. 읽기 전용."""
import csv,json,hashlib
from pathlib import Path
from collections import Counter
from 재검산 import HERE,ROOT,read,check,parse

A=HERE.parent/'01_표본과정답'
C=HERE.parent/'03_분석과표본수'

def chosen(rows):
    # 같은 plan_id · id · slot에서 자동 재시도 0회인 가상 검산.
    attempted=[x for x in rows if x['attempt']>0]
    check(len(attempted)<=1,'중복 실제 시도')
    if not attempted:return 'NA'
    x=attempted[0]
    check('done' in x and x['done_reason'] and not (x['done'] is False and x['done_reason']=='stop'),'완료 상태 충돌')
    return parse(x)

def cases():
    empty=dict(attempt=0)
    success=dict(attempt=1,done=True,done_reason='stop',raw='O')
    check(chosen([empty,success])=='O' and chosen([empty])=='NA','미실행 중복')
    for sample in ([success,success],[dict(success,done=False)]):
        try:chosen(sample)
        except ValueError:pass
        else:raise AssertionError('중복 또는 완료 상태 충돌이 탐지되지 않음')

def audit():
    a=json.loads((A/'checks.json').read_text(encoding='utf-8-sig'))['actual']
    checks=read(HERE/'표시검사136.csv')
    stage=Counter(x['item'].split('_')[0]+('_pivot' if x['pivot']=='1' else '_control') for x in checks)
    check(stage==a['development_counts'] and len(checks)==a['masked_join'],'정답 검산 단계와 어긋남')
    rows=read(HERE/'응답분포.csv')
    post=next(x for x in rows if x['group']=='사후7' and x['cond']=='BLIND' and x['y']=='전체')
    check(int(post['n'])==a['dev_controls'] and int(post['A_?'])+int(post['B_?'])==a['dev_blind_unknown'],'사후 유보 응답')
    bounds=read(HERE/'모델별오류범위.csv')
    idx={(x['group'],x['cond']):x for x in bounds if x['y']=='전체'}
    check([int(idx['기존37',k]['joint_low']) for k in ['W00','W11']]==a['dev_joint_wrong'],'기존 공동오답')
    c=read(C/'조건별_오류.csv')
    check(len(c)==len(idx)==6,'조건 대조 수')
    for x in c:
        row=idx[{'주비교':'기존37','사후7행':'사후7'}[x['scope']],x['condition']]
        for side,s in [('low','L'),('high','H')]:
            check(row['joint_'+side]==x['J_'+s],'공동 오답 범위')
            for arm in 'AB':check(row[arm+'_'+side]==x[arm+'_wrong_'+s],'개별 오류 범위')
    fingerprints=read(C/'원응답_해시.csv')
    check(sum(int(x['n']) for x in fingerprints)==176,'원응답 수')
    for x in fingerprints:
        content=(ROOT/x['source']).read_bytes()
        check(hashlib.sha256(content).hexdigest()==x['sha256'] and len(content.splitlines())==int(x['n']),'원응답 지문')
    print('01·02·03 대조 통과. 단계별 136행, 6개 조건 집계의 양 모델 및 공동 오류 범위, 176건 원본 지문 일치.')

if __name__=='__main__':
    cases()
    audit()
