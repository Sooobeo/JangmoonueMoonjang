import tempfile,unittest,shutil
import contrast,score
from prepare import *

class Checks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp=tempfile.TemporaryDirectory()
        cls.o=Path(cls.temp.name);cls.d=HERE/'data'
        cls.stats=build(cls.d,cls.o);cls.pp=panel(cls.d)
        cls.blocks=contrast.blocks(cls.d,cls.o);contrast.rulecheck(cls.o)
    @classmethod
    def tearDownClass(cls):cls.temp.cleanup()
    def test_sources(self):
        self.assertEqual([(k,self.stats[k]['n'],self.stats[k]['pivot']) for k in R],[('E2',110,14),('J4',6,4),('T3',13,13),('T4',7,6)])
        self.assertEqual(self.stats['ALL']['copied_correct'],83)
    def test_duplicate(self):
        with tempfile.TemporaryDirectory() as f:
            dest=Path(f)/'data';shutil.copytree(self.d,dest)
            z=rows(dest/'roster.csv');csvout(dest/'roster.csv',z+[z[0]])
            self.assertRaises(ValueError,panel,dest)
    def test_gate(self):
        q=next(x for x in self.pp if x['item']=='T4_003')
        self.assertEqual((q['y'],gate(q,'O'),gate(q,'X')),('O','X','X'))
        self.assertEqual(self.stats['ALL']['naive_alert'],1)
        self.assertRaises(ValueError,gate,{**q,'exception':'unknown'},'O')
    def test_versions(self):
        self.assertEqual([x['flag'] for x in rows(self.o/'count_check.csv')],['1','0'])
    def test_zero(self):
        self.assertEqual(calc('E2','0 4'),'X');self.assertEqual(calc('T3','1 2 3 4 5 0'),'X')
    def test_wrong_units(self):
        for txt in ('0','-2','', 'NaN','3 4'):
            self.assertRaises(ValueError,calc,'J4',txt)
    def test_per(self):
        self.assertEqual([calc(s,'50.00') for s in ('J4','T4')],['X','O'])
        self.assertEqual([calc('T4',x) for x in ('4.99','5.00','50.01')],['X','O','X'])
    def test_witness(self):
        self.assertEqual([self.stats['ALL']['infer_'+s] for s in ['G','M','GM','none']],[37,37,37,0])
    def test_blocks(self):
        self.assertEqual(len(self.blocks),116)
        self.assertEqual(len(set(r['masked_sha256'] for r in self.blocks)),8)
        self.assertEqual(sum(r['sign_rule_hits'] for r in self.blocks),228)
        self.assertEqual(sum(contrast.pos(r['values'])==r['y'] for r in self.pp),134)
    def test_inputs(self):
        for part,n in [('primary',519),('extra',111),('rule',48)]:
            s=(self.o/(part+'.jsonl')).read_text('utf8').splitlines()
            self.assertEqual(len(s),n)
            for line in s:
                q=json.loads(line);self.assertEqual(set(q),{'id','prompt'})
                for tok in ['W00','W11','BLIND','CLEAN','T4_','20260903000275','KZ정밀']:self.assertNotIn(tok,q['prompt'])
    def test_logic(self):
        s=[r for r in rows(self.o/'logic.csv') if r['cond'].startswith('W') and r['group']=='pivot']
        self.assertEqual([int(r['gate_or_roster']) for r in s],[37,37,37,0])
    def indexed(self,part,f):
        a=rows(self.o/(part+'_private.csv'));path=self.o/'tmp.csv'
        csvout(path,[dict(id=r['id'],A=f(r),B=f(r)) for r in a])
        return score.load(part,path,self.o)
    def test_oracle(self):
        p,e,r=[self.indexed(t,lambda v:v['y']) for t in ['primary','extra','rule']]
        s=score.analyze(p,e,r,self.o)
        self.assertEqual(s['primary_W11_minus_W00_pp']['all_item_bounds_pp'],[0,0])
        self.assertEqual(s['paired_four']['A']['all_four_right'],58)
        self.assertEqual(s['rule_switch']['different']['B']['both_right'],9)
        self.assertEqual(s['rule_switch']['same']['B']['both_right'],15)
    def test_G_model(self):
        p=self.indexed('primary',lambda v:v['shown_G'] if v['cond']!='BLIND' else v['y'])
        s=score.analyze(p,out=self.o)
        self.assertEqual(s['primary_W11_minus_W00_pp']['all_item_bounds_pp'],[100,100])
        self.assertEqual(s['policies_pivot']['W11']['A_W11__B_BLIND']['review'],37)
        self.assertEqual(s['policies_pivot']['W11']['A_W11__B_W11']['wrong_auto_pass'],37)
    def test_missing(self):
        p=self.indexed('primary',lambda v:'NA')
        self.assertEqual(score.analyze(p,out=self.o)['primary_W11_minus_W00_pp']['all_item_bounds_pp'],[-100,100])
        self.assertEqual(score.interval(dict(A='O',B='?',y='O')),(0,0))
        self.assertEqual(score.interval(dict(A='X',B='?',y='O')),(0,1))
    def test_synergy(self):
        p=self.indexed('primary',lambda v:flip(v['y']) if v['cond']=='W11' else v['y'])
        s=score.analyze(p,out=self.o)
        self.assertEqual(s['W11-W10-W01+W00']['interaction_pp'],100)
        self.assertEqual(s['diagnostic_deltas']['W11-BLIND']['complete_only_pp'],100)
    def test_sign_baseline(self):
        q=rows(self.o/'positive_rule.csv')
        self.assertEqual([(x['n'],x['correct']) for x in q],[('136','134'),('232','228'),('48','27'),('9','0')])
    def test_bad_answers(self):
        self.assertRaises(ValueError,self.indexed,'primary',lambda r:'')
        self.assertRaises(ValueError,self.indexed,'primary',lambda r:'yes')
if __name__=='__main__':unittest.main()
