#!/bin/sh
# 가짜 모델로 전체 흐름을 한 번 돌려 코드가 도는지 확인한다. 결과 숫자는 의미 없다.
# 사용: sh 도구/selftest.sh   (키트 폴더에서)
set -e
K=$(cd "$(dirname "$0")/.." && pwd)
W="$K/work_selftest"
# 데이터 위치: DATA_DIR 환경 변수 > 키트 안 data/C재설계_데이터 > 키트 옆 C재설계_데이터
if [ -n "$DATA_DIR" ]; then D="$DATA_DIR"; elif [ -d "$K/data/C재설계_데이터" ]; then D="$K/data/C재설계_데이터"; else D="$K/../C재설계_데이터"; fi
rm -rf "$W"; mkdir -p "$W"
cat > "$W/config.json" <<JSON
{"data_dir": "$D", "cases": "clean2026",
 "models": [{"name": "M1", "provider": "mock", "behavior": "mixed"},
            {"name": "M2", "provider": "mock", "behavior": "mixed"}],
 "baseline_models": [{"name": "M3", "provider": "mock", "behavior": "mixed", "share": 0.3}],
 "resamples": 4, "twin_realizations": 2, "max_planted_per_case": 2, "seed": 1, "bootstrap": 200}
JSON
python3 -I "$K/도구/step1_build.py" "$W"
python3 -I "$K/도구/run_jobs.py" "$W" 1 --workers 4 | tail -1
python3 -I "$K/도구/step2_plant.py" "$W"
python3 -I "$K/도구/run_jobs.py" "$W" 2 --workers 8 | tail -1
python3 -I "$K/도구/analyze.py" "$W" > "$W/결과표.md"
echo "OK: $W/결과표.md"
