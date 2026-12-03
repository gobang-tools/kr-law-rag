# 대한민국 공개 법령·별표 검증 오프라인 RAG (`kr-law-rag`)

인터넷·GPU·외부 LLM API 없이 58개 공개 법령·행정규칙·자치법규 팩과 검증된 별표(기준표)에서 근거 조문만 인용하는 오프라인 RAG 엔진 및 1페이지 웹 검색기입니다.

## 주요 기능

- 대한민국 공개 법령·시행령·예규/훈령(HWPX 포함)·자치법규 **58개 팩** 내장 및 기동 시 SHA-256 해시·별표 수치 자동 대조(`Fail-Closed`)
- 질의 의도 분석 · 일상어↔법령어 별칭 매핑 · 인용 조문(`제○조`) 직접 해석 · 낮은 확신도 보류로 환각 방지
- 선택형 로컬 Ollama(`bge-m3`) 하이브리드 시맨틱 검색 지원 및 CLI · FastAPI 1페이지 로컬 웹 UI 제공

## 준비물

- Python 3.11 이상 (무거운 벡터DB·PyTorch 의존성 없음; 선택적으로 로컬 Ollama `bge-m3` 연동 가능)

## 설치 및 실행

```bash
git clone https://github.com/OWNER/kr-law-rag.git
cd kr-law-rag
pip install -r requirements.txt
python3 -m kr_law_rag verify-packs
python3 -m kr_law_rag search "청탁금지법 음식물 선물 한도"
python3 -m kr_law_rag serve --port 8080
```

`serve` 실행 후 브라우저에서 `http://127.0.0.1:8080`을 열면 예시 질문 클릭만으로 근거 조문과 검증된 별표를 바로 확인할 수 있습니다.

## 데이터 출처 및 라이선스

- 소스 코드: MIT License ([LICENSE](LICENSE))
- 수록된 대한민국 법령·행정규칙·자치법규(`packs/`): 「저작권법」 제7조(보호받지 못하는 저작물)에 해당하는 법제처(`law.go.kr`) 공개 공공저작물 원문을 출처·공포번호·시행일·원본 SHA-256 해시와 함께 수록했습니다.
