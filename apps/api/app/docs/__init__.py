"""문서 읽기 (11주차 피벗, ADR-015): 받은 서류의 위험 신호와 기한을 원문 근거와 함께 뽑는다.

규칙이 먼저(LLM 0회로도 결과가 나온다), LLM은 쉬운 설명·다국어·추가 발견에만 — llm.py 가 app/ai/llm.py 를 통해 부른다.
이 패키지의 text·types·rules·deadlines·contrast·engine 은 DB·네트워크를 쓰지 않는 순수 함수다.
"""
