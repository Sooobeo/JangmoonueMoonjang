"""설계 계약·가상 반례와 등록 미정 항목을 점검한다. 실제 데이터 판정이나 등록은 수행하지 않는다."""
from collections import defaultdict
from itertools import product
from math import sqrt
from pathlib import Path
import argparse
import csv
import json

BASE = Path(__file__).resolve().parents[1]
FORMS = BASE / "양식"


def check(ok, note):
    if not ok:
        raise ValueError(note)


def classify(y, t):
    if y not in ("O","X") or t not in ("O","X"):
        return "unknown"
    return "match" if y == t else "conflict"


def eligible(values, positive=True):
    y,t,g,m,go,gx = values
    if any(v not in ("O","X") for v in values):
        return False
    return (y == t and (go if t == "O" else gx) == g == m
            and ((go,gx) == ("O","X") if positive else go != gx))


def audit_graph(edges):
    """edges는 양식/entities.csv. 확인된 전체 법인 대응을 사용한다."""
    check(edges, "법인 대장이 비었습니다.")
    by_company = defaultdict(set)
    by_issue = defaultdict(set)
    clusters = defaultdict(set)
    seen = {}
    for e in edges:
        i,c,g,s,a = [e[k].strip() for k in ("issue_id","entity_id","cluster_id","split","arm")]
        check(all([i,c,g,s,a]) and e["match_status"] == "confirmed", "미확정 키")
        check(s in ("dev","pilot","test") and a in ("DEV","H1","LINK","RANK","RANK_SYN","RANK_FOCUS"),"분할 또는 경로")
        check((s=="dev") == (a=="DEV"), "개발 경로 혼용")
        check(e["role"] in ("issuer","candidate"),"미등록 법인 역할")
        by_company[c].add(i)
        by_issue[i].add(c)
        clusters[g].add(i)
        check(seen.setdefault(i,(g,s,a)) == (g,s,a),"발행 건 중복 배정")
    todo = set(by_issue)
    n=0
    while todo:
        start=todo.pop()
        found={start}
        stack=[start]
        while stack:
            i=stack.pop()
            for c in by_issue[i]:
                for nxt in by_company[c]-found:
                    found.add(nxt)
                    todo.discard(nxt)
                    stack.append(nxt)
        labels={seen[i] for i in found}
        check(len(labels)==1, "법인 연결이 분할 또는 실험 경계를 가로지름")
        check(clusters[seen[start][0]] == found, "서로 다른 연결 성분에 같은 묶음 ID")
        n+=1
    return n


def check_graph_cases():
    def row(i,c,g="G",s="pilot",a="H1"):
        return dict(issue_id=i,entity_id=c,cluster_id=g,split=s,arm=a,role="candidate",match_status="confirmed")
    chain=[row("1","A"),row("2","A"),row("2","B"),row("3","B")]
    check(audit_graph(chain)==1,"간접 연결")
    variants=[chain[:-1]+[row("3","B","H","test")],
              chain[:-1]+[row("3","B",a="LINK")],
              chain+[row("4","C")],
              chain+[dict(row("5","D","H"),match_status="pending")]]
    for v in variants:
        try:
            audit_graph(v)
        except ValueError:
            continue
        raise ValueError("잘못된 연결 또는 배정 통과")


def wilson(k,n,z=1.95996398454):
    p=k/n
    center=(p+z*z/(2*n))/(1+z*z/n)
    r=z*sqrt(p*(1-p)/n+z*z/(4*n*n))/(1+z*z/n)
    return center-r,center+r


