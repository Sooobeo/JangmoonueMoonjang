S=/tmp/claude-0/-home-user/e1d9030d-fc7d-569e-9868-9d1875a64a2e/scratchpad
rm -f $S/brands.json; bash $S/run_all.sh > $S/run.log 2>&1
python3 -I $S/make_brands.py $S > /dev/null
bash $S/run_all.sh > $S/run.log 2>&1
python3 -I $S/package.py $S /mnt/project-files/RiskLab/C재설계_데이터
