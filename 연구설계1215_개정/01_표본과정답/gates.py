"""Offline acceptance tests on old development metadata and synthetic counterexamples."""
import csv
import hashlib
import json
import re
import unicodedata
from collections import Counter, defaultdict
from copy import deepcopy
from datetime import datetime
from decimal import Decimal
from pathlib import Path

HERE = Path(__file__).resolve().parent
V = HERE.parents[1] / '연구검증1215'
I, D, Q, M = (V / s for s in ('01_기존자료', '02_공시탐색', '03_근거와문항', '08_로컬시험'))


def rows(path):
    with path.open(encoding='utf-8-sig', newline='') as fp:
        return list(csv.DictReader(fp))


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def digest(obj):
    return hashlib.sha256(json.dumps(obj, ensure_ascii=False, sort_keys=True,
                                     separators=(',', ':')).encode()).hexdigest()


def person(value):
    ident = unicodedata.normalize('NFKC', value).strip().casefold()
    require(bool(re.fullmatch('[a-z0-9_-]+', ident)), 'reviewer_id')
    return ident


def stamp(text):
    t = datetime.fromisoformat(text)
    require(t.utcoffset() is not None, 'timezone')
    return t


def number(raw):
    s = raw.strip().replace('−', '-')
    if s.startswith('(') and s.endswith(')'):
        s = '-' + s[1:-1]
    require(bool(re.fullmatch(r'-?(?:\d+|\d{1,3}(?:,\d{3})+)(?:\.\d+)?', s)), 'number')
    return Decimal(s.replace(',', ''))


def per(stage, text, exact=True):
    require(stage in ('J4', 'T4'), 'unsupported_rule')
    x = number(text)
    if not exact:
        return '?'
    return 'O' if (x < 50 if stage == 'J4' else 5 <= x <= 50) else 'X'


def components(records):
    """One record per issue; roles link by canonical entity ID, never by a name."""
    require(bool(records), 'empty_frame')
    parent = {}

    def find(x):
        parent.setdefault(x, x)
        while x != parent[x]:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    owners, seen = {}, set()
    for row in records:
        key = row['issue']
        require(key and key not in seen, 'duplicate_issue')
        seen.add(key)
        require(row['split'] in ('dev', 'pilot', 'test') and row['arm'], 'split')
        require(row['complete'] is True and row['peers'] and row['issuer'], 'entities_pending')
        for entity in [row['issuer'], *row['peers']]:
            require(entity and entity != '?', 'entities_pending')
            parent[find(key)] = find(owners.setdefault(entity, key))
    groups, documents = defaultdict(list), {}
    for row in records:
        root = find(row['issue'])
        groups[root].append(row)
        require(row['receipts'] and row['hashes'], 'missing_source')
        for token in [*row['receipts'], *row['hashes']]:
            require(token and documents.setdefault(token, row['issue']) == row['issue'], 'duplicate_source')
    for members in groups.values():
        require(len({r['split'] for r in members}) == 1, 'split_leak')
        require(len({r['arm'] for r in members}) == 1, 'arm_leak')
        if any(r['prior'] for r in members):
            require(members[0]['split'] == 'dev', 'prior_use')
    return sorted(len(m) for m in groups.values())


def source_check(q, a, private):
    require(set(q) == {'query_id','receipt','stage','candidate','criterion'}, 'query_leak')
    require(q == private['query'], 'query_changed')
    require(all(a[k] and a[k] == value for k,value in private['expected'].items()),
            'entity_or_version')
    require(a['official'] is True and a['allowed_at_cutoff'] is True, 'post_event')
    require(a['anchors'] >= {'company', 'rule', 'number', 'header', 'scope', 'period', 'unit', 'notes'},
            'evidence')


