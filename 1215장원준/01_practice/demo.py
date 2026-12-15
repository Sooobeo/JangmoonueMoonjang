"""Deterministic, non-model controls for testing the CSV import and scoring."""
from pathlib import Path
import build_sets as bs
def create(out=bs.BASE):
    keys=bs.data(bs.BASE/'mini_private.csv')
    def visible(s):return '?' if s=='—' else s
    bs.dump(out/'demo_mini_rules.csv',[dict(id=r['id'],A=visible(r['shown_G']),B=visible(r['shown_M'])) for r in keys])
    observations={r['기업키']:r for r in bs.data(bs.NEW/'3차_재무.csv')}
    def both(r,s):return 'O' if int(r[s+'영업'])>0 and int(r[s+'순익'])>0 else 'X'
    ks=bs.data(bs.BASE/'period_private.csv')
    bs.dump(out/'demo_period_rules.csv',[dict(id=r['id'],A=both(observations[r['item']],'연간'),B=both(observations[r['item']],'최근')) for r in ks])
if __name__=='__main__':create()
