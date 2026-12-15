"""Verify an extracted kit in a disposable directory. Never call a model."""
import hashlib,shutil,subprocess,sys,tempfile
from pathlib import Path
root=Path(__file__).resolve().parent
def check(rule,msg):
    if not rule: raise RuntimeError(msg)
def normalized(p):return p.read_bytes().replace(b'\r\n',b'\n')
def run(folder,*parts):
    c=subprocess.run([sys.executable,'-B','-X','utf8',*parts],cwd=folder,stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
    if c.returncode:
        print(c.stdout.decode('utf8','replace'));raise SystemExit(c.returncode)
    print('OK',folder.name,' '.join(parts),next((s for s in c.stdout.decode('utf8','replace').splitlines() if s.startswith('Ran ')),''))
if (root/'SHA256SUMS.txt').exists():
    for line in (root/'SHA256SUMS.txt').read_text('utf8').splitlines():
        expect,name=line.split('  ',1)
        check(hashlib.sha256((root/name).read_bytes()).hexdigest()==expect,'file changed: '+name)
    print('OK SHA256')
with tempfile.TemporaryDirectory() as td:
    x=Path(td)/'kit'
    shutil.copytree(root,x)
    for name in ['prepare.py','contrast.py','test_core.py']:run(x,name)
    for f in (root/'out').iterdir():
        if f.is_file() and f.suffix in ('.jsonl','.csv'):
            check(normalized(f)==normalized(x/'out'/f.name),'stale '+f.name)
    run(x/'precision','verify_per.py')
    for f in ['results.csv','result.txt']:
        check(normalized(root/'precision'/f)==normalized(x/'precision'/f),'stale '+f)
    for sub,tests in [('precision',['test_verify_per.py']),('transfer',['test_transfer.py']),('ranking',['test_rank_pilot.py','test_path.py'])]:
        for test in tests:run(x/sub,test)
    print('OK outputs and unit tests. No model responses or human labels were generated.')