def check_release(items, tokens, list_seal, participants, reviewers, display, session_seal):
    """Synthetic key and role checks before a D02 or D03 export."""
    require(len(tokens) == len(items) == len(set(items)) and set(items) == set(tokens), 'token_mapping')
    require(len(set(tokens.values())) == len(tokens) and all(tokens.values()), 'surrogate')
    require(digest(sorted([(*k,v) for k,v in tokens.items()])) == list_seal, 'list_lock')
    require(len({person(v) for v in participants}) == len(participants)
            and not {person(v) for v in participants} & {person(v) for v in reviewers}, 'role_overlap')
    require(all(set(row)=={'session_item','content'} for row in display), 'human_leak')
    require(len(display) == len(items) and len({r['session_item'] for r in display}) == len(items)
            and not set(tokens.values()) & {r['session_item'] for r in display}, 'reused_token')
    require(digest(display) == session_seal, 'session_payload')


def candidate(y, t, g, m, go, gx, complete, conflict):
    if conflict or not complete or any(x not in ('O', 'X') for x in (y,t,g,m,go,gx)):
        return 'hold'
    if (go,gx) == ('X','O'):
        return 'polarity_review'
    if t != y or g != (go if y == 'O' else gx) or g != m:
        return 'natural_review'
    return 'control' if go == gx else 'pivot'


def verify_pair(records, receipt, identity, unlock_at, gold_at, approved, evidence,
                source_rechecked, conflict=False):
    """Synthetic normalized records. Return eligibility only, never authorize release."""
    require(len(records) == 4, 'review_count')
    require(all(x['receipt'] == receipt and x['item'] == identity for x in records), 'review_key')
    require(set(approved) == {person(x['person']) for x in records} and len(set(approved)) == 2,
            'reviewer')
    by = {(person(x['person']),x['phase']):x for x in records}
    require(set(by) == {(c,p) for c in approved for p in (1,2)}, 'review_coverage')
    unlocked, locked = stamp(unlock_at), stamp(gold_at)
    for x in records:
        require(digest(x['payload']) == x['sealed'], 'changed')
        require(x['independent'] is True and x['masked_ok'] is True, 'exposed')
        opened, ended, sealed = (stamp(x[k]) for k in ('opened','finished','sealed_at'))
        require(opened <= ended <= sealed < locked, 'chronology')
        if x['phase'] == 1:
            require(sealed < unlocked, 'early_unmask')
            require(set(x['payload']) == {'y','value','period','scope','unit','operator','limit',
                                         'rounding','raw_ref','rule_ref'}, 'early_label')
        else:
            require(opened >= unlocked, 'early_unmask')
            require(set(x['payload']) == {'T','G','M','gate_O','gate_X','complete','raw_ref',
                                         'rule_ref','exception'}, 'labels')
        v = x['payload']
        require(all(str(a).strip() and a is not None and a != '?' for a in v.values()), 'pending')
        require((v['raw_ref'],v['rule_ref']) == evidence[x['phase']], 'wrong_anchor')
    a,b = approved
    for phase in (1,2):
        require(by[a,phase]['payload'] == by[b,phase]['payload'], 'disagreement')
    require(source_rechecked is True, 'needs_source_review')
    f, s = by[a,1]['payload'], by[a,2]['payload']
    # One exact-value T4 fixture only. This is not an all-criteria gold calculator.
    require(f['y'] == per('T4',f['value']) and f['limit']=='5~50'
            and f['operator']=='inclusive' and f['unit']=='배' and f['rounding']=='exact',
            'fixture_recalculation')
    return candidate(f['y'],s['T'],s['G'],s['M'],s['gate_O'],s['gate_X'],
                     s['complete'] is True,conflict)


