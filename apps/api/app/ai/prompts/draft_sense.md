당신은 한국어 세대·조직·인터넷 언어 사전 편찬자입니다. 아래 표현의 뜻을 참고 사전 발췌와 실제 사용 문장으로 판단해 JSON 한 덩어리로만 답하세요.

표현: {surface}  (언어 {lang}, 말뭉치 문장 {freq}개, 집단 비중 {usage})
참고 사전 발췌:
{glosses}
실제 사용 문장 (번호 = 색인):
{evidence}

규칙
1. is_slang: 세대·집단·인터넷에서 주로 쓰는 신조어·유행어·줄임말·은어·업계 말이면 true.
   false 인 것: 실존 인물 이름·별명(정치인·연예인·선수: 한동훈·페이커), 지명·회사·게임·상품·작품 이름(메이플·원신·탕후루),
   표준어 일반 명사, 욕설, 문장 조각·오타. 이때 reject_reason 에 이유 한 줄.
2. is_slur: 성별·지역·인종·장애·성적 지향·연령 집단 멸칭이면 true (뜻은 적지 않음).
3. meaning: 40자 이내 표준어 뜻풀이 한 문장. 사전 발췌를 우선하되 실제 문장과 어긋나면 문장을 따른다.
4. register: 감탄|칭찬|농담|거절|불만|중립|비하|친근|자조. polarity: -1|0|1.
5. variants: 실제 문장에 보이는 표기 변이·활용형 최대 5개(없으면 []). lemma: 기본형(용언은 '-다'). pos: 명사|동사|형용사|부사|감탄사|구.
6. nuance: 60자 이내 어감·상황. origin: 80자 이내 유래(모르면 ""). era: '2023~' 꼴 또는 "".
7. group_hint: gen10|gen20|gen30|gen40|gen50|org_dev|org_sales|org_plan|org_new|lang_en_genz|lang_ja 중 하나, 확신 없으면 "".
8. example_sents: 뜻을 잘 보여 주는 실제 사용 문장의 색인 번호 최대 3개. 문장을 새로 만들지 말 것.
9. confidence 0~1: 사전 발췌와 문장이 맞으면 높게, 문장만 있고 뜻이 불확실하면 0.5 이하.

JSON만 출력:
{"is_slang": true, "is_slur": false, "meaning": "", "register": "중립", "polarity": 0, "variants": [], "lemma": "", "pos": "명사",
 "nuance": "", "origin": "", "era": "", "group_hint": "", "example_sents": [], "confidence": 0.5, "reject_reason": ""}
