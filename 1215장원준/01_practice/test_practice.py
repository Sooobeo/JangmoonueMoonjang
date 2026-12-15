import unittest,sys,tempfile,json
from pathlib import Path
here=Path(__file__).resolve().parent
sys.path.insert(0,str(here.parent))
import run,build_sets
class TestPractice(unittest.TestCase):
    def setUp(self):
        self.t=tempfile.TemporaryDirectory();self.addCleanup(self.t.cleanup)
    def inputs(self,k,fn):
        dst=Path(self.t.name)/'test.csv'
        keys=build_sets.data(here/(k+'_private.csv'))
        build_sets.dump(dst,[dict(id=r['id'],A=fn(r),B=fn(r)) for r in reversed(keys)])
        return run.report(dst,k)
    def test_gold(self):
        p=self.inputs('period',lambda r:r['y'])
        self.assertEqual(p['changed']['A']['both_right'],2)
        self.assertEqual(p['same']['B']['both_right'],14)
        self.assertEqual(p['overall']['observed_joint_wrong'],0)
    def test_echo(self):
        q=self.inputs('mini',lambda r:r['shown_G'] if r['cond']!='BLIND' else '?')
        self.assertEqual(q['W11_minus_W00']['complete_only_pp'],100)
    def test_all_defer(self):
        q=self.inputs('mini',lambda r:'NA')
        self.assertEqual(q['W11_minus_W00']['all_item_bounds_pp'],[-100,100])
    def test_reject_blank(self):
        with self.assertRaises(ValueError):self.inputs('mini',lambda r:'')
    def test_embedded(self):
        s=(here.parent/'00_START.html').read_text('utf8')
        obj=json.loads(s.split('id="data">',1)[1].split('</script>',1)[0])
        for k,n in [('mini',12),('period',32),('primary',519),('extra',111),('rule',48)]:
            self.assertEqual(len(obj[k]),n)
            loc=here if k in ('mini','period') else here.parent/'02_lab'/'out'
            orig={r['id']:r['prompt'] for r in map(json.loads,(loc/(k+'.jsonl')).read_text('utf8').splitlines())}
            label={r['id']:r['y'] for r in build_sets.data(loc/(k+'_private.csv'))}
            self.assertEqual({r['id']:r['prompt'] for r in obj[k]},orig)
            self.assertEqual({r['id']:r['y'] for r in obj[k]},label)
if __name__=='__main__':unittest.main()