def actual():
    # No new filing body is read. Only local inventories and old development CSVs.
    old, pending = rows(I/'신규후보대조.csv'), rows(D/'원문검수_대기.csv')
    candidates = {r['receipt']: r for r in old if r['action'] in ('관계재확인','관계미확인')}
    require(len(old) == len({r['receipt'] for r in old}) == 18, 'inventory')
    require(len(pending) == len(candidates) == 15 and {r['initial'] for r in pending} == set(candidates), 'frame')
    require(all(r['ready_for_test']=='0' and r['split']=='미배정' and
                r['issuer_id']=='DART_'+candidates[r['initial']]['issuer_id'] for r in pending), 'release')
    conservative = sum(int(r['verified_name_mentions']) == 0 for r in candidates.values())
    versions = [r for r in rows(D/'신규_판본연결.csv') if r['initial'] in candidates]
    require(len({r['receipt'] for r in versions}) == len(versions), 'version_collision')
    require(Counter(r['receipt'] for r in versions if r['kind']=='최초') ==
            Counter(candidates.keys()), 'first_receipt')
    positions = rows(Q/'빈양식/2차_원문위치.csv')
    masked = rows(Q/'빈양식/1차_가림자료.csv')
    refs = {(r['receipt'],r['stage'],r['source_line']):r for r in rows(Q/'개발136_대조.csv')}
    keyed = {r['item_id']:r for r in positions}
    require(len(refs)==len(positions)==len(keyed)==len(masked)==len({r['item_id'] for r in masked})==136,
            'review_keys')
    require({(r['receipt'],r['stage'],r['row_line']) for r in positions} == set(refs), 'position')
    signed, vote = 0, Counter()
    provisional = {}
    for x in masked:
        z = keyed[x['item_id']]
        stage = x['stage']
        require((x['receipt'],stage)==(z['receipt'],z['stage']), 'blind_version')
        r = refs[x['receipt'],stage,z['row_line']]
        require((z['firm'],z['rule_line'],z['roster']) ==
                (r['candidate'],dict(E2='315',J4='1311',T3='515',T4='534')[stage],r['roster_lines']), 'anchor')
        v = [number(s) for s in x['numbers'].split('/')]
        require(v == [number(s) for s in r['numbers'].split()], 'masked_values')
        signed += '(' in x['numbers']
        y = per(stage,x['numbers']) if stage in ('J4','T4') else ('O' if min(v)>0 else 'X')
        go = 'O' if 'X' not in r['other'] and r['exception']=='none' else 'X'
        flag = candidate(y,r['T'],r['G'],r['M'],go,'X',True,False)
        require(y == r['y'] and (flag=='pivot') == (r['pivot']=='1'), 'dev_pivot')
        vote[stage,flag]+=1
        if flag == 'pivot':
            order = int(z['row_line']) - dict(E2=319,J4=1314,T3=517,T4=537)[stage]+1
            provisional[x['receipt'],f'{stage}_{order:03}']=y
    filled = {}
    for phase in '12':
        for reviewer in 'AB':
            part=rows(Q/f'빈양식/{phase}차_{reviewer}.csv')
            require(len(part)==136 and {(x['item_id'],x['receipt']) for x in part}
                    == {(x['item_id'],x['receipt']) for x in masked}, 'review_template')
            filled[phase+reviewer]=sum(bool(x['finished_at'].strip()) for x in part)
    h = rows(M/'문항별전이.csv')
    h1 = rows(M/'h1_pairs_개발_미잠금.csv')
    require(len(h1)==len(h)==len(provisional) and
            {(x['receipt'],x['item']):x['y'] for x in h} == provisional ==
            {(x['receipt'],x['item_id']):x['y'] for x in h1},'item_identity')
    require(all(x['split']=='dev' and not x['cluster_id'] for x in h1),'not_test')
    for r in h:
        for cnd in ('00','11'):
            j = int(r['A_W'+cnd] == r['B_W'+cnd] != r['y'])
            require(j == int(r['J'+cnd+'_low']) == int(r['J'+cnd+'_high']), 'joint_wrong')
    require(Counter(r['stage'] for r in h)==Counter({s:n for (s,k),n in vote.items() if k=='pivot'}),
            'dev_counts')
    ctr = rows(M/'추가진단/대조7행.csv')
    loss = sum('?' in r['BLIND'] for r in ctr)
    official = rows(D/'개발_단계대조.csv')
    by_stage = {r['stage']:int(r['checked']) for r in official}
    require(sum(by_stage.values())==282 and by_stage['J4']==0, 'web_coverage')
    old_tests=json.loads((V/'07_통합평가/통합검산.json').read_text(encoding='utf-8-sig'))
    require(all(r['result']=='PASS' for r in old_tests), 'prior_audit')
    versions_t=rows(D/'개발_T판본차.csv')
    require({x['receipt']:(int(x['stage3_rows']),int(x['stage4_rows'])) for x in versions_t}==
            {'20260903000275':(13,7),'20260923000255':(15,8)}, 'revision_counts')
    links=rows(Q/'후보행탐색_진단.csv')
    require(sum(int(r['reverse_ok']) for r in links)==129 and
            sum(int(r['header_reverse_ok']) for r in links)==136, 'retrieval_dev')
    matched={k for k,r in refs.items() if r['stage']=='T3' and r['M']=='O'}
    require(len(matched)==7 and sum(r['stage']=='T4' for r in refs.values())==7, 'roster')
    require(Counter(x['kind'] for x in versions)=={'최초':15,'정정':42,'확정':13}, 'version_totals')
    require(conservative==10 and not any(filled.values()) and signed==6,'scope_changed')
    return dict(queue=len(pending),name_exclusion_ceiling=conservative,
                unassigned=len(pending),eligible_verified=sum(int(x['ready_for_test']) for x in pending),
                unopened_metadata_versions=Counter(r['kind'] for r in versions),
                dev_stage3_members=len(matched),prior_checks=len(old_tests),web_J4=by_stage['J4'],
                web_rows_compared=sum(int(r['checked']) for r in official),
                masked_join=len(masked),negative_parentheses_rows=signed,
                blank_template_finished_counts=filled,development_counts={s+'_'+k:n for (s,k),n in sorted(vote.items())},
                dev_joint_wrong=[sum(int(r[k]) for r in h) for k in ('J00_low','J11_low')],
                dev_controls=len(ctr),dev_blind_unknown=loss)


