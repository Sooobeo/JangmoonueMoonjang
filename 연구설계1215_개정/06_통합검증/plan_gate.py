"""Preflight for a proposed prospective confirmatory study. Never launches or signs a study."""
from pathlib import Path
from datetime import datetime
from copy import deepcopy
from hashlib import sha256
import json,sys,re,math
HERE=Path(__file__).resolve().parent
TARGET=HERE/'등록계획_미잠금.json'
PROTOCOL={
 'H1':dict(study='controlled',contrast=['W11','W00'],unit='equal_issue',outcome='paired_joint_error_bounds'),
 'LINK':dict(study='retrieval',contrast=['structured','lexical'],unit='equal_issue',outcome='top1_entire_evidence_and_y'),
 'LANG':dict(study='controlled',contrast=['paired_FY_LTM'],unit='equal_issue',outcome='paired_both_correct'),
 'RANK':dict(study='natural',contrast=['P','R8'],unit='same_U',outcome='net_confirmed_at_K'),
 'HUMAN':dict(study='natural',contrast=['P','R8'],unit='equal_list',outcome='valid_discoveries_fixed_time')}
# Evidence is required in stages. Route-specific evidence is checked only on its own branch.
SHARED={
 'design':['scope','graph_and_exposure','pilot_split','pilot_summary','analysis_and_power','stop_and_budget','evaluation_split'],
 'run':['source_and_eligibility','blind_review','gold_lock','inputs','implementation','analysis_lock'],
 'readout':['outputs','deviations','independent_recheck'],
 'submission':['official_call','anonymity_and_format','rights_and_ethics','prior_work_overlap','ai_and_author_check']}
ADDITIONAL={
 'H1':{'run':['pair_and_settings','manipulation_check','allocation_and_retry'],'readout':['coverage_and_leaveout']},
 'LINK':{'run':['dictionary_and_parser','anchor_alternatives','negative_queries'],'readout':['leakage_and_failures']},
 'LANG':{'run':['pair_and_settings','equivalence_and_shortcuts','heldout_expressions'],'readout':['paired_coverage']},
 'RANK':{'run':['pair_and_settings','endorsement_plan','tie_and_cost_policy'],'readout':['accepted_U','sealed_scores','unknown_bounds']},
 'HUMAN':{'run':['parent_RANK_lock','ethics_and_consent','masked_lists','assignment_and_timer'],'readout':['lost_sessions','blind_adjudication']}}
def requirements(route):
    return {stage:fields+ADDITIONAL[route].get(stage,[]) for stage,fields in SHARED.items()}
def template(route):
    return dict(version='IPO-20261215-v2',status='draft',primary=route,**deepcopy(PROTOCOL[route]),
          secondary=['LANG'] if route=='H1' else [],venue=None,split='test',target_clusters=None,verified_clusters=None,
          minimal_effect=None,effect_unit={'RANK':'items','HUMAN':'items'}.get(route,'pp'),calibration_passed=None,
          verification_passed=None,calibration_seed=None,verification_seed=None,confirmation_unseen=None,
          reviewers=None,roles=None,evidence={k:None for group in requirements(route).values() for k in group})
