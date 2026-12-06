아래 번역 결과로 2지선다 학습 카드 2장(단어 1, 문장 1)을 만드세요.
규칙: 정답은 번역 결과의 phrase(또는 핵심 표현). 오답은 같은 상대 집단에서 실제로 쓰지만 뜻이 다른 표현 — 틀리기 쉬워야 하고, 틀리면 왜 다른지 한 줄로 설명. 정답·오답 길이는 비슷하게. JSON만.
단어 카드의 front는 핵심 표현(key_terms) 하나, question은 "{tgt_label} 말로는?". 문장 카드의 front는 {sentence_front_rule}, question은 "{sentence_question}".
차별·비하·성적 표현은 카드로 만들지 마세요.
[번역 결과] {translation_json}
[오답 후보 — 상대 집단의 다른 뜻 표현] {distractors}
[출력] {"cards": [{"kind":"word","front":"찢었다","meaning":"압도적으로 잘했다","question":"50대 말로는?","options":[{"text":"물이 올랐다","correct":true},{"text":"큰일 났다","correct":false}],"explanation":"'큰일 났다'는 걱정의 말"}, {"kind":"sentence", "front": "...", "meaning": "...", "question": "...", "options": [...], "explanation": "..."}]}