def self_test():
    states=list(product("OX?",repeat=6))
    before=[v for v in states if eligible(v,False)]
    after=[v for v in states if eligible(v)]
    check(len(before)==4 and set(after)=={tuple("OOOOOX"),tuple("XXXXOX")},"정방향 결정 행")
    check(classify("O","O")=="match" and classify("X","O")=="conflict"
          and classify("?","X")=="unknown","T 전용 정답")
    check_graph_cases()
    print("A01~B01   법인 간접 연결과 잘못된 배정 4건 차단. 729개 조합에서 방향 무관 4개, 정방향 2개.")
    for y in "OX":
        flip="X" if y=="O" else "O"
        def copy(v):
            return int(v[1]!=y and v[2]!=y)
        w00,w11=(flip,y,y),(flip,flip,flip)
        p00,p11=("무관",y,y),("무관",flip,flip)
        check(copy(w11)-copy(w00)==copy(p11)-copy(p00)==1,"기호 복사 반례")
    print("D02       기호 복사 규칙은 원래 대비와 위약 모두 +100%p. 두 대비의 차이는 0.")
    check(abs(((8-6)/10+(0-1)/2)/2 + .15)<1e-9 and abs((8-7)/12 - 1/12)<1e-9,"LINK 가중")
    print("D03       가상 LINK의 건별 −15%p, 질의 합산 +8.33%p.")
    check(2/2**5>.05 and 2/2**6<.05,"짝 배정 산술 한계")
    check(wilson(100,2000)[1]>.05 and wilson(1600,2000)[0]<.8,"모의 판정")
    print(f"C01·C03   오류 100/2000 Wilson 상한 {100*wilson(100,2000)[1]:.2f}%, 성공 1600/2000 하한 {100*wilson(1600,2000)[0]:.2f}%. 5쌍의 양측 최소 p ≥ 0.0625.")
    for name in ("frame entities versions anchors evidence items review gold conditions requests h1_pairs "
                 "link_queries link_results acceptances rank_gold rank_scores human amendments release").split():
        with (FORMS/(name+".csv")).open(encoding="utf-8-sig",newline="") as f:
            header=next(csv.reader(f))
            check(len(header)==len(set(header)) and all(header),name+" 헤더 오류")
    print("공통       양식 19종의 헤더 확인. 실제 근거·권한·분할 적합성을 확인한 결과는 아님.")


def inspect(data,route):
    """선택 경로의 미입력 칸·주요 고정값만 검사한다. 입력값의 진위는 판정하지 않는다."""
    base=json.loads((FORMS/"사전등록_초안.json").read_text(encoding="utf8"))
    warnings=[]
    if data.get("route")!=route:
        warnings.append("route")
    for section in ("common","analysis",route):
        supplied=data.get(section,{})
        for field,default in base[section].items():
            value=supplied.get(field)
            if value is None or (isinstance(value,str) and not value.strip()) or value in ([],{}):
                warnings.append(section+"."+field)
            elif default is not None and value!=default:
                warnings.append(section+"."+field+"(기본안과 차이)")
    for section,a,b in [("analysis","calibration_seed","verification_seed")]+(
            [("HCLT","model_A_revision","model_B_revision"),("HCLT","shuffle_seed_A","shuffle_seed_B")] if route=="HCLT" else []):
        u=data.get(section,{})
        if u.get(a) is not None and u.get(a)==u.get(b):
            warnings.append(a+"="+b)
    level=data.get("analysis",{}).get("locked_level")
    if level is not None and level not in (0.95,0.975,0.99):
        warnings.append("locked_level(후보 범위 밖)")
    return warnings


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--entities",type=Path)
    cli.add_argument("--plan",type=Path)
    cli.add_argument("--route",choices=("HCLT","ASK"))
    args=cli.parse_args()
    self_test()
    if args.entities:
        with args.entities.open(encoding="utf-8-sig",newline="") as f:
            n=audit_graph(list(csv.DictReader(f)))
            print("제공된 법인 대장 연결 성분 수",n)
    plan=json.loads((args.plan or FORMS/"사전등록_초안.json").read_text(encoding="utf-8-sig"))
    for venue in ([args.route] if args.route else ["HCLT","ASK"]):
        missing=inspect(plan,venue)
        print(venue,"등록 전 확인할 필드 수",len(missing))
        if args.plan:
            print(", ".join(missing))
    print("초안 검사 종료. 입력 칸을 모두 채워도 자동으로 등록되거나 실행되지 않습니다.")
