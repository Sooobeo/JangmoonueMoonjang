# 두 로컬 모델의 답을 모으는 선택 실험

이 폴더에서 명령을 실행하세요. Python 표준 라이브러리만 씁니다. Windows에서 `python`을 찾지 못하면 `py`를 사용하세요. 모형 응답 시험과 계획 확인에는 Ollama나 인터넷이 필요 없습니다.

```bash
python -B -X utf8 test_local.py
python -B -X utf8 run_local.py --input ../01_practice/mini.jsonl --output mini.csv --model-a modela:latest --model-b modelb:latest
```

두 번째 명령은 12문항 × 2개 모델을 계획합니다. **기본값은 통신과 파일 쓰기가 없는 예행연습**입니다. 이 단계의 모델 이름은 예시입니다.

## 실제로 돌릴 때

1. 이 컴퓨터에 미리 설치한 Ollama 서버와 서로 다른 로컬 GGUF 텍스트 생성 모델 두 개가 필요합니다. 서버에서 `OLLAMA_NO_CLOUD=1`을 설정하고 재시작한 뒤 로그에서 `Ollama cloud disabled: true`를 확인하세요. 이 프로그램은 서버 설정을 바꾸거나 검사할 수 없습니다.
2. `ollama list`에서 서로 다른 두 모델의 NAME 전체를 확인하고 아래 `modela:latest`와 `modelb:latest`를 바꾸세요. 두 이름의 digest가 같으면 중단합니다. digest가 달라도 같은 계열일 수 있어 모델 계열도 따로 기록하세요.
3. 첫 명령은 두 문항씩만 실행합니다. `pilot.csv`를 확인한 뒤 전체 실험은 새 파일 이름을 사용하세요. **부분 실행이나 mini 결과는 본 실험 채점에 섞지 않습니다.**

```bash
python -B -X utf8 run_local.py --input ../01_practice/mini.jsonl --output pilot.csv --model-a modela:latest --model-b modelb:latest --limit 2 --run
python -B -X utf8 run_local.py --input ../02_lab/out/primary.jsonl --output primary_answers.csv --model-a modela:latest --model-b modelb:latest --run
python -B -X utf8 ../02_lab/score.py primary_answers.csv
```

선택 실험은 같은 모델 순서로 입력 파일을 `extra.jsonl`과 `rule.jsonl`로, 출력 파일을 각각 `extra_answers.csv`와 `rule_answers.csv`로 바꿔 실행합니다. 전부 수집하면 다음처럼 함께 채점합니다.

```bash
python -B -X utf8 ../02_lab/score.py primary_answers.csv --extra extra_answers.csv --rule rule_answers.csv
```

## 결과와 기록

- 모델마다 순서를 따로 섞습니다. 모델 입력은 문항별 `prompt` 한 건입니다. ID, 정답이나 이전 대화는 넣지 않습니다. 온도 0, 생성 시드 41, 생성 상한 256토큰입니다. 생각하기 설정은 모델 기본값입니다.
- 출력은 `id,A,B` CSV입니다. 앞뒤 공백을 제외한 O, X, ?만 인정합니다. 장문 등 형식 오류는 ERR, 빈 답·길이 제한 종료·통신 실패는 NA입니다. 180초 소켓 제한이 있고 자동 재시도는 없습니다. NA·ERR이 많으면 실행 조건부터 확인하세요.
- 출력명 뒤에 `.logs`가 붙은 별도 폴더에 계획과 모델 식별값, 순서(`plan.json`), 답변 원문과 시각(`raw.jsonl`), 실패 사유(`failures.jsonl`)를 둡니다. 입력 JSONL도 함께 보관하세요. 중단 시 남은 기록을 덮어쓰지 않으며 다시 시작할 때 새 출력명을 씁니다. 로그는 공유 ZIP에 넣지 마세요.
- 직접 통신 대상은 이 컴퓨터의 `127.0.0.1:11434` 하나입니다. 프록시·리다이렉트·모델 다운로드 경로를 쓰지 않습니다. 원격 태그나 속성, 로컬 메타데이터를 확인할 수 없는 모델은 거부합니다.

[Ollama 로컬 전용 설정](https://docs.ollama.com/faq#how-do-i-disable-ollamas-cloud-features) · [모델 목록](https://docs.ollama.com/api/tags) · [모델 정보](https://github.com/ollama/ollama/blob/main/docs/api.md#show-model-information) · [대화 요청](https://docs.ollama.com/api/chat)
