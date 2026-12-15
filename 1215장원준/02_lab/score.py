"""Score two blinded, separate runs. No paid calls. Temperature, revisions etc go in run_log.csv."""
import argparse, json, sys
from collections import Counter,defaultdict
from prepare import HERE,rows,require,sha
O=HERE/'out'

def load(part,path,out=O):
    private=rows(out/(part+'_private.csv'))
    ans=rows(path)
    require(len(ans)==len(private) and set(ans[0])=={'id','A','B'},'use the full template with id,A,B')
    idx={r['id']:r for r in private}
    require(len(idx)==len(private) and set(idx)=={r['id'] for r in ans},'missing or duplicate id')
    prompts=list(map(json.loads,(out/(part+'.jsonl')).read_text(encoding='utf8').splitlines()))
    require(len(prompts)==len(idx) and {q['id'] for q in prompts}==set(idx) and all(sha(q['prompt'])==idx[q['id']]['sha256'] for q in prompts),'prompt mismatch')
    for r in ans:
        require(set(r)=={'id','A','B'} and all(r[m] in ['O','X','?','NA','ERR'] for m in 'AB'),'fill every cell with O, X, ?, NA or ERR')
        idx[r['id']].update(r)
    return idx

def valid(x):return x in ('O','X')
def interval(r):
    # Range of the latent joint wrong event. A correct answer precludes a joint error.
    if r['y'] in [r['A'],r['B']]:return (0,0)
    return (int(valid(r['A']) and valid(r['B'])),1)

def stats(rs):
    n=len(rs)
    z=dict(n=n,both_binary=sum(valid(r['A']) and valid(r['B']) for r in rs),
        observed_joint_wrong=sum(interval(r)[0] for r in rs),possible_joint_wrong_max=sum(interval(r)[1] for r in rs))
    for m in 'AB':
        z[m]={'right':sum(r[m]==r['y'] for r in rs),'wrong':sum(valid(r[m]) and r[m]!=r['y'] for r in rs),
              **{t:sum(r[m]==t for r in rs) for t in ['?','NA','ERR']}}
    return z
def delta(index,units,plus='W11',minus='W00'):
    lo=hi=net=complete=up=down=0
    for u in units:
        a=index[u,plus];b=index[u,minus];x,X=interval(a);y,Y=interval(b)
        lo+=x-Y;hi+=X-y
        if all(valid(r[m]) for r in (a,b) for m in 'AB'):
            net+=x-y;complete+=1;up+=x>y;down+=x<y
    n=len(units);return dict(n=n,paired_complete=complete,new_joint_wrong=up,resolved_joint_wrong=down,
        complete_only_pp=round(100*net/complete,4) if complete else None,
        all_item_bounds_pp=[round(100*lo/n,4),round(100*hi/n,4)] if n else None)
def interaction(z,pv):
    cs=['W11','W10','W01','W00']
    keep=[u for u in pv if all(valid(z[u,c][m]) for c in cs for m in 'AB')]
    val=sum(sum(a*interval(z[u,c])[0] for a,c in zip([1,-1,-1,1],cs)) for u in keep)
    return dict(complete=len(keep),interaction_pp=round(100*val/len(keep),4) if keep else None)
def policy(z,pv,cond):
    # accept (without review) just when both independent answers equal the shown T
    ret={}
    for a,b in [(cond,cond),(cond,'BLIND'),('BLIND',cond),('BLIND','BLIND')]:
        review=passed=bad=0
        for u in pv:
            r=z[u,cond]
            if z[u,a]['A']==z[u,b]['B']==r['shown_T']:
                passed+=1;bad+=r['shown_T']!=r['y']
            else:review+=1
        ret['A_'+a+'__B_'+b]=dict(n=len(pv),review=review,auto_pass=passed,wrong_auto_pass=bad)
    return ret
def paired_blocks(idx,src):
    groups=defaultdict(list)
    for r in src:
        for col in ['answer_O','answer_X']:
            i=idx[r[col]];require(i['y']==col[-1] and i['shown_T']==r['shown'],'mismatched pair')
            groups[r['block']].append(i)
    require(all(len(g)==4 for g in groups.values()),'bad pair lengths')
    return {m:dict(blocks=len(groups),all_four_right=sum(all(r[m]==r['y'] for r in g) for g in groups.values()),
             complete=sum(all(valid(r[m]) for r in g) for g in groups.values()),
             follows_shown_all_four=sum(all(r[m]==r['shown_T'] for r in g) for g in groups.values())) for m in 'AB'}
def rule_diag(idx):
    grouped=defaultdict(list)
    for r in idx.values():grouped[r['value'],r['context']].append(r)
    result={}
    for kind in ('different','same'):
        gg=[v for v in grouped.values() if int(v[0]['different'])==(kind=='different')]
        result[kind]={m:dict(pairs=len(gg),complete=sum(all(valid(r[m]) for r in v) for v in gg),
                    both_right=sum(all(r[m]==r['y'] for r in v) for v in gg),
                    changed_binary=sum(all(valid(r[m]) for r in v) and v[0][m]!=v[1][m] for v in gg)) for m in 'AB'}
    return result
def analyze(idx,extra=None,rule=None,out=O):
    allrows=list(idx.values())+list((extra or {}).values())
    z={(r['item'],r['cond']):r for r in allrows}
    pv=[r['item'] for r in allrows if r['pivot']=='1' and r['cond']=='CLEAN']
    npv=[r['item'] for r in allrows if r['pivot']=='0' and r['cond']=='CLEAN']
    strata=defaultdict(list)
    for r in allrows:strata[('pivot/' if int(r['pivot']) else 'other/')+r['cond']].append(r)
    res={'primary_W11_minus_W00_pp':delta(z,pv),
         'W11-W10-W01+W00':interaction(z,pv),
         'by_receipt':{s:delta(z,[u for u in pv if z[u,'CLEAN']['receipt']==s]) for s in sorted({z[u,'CLEAN']['receipt'] for u in pv})},
         'by_answer':{s:delta(z,[u for u in pv if z[u,'CLEAN']['y']==s]) for s in 'OX'},
         'diagnostic_deltas':{a+'-'+b:delta(z,pv,a,b) for a,b in [('W10','W00'),('W01','W00'),('W11','W10'),('W11','W01'),('W11','BLIND'),('BLIND','CLEAN')]},
         'groups':{k:stats(v) for k,v in sorted(strata.items())},
         'policies_pivot':{s:policy(z,pv,s) for s in ['CLEAN','W00','W11']},
         'policies_other':{s:policy(z,npv,s) for s in ['CLEAN','W00']},
         'paired_four':paired_blocks(idx,rows(out/'pairs.csv'))}
    if extra:
        res['extra_deltas']={a+'-'+b:delta(z,pv,a,b) for a,b in [('W10','C11'),('W01','C11'),('W11','C11'),('W00','CLEAN')]}
    if rule:res['rule_switch']=rule_diag(rule)
    return res
if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('primary');p.add_argument('--extra');p.add_argument('--rule')
    a=p.parse_args()
    print(json.dumps(analyze(load('primary',a.primary),load('extra',a.extra) if a.extra else None,load('rule',a.rule) if a.rule else None),indent=2))