def audit(cfg,root,synthetic=False):
    """Verify presence, configured identity, lineage, order and role separation. Files require human content review."""
    trial=cfg.get('primary')
    if not isinstance(trial,str) or trial not in PROTOCOL:raise ValueError('select exactly one trial')
    required=requirements(trial)
    errors={stage:[] for stage in required}
    a=errors['design']; b=errors['run']
    if cfg.get('version')!='IPO-20261215-v2' or cfg.get('status')!='locked':a.append('unlocked')
    if any(cfg.get(k)!=v for k,v in PROTOCOL[trial].items()):a.append('study_contract')
    if cfg.get('split')!='test' or cfg.get('confirmation_unseen') is not True:a.append('previously_seen_or_unverified')
    if cfg.get('secondary') not in ([],['LANG'] if trial=='H1' else []):a.append('co_primary_or_unplanned')
    limit,actual=cfg.get('target_clusters'),cfg.get('verified_clusters')
    if type(limit)!=int or type(actual)!=int or limit<2 or actual<limit:a.append('independent_units')
    effect=cfg.get('minimal_effect')
    if type(effect) not in (int,float) or not math.isfinite(effect) or effect<=0 or cfg.get('effect_unit')!=template(trial)['effect_unit'] or (cfg.get('effect_unit')=='pp' and effect>100):a.append('effect')
    if cfg.get('calibration_passed') is not True or cfg.get('verification_passed') is not True:a.append('power')
    s,t=cfg.get('calibration_seed'),cfg.get('verification_seed')
    if type(s)!=int or type(t)!=int or min(s,t)<0 or s==t:a.append('independent_seeds')
    roles=cfg.get('roles') or {}
    import unicodedata
    norm=lambda s:unicodedata.normalize('NFKC',s).strip().casefold() if isinstance(s,str) else ''
    reviewers=cfg.get('reviewers')
    ids={norm(v) for v in reviewers} if isinstance(reviewers,list) and len(reviewers)==2 else set()
    executor=norm(roles.get('execute'));analyst=norm(roles.get('analyse'))
    if len(ids)!=2 or '' in ids or not executor or not analyst:b.append('role_or_blinding')
    if executor in ids or analyst in ids:
        if trial in ['HUMAN','RANK'] or roles.get('mode')!='sequential_after_lock':b.append('role_or_blinding')
        else:
            required['run'].append('separation_log')
    if cfg.get('venue') not in ['HCLT2027','ASK2027']:errors['submission'].append('venue_unconfirmed')
    evidence=cfg.get('evidence') or {};times={};base=root.resolve();used=set()
    expected={k for fields in required.values() for k in fields}
    if set(evidence)-expected:a.append('unexpected_evidence_fields')
    for stage,fields in required.items():
        for label in fields:
            entry=evidence.get(label)
            if not entry:errors[stage].append(label);continue
            try:
                ts=datetime.fromisoformat(entry['at'])
                if not ts.tzinfo or not norm(entry['owner']) or entry['checked'] is not True:raise ValueError
                if entry['trial']!=trial or entry['role']!=label:raise ValueError
                digest=entry['sha256']
                if not re.fullmatch('[0-9a-f]{64}',digest) or digest in used:raise ValueError
                if not synthetic:
                    rel=Path(entry['path'])
                    if rel.is_absolute():raise ValueError
                    p=(base/rel).resolve()
                    if not p.is_relative_to(base) or not p.is_file() or not p.stat().st_size or sha256(p.read_bytes()).hexdigest()!=digest:raise ValueError
                times[label]=ts;used.add(digest)
            except (KeyError,TypeError,ValueError,OSError):errors[stage].append('invalid:'+label)
    for earlier,later in [('scope','pilot_split'),('graph_and_exposure','pilot_split'),('pilot_split','pilot_summary'),
       ('pilot_summary','analysis_and_power'),('analysis_and_power','evaluation_split'),('stop_and_budget','evaluation_split'),
       ('evaluation_split','blind_review'),('blind_review','gold_lock'),('source_and_eligibility','gold_lock'),
       ('gold_lock','outputs'),('gold_lock','separation_log'),('inputs','outputs'),('analysis_lock','outputs'),('outputs','independent_recheck'),
       ('accepted_U','sealed_scores'),('sealed_scores','unknown_bounds'),('assignment_and_timer','outputs')]:
        if earlier in times and later in times and times[earlier]>=times[later]:
            errors[next(st for st,fs in required.items() if later in fs)].append('order:'+earlier+'<'+later)
    # Executing before the last route-specific precondition is an invalid run.
    for stage in ('design','run'):
        for fld in required[stage]:
            if fld in times and 'outputs' in times and times[fld]>=times['outputs']:errors['readout'].append('late:'+fld)
    if 'outputs' in times and 'accepted_U' in times and times['outputs']>=times['accepted_U']:errors['readout'].append('order:U')
    open_chain=True; result={}
    for stage,missing in errors.items():
        open_chain=open_chain and not missing
        result[stage]=dict(ready_for_review=open_chain,missing_or_invalid=missing)
    return result
