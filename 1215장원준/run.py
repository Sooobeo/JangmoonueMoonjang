"""Zip hand-off entry point. Plain invocation runs local checks only."""
import argparse,csv,hashlib,json,sys,subprocess,tempfile
from pathlib import Path
from collections import defaultdict
root=Path(__file__).resolve().parent
lab=root/'02_lab'
pr=root/'01_practice'
sys.path[:0]=[str(lab),str(pr),str(root/'04_new_data')]
import score,build_sets,check_fresh
def require(cond,msg):
    if not cond:raise ValueError(msg)
def run(folder,name,*args):
    c=subprocess.run([sys.executable,'-B','-X','utf8',name,*args],cwd=folder,stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
    msg=c.stdout.decode('utf-8','replace')
    if c.returncode:
        print(msg)
        raise RuntimeError(name+' 실행 중 오류')
    return msg
def report(data,slot):
    d=score.load(slot,data,pr)
    rs=list(d.values())
    stats=score.stats(rs)
    res={'set':slot,'overall':stats}
    if slot=='mini':
        z={(r['item'],r['cond']):r for r in rs}
        units=sorted(set(r['item'] for r in rs))
        res['W11_minus_W00']=score.delta(z,units)
        res['note']='연습용 두 행만 포함. 확정 성능으로 해석하지 마세요.'
    else:
        groups=defaultdict(list)
        for r in rs:groups[r['item']].append(r)
        for test in (True,False):
            g=[v for v in groups.values() if (v[0]['y']!=v[1]['y'])==test]
            res['changed' if test else 'same']={m:dict(pairs=len(g),both_right=sum(all(r[m]==r['y'] for r in p) for p in g),
                complete=sum(all(score.valid(r[m]) for r in p) for p in g)) for m in 'AB'}
    return res
def norm(p):return p.read_bytes().replace(b'\r\n',b'\n')
def verify():
    if (root/'SHA256SUMS.txt').exists():
        for line in (root/'SHA256SUMS.txt').read_text('utf8').splitlines():
            sha,n=line.split('  ',1)
            require(hashlib.sha256((root/n).read_bytes()).hexdigest()==sha,'배포 원본 변경 또는 손상. 원본을 새 폴더에 다시 풀어 주세요. '+n)
    print('[1/4] 배포 파일 확인 완료')
    print(run(lab,'verify.py').strip())
    print('[2/4] 기존 실험의 수치, 채점 및 순위 확인 완료')
    for folder,test in [('04_new_data','test_fresh.py'),('03_local_models','test_local.py'),('01_practice','test_practice.py')]:
        print('OK',test,next(t for t in run(root/folder,test).splitlines() if t.startswith('Ran ')))
    print('[3/4] 새 공시 검산, 모의 모델 연동, 연습 문항 채점 완료')
    with tempfile.TemporaryDirectory() as td:
        tmp=Path(td)
        build_sets.build(tmp)
        for p in tmp.iterdir():
            require(norm(pr/p.name)==norm(p),'저장 결과 재생성 불일치 '+p.name)
    fresh=check_fresh.검산()
    pv=build_sets.data(lab/'out'/'summary.csv')[-1]
    ps=build_sets.data(lab/'out'/'positive_rule.csv')
    print('[4/4] 12문항과 32문항을 재생성해 배포 자료와 일치함을 확인했습니다.')
    print('원자료',pv['n'],'행 중 결정 행',pv['pivot'],'개  /  양수 규칙 정답',ps[0]['correct'],'개')
    print('새 자료에서 기간에 따라 답이 바뀌는 회사',', '.join(fresh['두기간판정이다른기업']))
    print('검증 완료. 실제 모델은 호출하지 않았습니다. 00_START.html을 열어 실험하세요.')
def main():
    p=argparse.ArgumentParser(description='인수 검증 또는 2개 모델 응답 채점')
    p.add_argument('group',nargs='?',choices=['check','mini','period','primary'],default='check')
    p.add_argument('answers',type=Path,nargs='?')
    p.add_argument('--extra',type=Path);p.add_argument('--rule',type=Path);p.add_argument('--out',type=Path)
    a=p.parse_args()
    if a.group=='check':
        require(not any([a.answers,a.extra,a.rule,a.out]),'check는 추가 인수가 필요 없습니다.')
        verify();return
    require(a.answers,'응답 CSV 파일을 지정하세요.')
    if a.group=='primary':
        obj=score.analyze(score.load('primary',a.answers),score.load('extra',a.extra) if a.extra else None,score.load('rule',a.rule) if a.rule else None)
    else:
        require(not a.extra and not a.rule,'--extra 및 --rule은 primary에서만 지원됩니다.')
        obj=report(a.answers,a.group)
    out=json.dumps(obj,ensure_ascii=False,indent=2)
    if a.out:
        with a.out.open('x',encoding='utf8') as f:f.write(out+'\n')
        print('결과 저장 완료',a.out)
    else:print(out)
if __name__=='__main__':
    try:main()
    except (ValueError,RuntimeError,OSError,KeyError) as e:sys.exit('중단  '+str(e))
