import os,json,csv,shutil,glob,sys
S=sys.argv[1]; D=sys.argv[2]
shutil.rmtree(D, ignore_errors=True)
for x in ['cases','_연구자전용','도구']: os.makedirs(D+'/'+x)
for f in ['build_c2.py','aliases.json','brands.json','make_brands.py','run_all.sh','rebuild.sh','package.py','verify.py','analyze.py']: shutil.copy(S+'/'+f, D+'/도구/'+f)
for f in ['README.md','실행_지시문.md']: shutil.copy(S+'/'+f, D+'/'+f)
idx={r['case_id']:r for r in csv.DictReader(open('/tmp/claude-0/ds/meta/IPO_dataset/index.csv',encoding='utf-8-sig'))}
groups=dict(l.split() for l in open(S+'/cases.txt'))
pilot={'에스엘에스바이오','한싹','티디에스팜'}
Q={'P적합성':"[{t}] 이 후보 회사는 발행사 X와 사업이 비교할 만한가 (주요 제품, 전방산업·고객, 매출 구성 기준)",
   'P요건':"[{t}] 이 후보 회사는 자료 3절에 공시된 '사업 유사성' 선정 기준을 충족하는가 (재무·시가총액·PER 같은 수치 요건은 이 문항에서 판단하지 않음)",
   'I기간':"[발행사 X] 자료 5절의 이익 기간 선택지 1~4 각각이 발행사 X의 PER 평가에 적용할 이익으로 적절한가. 선택지마다 따로 판정 (item_id 뒤에 -1~-4를 붙여 4줄로 답함)"}
rows=[]; allkeys=[]
for d in sorted(glob.glob(S+'/out/*')):
    folder=os.path.basename(d)
    key=json.load(open(d+'/_연구자전용_정답키.json',encoding='utf-8'))
    cid=[c for c in groups if idx[c]['rcept_no']==key['rcept_no']][0]
    r=idx[cid]; pool=key['pool']; nf=sum(p['final'] for p in pool)
    warn=[]
    if len(pool)<3: warn.append('후보 3곳 미만: 제외')
    if nf==0: warn.append('자료 있는 최종 비교기업 0곳: Q2 합의 비교는 탈락 후보로만')
    if int(r['n_final_unmatched'] or 0)>0: warn.append(f"자료 없는 최종 비교기업 {r['n_final_unmatched']}곳(해외·사명변경, 후보 풀에서 빠짐)")
    if '자동' in key['I기간_출처']: warn.append('I기간 실제 선택은 자동 추정: 정답키의 원문으로 확인')
    use='제외' if len(pool)<3 else ('시범' if key['issuer'] in pilot else '본실험')
    rows.append({'폴더':folder,'회사':key['issuer'],'접수번호':key['rcept_no'],'접수일':key['rcept_dt'],'그룹':groups[cid],
      '깨끗한표본(2026접수)':'Y' if key['rcept_dt'].startswith('2026') else 'N','용도':use,'후보수':len(pool),'최종(자료있음)':nf,
      '신고서_최종비교기업수':r['n_peers_final'],'경고':' / '.join(warn)})
    cd=D+'/cases/'+folder; os.makedirs(cd)
    for f in ['C2_기본.md','C2_가짜이름.md','C2_진짜이름.md']: shutil.copy(d+'/'+f, cd+'/'+f)
    a0=open(d+'/A0_패킷.md',encoding='utf-8').read().split('\n',1)
    open(cd+'/A0_패킷.md','w',encoding='utf-8').write(a0[0]+f"\n> 문항에 나오는 '발행사 X'는 이 패킷의 발행사({key['issuer']})를 말한다.\n"+a0[1])
    items=list(csv.DictReader(open(d+'/items.csv',encoding='utf-8-sig')))
    lab={p['label']:p for p in pool}
    for cond,fn in [('A0','real'),('C2_기본','label'),('C2_가짜이름','fake'),('C2_진짜이름','real')]:
        with open(cd+f'/문항_{cond}.csv','w',encoding='utf-8-sig',newline='') as f:
            w=csv.writer(f); w.writerow(['item_id','종류','대상','질문'])
            for it in items:
                t=it['target']
                if t in lab: t = t if fn=='label' else lab[t][fn]
                w.writerow([it['item_id'],it['type'],t,Q[it['type']].format(t=t)])
    rd=D+'/_연구자전용/'+folder; os.makedirs(rd)
    shutil.copy(d+'/_연구자전용_정답키.json', rd+'/정답키.json')
    shutil.copy(d+'/흔들기_초안.json', rd+'/흔들기_초안.json')
    shutil.copy(d+'/재식별_점검.md', rd+'/재식별_점검.md')
    for p in pool:
        allkeys.append({'폴더':folder,'용도':use,'item_id_앞부분':f"{key['rcept_no']}-{p['label'][-1]}",'라벨':p['label'],'실제이름':p['real'],'가짜이름':p['fake'],'최종선정':p['final'],'신고서PER':p['per_in_filing']})
    allkeys.append({'폴더':folder,'용도':use,'item_id_앞부분':f"{key['rcept_no']}-I-PERIOD",'라벨':'발행사 X','실제이름':key['issuer'],'가짜이름':'','최종선정':f"실제 선택 선택지 {key['I기간_실제선택_추정']} ({key['I기간_출처']}: {key['I기간_실제선택_원문'][:60]})",'신고서PER':''})
with open(D+'/기업목록.csv','w',encoding='utf-8-sig',newline='') as f:
    w=csv.DictWriter(f,fieldnames=list(rows[0])); w.writeheader(); [w.writerow(x) for x in rows]
with open(D+'/_연구자전용/전체_정답키.csv','w',encoding='utf-8-sig',newline='') as f:
    w=csv.DictWriter(f,fieldnames=list(allkeys[0])); w.writeheader(); [w.writerow(x) for x in allkeys]
print(len(rows))