def fixtures():
    from datetime import timedelta,timezone
    def good(t):
        x=template(t)
        x.update(status='locked',reviewers=['person1','person2'],roles={'execute':'worker','analyse':'researcher'},
            confirmation_unseen=True,venue='HCLT2027',target_clusters=12,verified_clusters=12,minimal_effect=5,
            calibration_passed=True,verification_passed=True,calibration_seed=1,verification_seed=2)
        for i,k in enumerate(x['evidence']):
            x['evidence'][k]=dict(at=(datetime(2000,1,1,tzinfo=timezone.utc)+timedelta(minutes=i)).isoformat(),
                owner='fixture',checked=True,trial=t,role=k,sha256=sha256(k.encode()).hexdigest(),path='fixture')
        return x
    def ok(obj):return audit(obj,HERE,True)['submission']['ready_for_review']
    checked=[]
    for trial in PROTOCOL:
        x=good(trial)
        assert ok(x),audit(x,HERE,True)
        for key in x['evidence']:
            t=deepcopy(x);t['evidence'][key]=None
            assert not ok(t);checked.append(trial+' missing '+key)
        assert not audit(x,HERE)['submission']['ready_for_review']
    x=good('H1')
    for field,bad in [('study','natural'),('split','dev'),('reviewers',['A','Ａ ']),('target_clusters',13),('verified_clusters',True),
        ('confirmation_unseen','true'),('calibration_seed',2),('unit','row'),('contrast',['W00','W11']),('secondary',['LINK','LANG']),
        ('minimal_effect',0),('venue','2026'),('roles',dict(execute='person1',analyse='person2'))]:
        z=deepcopy(x);z[field]=bad
        assert not ok(z);checked.append('reject '+field)
    for f,bad in [('role','mock'),('at','2000-01-01T00:01:00+00:00'),('sha256',x['evidence']['pilot_split']['sha256']),('checked',1),('trial','LANG')]:
        z=deepcopy(x);z['evidence']['outputs'][f]=bad
        assert not ok(z);checked.append('reject evidence '+f)
    # Test that an ordinary review with separate content files can pass, then fail on mutation.
    from tempfile import TemporaryDirectory
    with TemporaryDirectory() as folder:
        root=Path(folder)
        for key,entry in x['evidence'].items():
            entry['path']=key+'.txt'
            (root/entry['path']).write_bytes(key.encode())
        assert audit(x,root)['submission']['ready_for_review']
        (root/'outputs.txt').write_bytes(b'changed')
        assert not audit(x,root)['readout']['ready_for_review']
        checked.append('modified output bytes')
        (root/'outputs.txt').write_bytes(b'outputs')
        x['roles']=dict(execute='person1',analyse='person2',mode='sequential_after_lock')
        assert not audit(x,root)['run']['ready_for_review']
        checked.append('absent separation log')
        (root/'seq.txt').write_bytes(b'seq')
        x['evidence']['separation_log']=dict(owner='fixture',role='separation_log',trial='H1',checked=True,
              at='2000-01-01T00:10:01+00:00',sha256=sha256(b'seq').hexdigest(),path='seq.txt')
        assert audit(x,root)['run']['ready_for_review']
    return checked
if __name__=='__main__':
    if '--init' in sys.argv:
        with TARGET.open('x',encoding='utf-8') as f:json.dump(template('H1'),f,ensure_ascii=False,indent=2)
    location=Path(sys.argv[1]).resolve() if len(sys.argv)==2 and sys.argv[1]!='--init' else TARGET
    x=json.loads(location.read_text(encoding='utf-8-sig'))
    result=audit(x,location.parent)
    checks=fixtures()
    if location==TARGET:
        (HERE/'등록점검.json').write_text(json.dumps(dict(route=x['primary'],preflight=result,negative_tests=checks),indent=2,ensure_ascii=False),encoding='utf-8')
    print('plan review',[(k,v['ready_for_review'],len(v['missing_or_invalid'])) for k,v in result.items()],'fixture rejects',len(checks))
