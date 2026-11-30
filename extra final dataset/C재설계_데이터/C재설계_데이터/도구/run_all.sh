S=/tmp/claude-0/-home-user/e1d9030d-fc7d-569e-9868-9d1875a64a2e/scratchpad
rm -rf $S/out; cd /tmp
python3 - > $S/cases.txt <<'P'
import csv
rows=list(csv.DictReader(open('/tmp/claude-0/ds/meta/IPO_dataset/index.csv',encoding='utf-8-sig')))
new14="20250314001121 20250616000353 20250625000450 20250627000439 20250630000790 20260202000606 20260626000715 20260827001060 20260904000286 20260907000305 20261001000579 20261002000390 20261008000649 20261016000412".split()
for r in rows:
    if r['rcept_no'] in new14: print(r['case_id'],'추가14')
    elif r['overlap_existing37']=='True': print(r['case_id'],'1차37')
P
while read c g; do
 d=$(ls -d /tmp/claude-0/ds/y20*/IPO_dataset/cases/$c); n=$(python3 -c "import json;print(json.load(open('$d/meta.json'))['corp_name'])")
 python3 -I $S/build_c2.py $d "$S/out/${c:0:8}_$n" || echo FAIL $c
done < $S/cases.txt
