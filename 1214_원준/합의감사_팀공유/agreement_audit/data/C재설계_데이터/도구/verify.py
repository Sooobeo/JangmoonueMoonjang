import re,glob,json,os,sys
D=sys.argv[1]
bad=[]; leak=[]; rat=0
for cd in sorted(glob.glob(D+'/cases/*')):
    f=os.path.basename(cd); key=json.load(open(D+'/_연구자전용/'+f+'/정답키.json',encoding='utf-8'))
    raw=open(cd+'/C2_기본.md',encoding='utf-8').read()
    for nm in [p['real'] for p in key['pool']]+[key['issuer']]:
        for m in re.finditer(r"(?<![가-힣A-Za-z])"+re.escape(nm)+(r"(?![A-Za-z])" if re.search('[A-Za-z]$',nm) else ''),raw):
            leak.append((f,nm,raw[max(0,m.start()-12):m.end()+12].replace('\n',' ')))
    rat+=len(re.findall(r"유사성이 존재한다고 판단|비교기업으로 선정|최종 비교|최종 유사|최종 선정|미선정", raw))
    def lines(t,fld):
        out=[]
        for l in t.split('\n'):
            for p in sorted(key['pool'],key=lambda p:-len(p[fld])): l=l.replace(p[fld],'<N>')
            out.append(re.sub(r'<N>( 계열)?','<N>',l))
        return out
    base=lines(raw,'label')
    for cond,fld in [('가짜이름','fake'),('진짜이름','real')]:
        t=lines(open(cd+f'/C2_{cond}.md',encoding='utf-8').read(),fld)
        d=[(x,y) for x,y in zip(base,t) if x!=y]
        if d or len(base)!=len(t): bad.append((f,cond,len(d),d[:1]))
print('조건간 이름 외 차이:',len(bad)); [print(b[0],b[1],b[2],str(b[3])[:300]) for b in bad[:6]]
print('C2_기본 실명 잔존:',len(leak)); [print(l) for l in leak[:10]]
print('선정 관련 표현:',rat)