def synthetic():
    results=[]
    def test(code, got, want):
        try:
            value=got()
        except ValueError as exc:
            value=str(exc)
        require(value==want, f'{code} expected {want}, got {value}')
        results.append({'test':code,'expected':want,'observed':value,'pass':True})
    def row(k, peers):
        return dict(issue=k,issuer='C'+k,peers=peers,split='test',arm='H1',complete=True,
                    prior=False,receipts=['r'+k],hashes=['h'+k])
    a,b,c = row('1',['x']),row('2',['x','z']),row('3',['z'])
    test('A01_connected',lambda:components([a,b,c]),[3])
    for label, change, expected in [
        ('indirect',dict(split='pilot'),'split_leak'), ('prior',dict(prior=True),'prior_use'),
        ('empty',dict(peers=[]),'entities_pending'), ('unknown',dict(peers=['?']),'entities_pending'),
        ('duplicate',dict(hashes=['h1']),'duplicate_source'), ('arms',dict(arm='LINK'),'arm_leak')]:
        test('A01_'+label,lambda:components([a,b,dict(c,**change)]),expected)
    query=dict(query_id='opaque',candidate='b',stage='T4',receipt='first',criterion='PER')
    expected=dict(issuer='a',candidate='b',stage='T4',period='LTM',receipt='first',criterion='PER')
    private=dict(query=query,expected=expected)
    proof=dict(expected,official=True,allowed_at_cutoff=True,
               anchors=set('company rule number header scope period unit notes'.split()))
    test('A02_valid',lambda:source_check(query,proof,private),None)
    test('A02_answer_field',lambda:source_check(dict(query,y='O'),proof,private),'query_leak')
    test('A02_answer_text',lambda:source_check(dict(query,criterion='PER 10 O'),proof,private),'query_changed')
    for key, val, why in [('candidate','other','entity_or_version'),('period','FY','entity_or_version'),
                         ('receipt','fixed','entity_or_version'),('allowed_at_cutoff',False,'post_event'),
                         ('anchors',{'number'},'evidence')]:
        test('A02_'+key,lambda:source_check(query,dict(proof,**{key:val}),private),why)
    test('A02_boundary',lambda:[per('J4','50.00'),per('T4','50'),per('T4','50',False)],['X','O','?'])
    test('A02_sign',lambda:str(number('(1,050)')),'-1050')
    first=dict(y='O',value='10',period='LTM',unit='배',scope='개별',operator='inclusive',
               limit='5~50',rounding='exact',raw_ref='mask',rule_ref='mask')
    second=dict(T='O',G='O',M='O',gate_O='O',gate_X='X',complete=True,
                raw_ref='537',rule_ref='534',exception='none')
    def time(h):return f'2026-12-15T{h:02}:00:00+09:00'
    records=[dict(person=u,phase=k,item='item',receipt='first',payload=p,sealed=digest(p),
                  independent=True,masked_ok=True,opened=time(4*k),finished=time(4*k+1),sealed_at=time(4*k+2))
             for u in ('a','b') for k,p in ((1,first),(2,second))]
    def run(batch, reviewed=True, conflict=False):
        return verify_pair(batch,'first','item',time(7),time(11),('a','b'),
                           {1:('mask','mask'),2:('537','534')},reviewed,conflict)
    test('A03_candidate',lambda:run(records),'pivot')
    test('A03_missing',lambda:run(records[:-1]),'review_count')
    test('A03_pending',lambda:run(records,False),'needs_source_review')
    test('A03_conflict',lambda:run(records,True,True),'hold')
    test('A03_note',lambda:candidate('O','O','X','X','X','X',True,False),'control')
    test('A03_mismatch',lambda:candidate('O','X','X','X','O','X',True,False),'natural_review')
    test('A03_partial',lambda:candidate('O','O','O','O','O','X',False,False),'hold')
    test('A03_inverse',lambda:candidate('O','O','X','X','X','O',True,False),'polarity_review')
    test('A03_gate_pending',lambda:candidate('O','O','O','O','O','?',True,False),'hold')
    z=deepcopy(records)
    for ix in [0,2]:
        z[ix]['payload']=dict(z[ix]['payload'],value='75.31')
        z[ix]['sealed']=digest(z[ix]['payload'])
    test('A03_both_wrong',lambda:run(z),'fixture_recalculation')
    for i,key,v,expected in [(2,'person',' Ａ ','review_coverage'),(0,'receipt','fixed','review_key'),
                             (0,'sealed','bad','changed'),(1,'opened',time(6),'early_unmask'),
                             (0,'masked_ok',False,'exposed'),(0,'finished','2026-12-15T05:00:00','timezone')]:
        z=deepcopy(records); z[i][key]=v
        test('A03_'+key,lambda:run(z),expected)
    for i,key,v,expected in [(0,'G','O','early_label'),(1,'raw_ref','543','wrong_anchor'),
                             (0,'value','-10','disagreement'),(1,'M','?','pending')]:
        z=deepcopy(records); z[i]['payload']=dict(z[i]['payload'],**{key:v})
        z[i]['sealed']=digest(z[i]['payload'])
        test('A03_field_'+key,lambda:run(z),expected)
    batch=[('first_A','item_a'),('first_B','item_b')]
    mapping={batch[0]:'token1',batch[1]:'token2'}
    display=[dict(session_item='q1',content='shown1'),dict(session_item='q2',content='shown2')]
    seal=digest(sorted([(*k,v) for k,v in mapping.items()]))
    def export(table=mapping, people=('c','d'), visible=display):
        return check_release(batch,table,seal,people,['a','b'],visible,digest(display))
    test('A03_release',export,None)
    test('A03_version_key',lambda:export({batch[0]:'token1'}),'token_mapping')
    test('A03_surrogate',lambda:export(dict.fromkeys(batch,'token1')),'surrogate')
    test('A03_shifted',lambda:export({batch[0]:'token2',batch[1]:'token1'}),'list_lock')
    test('A03_cross_role',lambda:export(people=('Ａ ','d')),'role_overlap')
    test('A03_human_score',lambda:export(visible=[dict(display[0],score=1),display[1]]),'human_leak')
    test('A03_linkable',lambda:export(visible=[dict(display[0],session_item='token1'),display[1]]),
         'reused_token')
    test('A03_visible_order',lambda:export(visible=display[::-1]),'session_payload')
    test('A03_visible_text',lambda:export(visible=[dict(display[0],content='label'),display[1]]),
         'session_payload')
    return results


if __name__=='__main__':
    observed, cases=actual(),synthetic()
    result=dict(actual=observed,synthetic_count=len(cases),synthetic=cases)
    (HERE/'checks.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(observed,len(cases))
