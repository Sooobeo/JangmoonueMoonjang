from pathlib import Path
import rank_path as rp,unittest
U=Path(__file__).with_name('toy_path.csv').read_bytes()
Y=Path(__file__).with_name('toy_gold.csv').read_bytes()
class PathTests(unittest.TestCase):
    def test_net(self):
        obj=rp.build_lock(U,rp.sha256(Y))
        for w in obj['runs']:
            self.assertTrue(all(sum(map(rp.F,v))==w['K'] for v in w['weights'].values()))
        for r in rp.compare(obj,Y):
            self.assertAlmostEqual(float(r['gained_weight'])-float(r['displaced_weight']),float(r['net_hits']),6)
            if r['method']=='Random':self.assertAlmostEqual(float(r['hits_method']),r['K']*r['conflict']/r['n'],7)
    def test_missing(self):
        r=next(iter(rp.parse(U,rp.U_COLUMNS).values()))
        x=rp.scores(dict(r,blind8='CM?MMMMM',direct='?'))
        self.assertEqual(x['Blind2'],[1]);self.assertIsNone(x['Blind8']);self.assertIsNone(x['Direct'])
    def test_gold(self):
        obj=rp.build_lock(U,rp.sha256(Y))
        with self.assertRaises(ValueError):list(rp.compare(obj,Y+b'x'))
if __name__=='__main__':unittest.main()
