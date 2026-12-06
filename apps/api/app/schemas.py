"""Pydantic 요청·응답 스키마 — 필드명은 본 개발명세서 5장과 같다."""

from datetime import date, datetime
from typing import Any, Generic, Literal, TypeVar

from pydantic import BaseModel, ConfigDict, Field, field_validator

InputMode = Literal["type", "voice", "file"]
Mood = Literal["감탄", "칭찬", "농담", "거절", "불만", "중립"]
MOODS: tuple[str, ...] = ("감탄", "칭찬", "농담", "거절", "불만", "중립")


class ApiError(BaseModel):
    code: str
    message: str
    hint: str | None = None


T = TypeVar("T")


class Envelope(BaseModel, Generic[T]):
    """모든 응답의 봉투 {data, error} (5장). Envelope[X]로 쓰면 OpenAPI에 data 타입이 들어간다."""

    data: T | None = None
    error: ApiError | None = None


class ErrorEnvelope(BaseModel):
    """에러 응답 봉투 (4xx·5xx): data는 null, error에 code·message·hint."""

    data: None = None
    error: ApiError


class OkOut(BaseModel):
    ok: bool = True


class DevLinkOut(BaseModel):
    ok: bool = True
    dev_link: str | None = None  # APP_ENV=dev + MAIL_PROVIDER=console 일 때만


class HealthOut(BaseModel):
    ok: bool
    db: bool
    llm: bool


def _check_codes(v: list[str]) -> list[str]:
    v = [c.strip() for c in v if c and c.strip()]
    if not v:
        raise ValueError("집단을 1개 이상 고르세요")
    if len(v) > 6:
        raise ValueError("집단은 6개까지")
    return v


# ---------- groups ----------
class GroupOut(BaseModel):
    id: int
    axis: Literal["gen", "org", "lang"]
    code: str
    label: str


# ---------- translate ----------


class SourceRef(BaseModel):
    term: str
    group: str
    status: str


class TranslateResult(BaseModel):
    id: str
    phrase: str
    meaning: str = ""
    mood: str = "중립"
    register: str = ""
    foreign: dict[str, str] = Field(default_factory=dict)
    context_hint: str = ""
    confidence: float = 0.0
    sources: list[SourceRef] = Field(default_factory=list)
    gloss_regenerated: bool = False
    # 본 명세 6.1 '사전 응답' 배지용 (dict | llm | fallback)
    answered_by: Literal["dict", "llm", "fallback"] = "llm"


# ---------- context ----------


class Comparison(BaseModel):
    group: str
    verdict: str
    detail: str = ""
    basis: Literal["사전", "추정"] = "추정"
    polarity: int = 0
    role: Literal["now", "prev", "gen"] = "now"  # 화면의 '지금 조직 / 이전 직장 / 세대' 구분


class Recommendation(BaseModel):
    say: str
    why: str = ""


class ContextChips(BaseModel):
    relation: str = "미지정"
    situation: str = "미지정"
    mood: str = "미지정"


class ContextResult(BaseModel):
    comparisons: list[Comparison]
    recommendation: Recommendation
    chips: ContextChips


# ---------- cards ----------
class CardOption(BaseModel):
    text: str
    correct: bool


class CardContext(BaseModel):
    """정답 뒤에 보여 주는 맥락 (ADR-012): 예문·상황·어감·다른 데서는."""

    example: str = ""
    situation: str = ""
    nuance: str = ""
    other_label: str = ""
    other_meaning: str = ""
    topic: str = ""


class CardOut(BaseModel):
    id: int
    kind: Literal["word", "sentence"]
    label: str
    front: str
    meaning: str
    question: str
    options: list[CardOption]
    explanation: str
    seed: bool = False
    # ADR-012 퀴즈 종류: meaning(뜻 고르기)·scene(상황극)·cloze(빈칸)·vibe(눈치: 어감)·contrast(같은 말 다른 뜻)·
    # reverse(말 고르기)·phrase(우리 팀 말로는). 빈 문자열 = 예전 카드
    quiz: str = ""
    term_id: int | None = None
    context: CardContext | None = None


# ---------- dict ----------
class TermOut(BaseModel):
    term_id: int
    term: str
    meaning: str
    group: str
    status: str


# ---------- 본 개발 (Phase 2) 계약 — 개발명세서 5장 ----------


class Tokens(BaseModel):
    access_token: str
    refresh_token: str
    token_type: Literal["bearer"] = "bearer"
    expires_in: int


class SignupIn(BaseModel):
    email: str = Field(min_length=3, max_length=254, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    password: str = Field(min_length=8, max_length=128)
    nickname: str | None = Field(default=None, max_length=40)
    agree_terms: bool = True  # 필수 약관 2개 동의 (화면에서 강제)
    agree_marketing: bool = False


class LoginIn(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=1, max_length=128)


class RefreshIn(BaseModel):
    refresh_token: str


class OAuthIn(BaseModel):
    code: str
    redirect_uri: str
    state: str  # GET /auth/oauth/{provider}/url 이 준 url의 state 그대로


class OAuthUrlOut(BaseModel):
    url: str


class TokenIn(BaseModel):
    token: str


class ForgotIn(BaseModel):
    email: str = Field(min_length=3, max_length=254)


class ResetIn(BaseModel):
    token: str
    password: str = Field(min_length=8, max_length=128)


class GroupPick(BaseModel):
    gen: str | None = None
    orgs: list[str] = Field(default_factory=list)
    lang: str | None = None


class GroupsIn(BaseModel):
    my: GroupPick
    target: GroupPick


class NotifySettings(BaseModel):
    learn: bool = True
    learn_time: str = Field(default="09:00", pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    transcribe: bool = True
    answer: bool = True
    # 역공학 과제(Todoist 리마인더, benchmark/todoist): 기기(OS) 알림 켜짐 · 스누즈(이 시각까지 보류, ISO 8601)
    os: bool = False
    snooze_until: str | None = Field(default=None, max_length=40)
    # 11주차 피벗(ADR-015): 기한 알림 · 알림 시각 · 시즌 알림(사업주 B). 기한별 스누즈는 deadlines.snooze_until
    deadline: bool = True
    deadline_time: str = Field(default="09:00", pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    season: bool = True


class NotifyPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")  # 모르는 알림 키는 422
    learn: bool | None = None
    learn_time: str | None = Field(default=None, pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    transcribe: bool | None = None
    answer: bool | None = None
    os: bool | None = None
    snooze_until: str | None = Field(default=None, max_length=40)  # "" 이면 스누즈 해제
    deadline: bool | None = None
    deadline_time: str | None = Field(default=None, pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    season: bool | None = None


class LevelOut(BaseModel):
    group: str
    level: int  # 0 = 미인증, 1~5
    points: int
    certified: bool  # 첫 채택까지 받았는지 (ADR-003)
    suspended_until: str | None = None
    next_level_points: int | None = None  # 다음 레벨 하한 점수 (Lv5·미인증이면 None)
    adoptions_to_next: int | None = None  # 다음 레벨까지 채택 몇 번 (보상 단가 기준)


class MeStats(BaseModel):
    saved: int
    streak: int
    adopted: int


class MeOut(BaseModel):
    id: int
    email: str | None
    nickname: str
    email_verified: bool
    my: GroupPick
    target: GroupPick
    save_original: bool
    notify: NotifySettings
    subscription: str
    levels: list[LevelOut]
    stats: MeStats
    # 11주차 피벗(ADR-015)
    segment: Literal["", "A", "B"] = ""
    doc_lang: str = "ko"
    doc_level: Literal["easy", "detail"] = "easy"


class AuthOut(BaseModel):
    user: MeOut
    tokens: Tokens
    dev_link: str | None = None  # APP_ENV=dev + MAIL_PROVIDER=console 일 때만 (인증 메일 링크)


class SettingsIn(BaseModel):
    save_original: bool | None = None
    notify: NotifyPatch | None = None
    nickname: str | None = Field(default=None, max_length=40)
    segment: Literal["A", "B"] | None = None
    doc_lang: Literal["ko", "en", "zh", "vi", "ja"] | None = None
    doc_level: Literal["easy", "detail"] | None = None


class TranslateIn2(BaseModel):
    text: str = Field(min_length=1, max_length=2000)
    src_group_ids: list[int] = Field(min_length=1, max_length=6)
    tgt_group_ids: list[int] = Field(min_length=1, max_length=6)
    input_mode: InputMode = "type"
    stream: bool = False
    # 선택 (v1.1, ADR-008 ⑤): 해설 칩과 같은 관계·상황·분위기. 프롬프트에만 쓰고 저장하지 않는다
    relation: str | None = Field(default=None, max_length=20)
    situation: str | None = Field(default=None, max_length=20)
    mood: str | None = Field(default=None, max_length=20)

    @field_validator("text")
    @classmethod
    def _not_blank(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("문장을 입력하세요")
        return v


class SaveOut(BaseModel):
    saved_item_id: int
    job_id: int
    new_job: bool = True  # False면 이미 저장한 번역 — 기존 작업 id


class ContextIn2(BaseModel):
    text: str = Field(min_length=1, max_length=2000)
    src_group_ids: list[int] = Field(min_length=1, max_length=6)
    tgt_group_ids: list[int] = Field(min_length=1, max_length=6)
    relation: str | None = Field(default=None, max_length=20)
    situation: str | None = Field(default=None, max_length=20)
    mood: str | None = Field(default=None, max_length=20)


class JobOut(BaseModel):
    id: int
    kind: str
    status: Literal["queued", "running", "done", "failed"]
    result: dict[str, Any] | None = None
    error: str | None = None


class JobRef(BaseModel):
    job_id: int


class TodayOut(BaseModel):
    cards: list[CardOut]
    done: int
    streak: int
    goal: int  # 하루 목표 (CARDS_PER_DAY, 기본 5)


class ReviewIn(BaseModel):
    correct: bool


# ---------- 학습 홈·코스·세션 (ADR-012) ----------
class WeekDay(BaseModel):
    day: str  # 월~일
    date: str  # YYYY-MM-DD (KST)
    done: bool
    today: bool


class OtherMeaning(BaseModel):
    label: str
    meaning: str


class WordOfDay(BaseModel):
    term_id: int
    surface: str
    meaning: str
    nuance: str
    register: str
    example: str
    situation: str
    group: str
    label: str
    others: list[OtherMeaning]
    used_today: bool  # '오늘 써 봤어요' 미션 완료


class CourseOut(BaseModel):
    code: str  # 주제(topic) 또는 특별 코스 코드
    title: str
    topic: str
    day: int  # 출근 n일차 (코스 순서)
    total: int
    learned: int
    mastered: int
    due: int  # 복습 기한이 된 카드 수
    special: bool = False  # '같은 말, 다른 뜻' 같은 특별 코스


class LearnHome(BaseModel):
    org: str
    org_label: str
    done: int
    goal: int
    streak: int
    due: int  # 오늘 풀 카드 수 (기한 지난 카드)
    total: int  # 우리 조직 사전 표현 수
    learned: int
    mastered: int
    fit: int  # 적응 지수 0~100 = mastered/total
    days_left: int | None  # 이 속도면 졸업까지 n일 (속도 없으면 None)
    week: list[WeekDay]
    word: WordOfDay | None
    courses: list[CourseOut]
    review_count: int  # 틀린 적 있는 카드 수
    exam_ready: bool


class SessionIn(BaseModel):
    mode: Literal["today", "course", "review", "exam"]
    course: str | None = Field(default=None, max_length=24)
    size: int = Field(default=8, ge=1, le=20)


class SessionOut(BaseModel):
    mode: str
    title: str
    course: str | None
    cards: list[CardOut]


class CourseTerm(BaseModel):
    term_id: int
    surface: str
    meaning: str
    status: Literal["new", "learning", "mastered"]
    kinds: int  # 풀어 본 퀴즈 종류 수


class CourseDetail(BaseModel):
    code: str
    title: str
    day: int
    total: int
    terms: list[CourseTerm]


class UsedIn(BaseModel):
    term_id: int


class UsedOut(BaseModel):
    done: int
    streak: int
    already: bool


class VoteCounts(BaseModel):
    use: int = 0
    different: int = 0
    unknown: int = 0


class ReviewOut(BaseModel):
    next_due: datetime
    score_delta: int
    done: int
    streak: int


class EquivalentOut(BaseModel):
    group: str
    phrase: str


class ExampleOut(BaseModel):
    text: str
    situation: str


class SenseOut(BaseModel):
    id: int
    group: str
    meaning: str
    register: str
    polarity: int
    verified: bool
    equivalents: list[EquivalentOut]
    examples: list[ExampleOut]


class TermDetail(BaseModel):
    term_id: int
    term: str
    variants: list[str]
    lang: str
    status: str
    senses: list[SenseOut]
    hidden_examples: int = 0  # safe 토글로 가린 예문 수


class QuestionIn(BaseModel):
    text: str = Field(min_length=2, max_length=300)
    target_group_id: int
    anonymous: Literal[True] = True  # 항상 익명


class AiAnswer(BaseModel):
    known: bool
    meaning: str = ""
    origin: str = ""
    as_my_group: str = ""
    confidence: float = 0.0
    label: Literal["높음", "낮음"] = "낮음"


class AnswererOut(BaseModel):
    nickname: str
    level: int
    certified: bool
    team: bool


class AnswerOut(BaseModel):
    id: int
    text: str
    answerer: AnswererOut
    adopted: bool
    created_at: datetime
    is_mine: bool  # 내가 쓴 답변
    can_adopt: bool  # 내가 질문자이고 아직 채택 전
    can_report: bool  # 내가 신고할 수 있음 (질문자 또는 그 집단 인증 회원·팀, 남의 답, 아직 신고 전)


class QuestionOut(BaseModel):
    id: int
    text: str
    term: str | None
    target_group: str
    status: str
    ai_answer: AiAnswer | None
    in_dictionary: TermOut | None = None  # 이미 사전에 있으면 "사전에 있어요"
    is_mine: bool  # 질문자 신원 대신 서버가 계산 (ADR-004)
    created_at: datetime
    answers: list[AnswerOut] = Field(default_factory=list)


class QuestionListItem(BaseModel):
    id: int
    text: str
    target_group: str
    status: str
    answers: int
    is_mine: bool
    created_at: datetime


class AnswerIn(BaseModel):
    text: str = Field(min_length=2, max_length=500)


class AdoptOut(BaseModel):
    answer: AnswerOut
    dictionary_entry_id: int | None
    reward: int


class ReportIn(BaseModel):
    reason: str = Field(default="", max_length=200)


class NotificationOut(BaseModel):
    id: int
    kind: str
    body: str
    ref: dict[str, Any]
    read: bool
    created_at: datetime


class QuizQuestion(BaseModel):
    id: int  # sense_id
    term: str
    options: list[str]


class QuizOut(BaseModel):
    group: str
    questions: list[QuizQuestion]
    pass_mark: int  # 이만큼 맞히면 Lv1 (기본 4/5)
    quiz_token: str  # 이 문항 세트에 묶인 1회용 서명 토큰 — 채점 때 그대로 돌려준다
    attempts_left: int  # 오늘 남은 응시 횟수


class QuizAnswer(BaseModel):
    id: int
    choice: str


class QuizIn(BaseModel):
    group: str
    quiz_token: str
    answers: list[QuizAnswer] = Field(min_length=1, max_length=10)


class QuizResult(BaseModel):
    passed: bool
    correct: int
    total: int
    level: int


class CandidateOut(BaseModel):
    sense_id: int
    term_id: int
    term: str
    group: str
    meaning: str
    equivalents: list[EquivalentOut]
    votes: VoteCounts
    my_vote: str | None


class VoteIn(BaseModel):
    vote: Literal["use", "different", "unknown"]
    equivalent: str | None = Field(default=None, max_length=200)


# ---------- lookup (ADR-011: 조직 말 온보딩 학습 — 단어 조회) ----------
class LookupSenseOut(BaseModel):
    group: str
    label: str
    axis: str
    meaning: str
    nuance: str = ""
    register: str = ""
    polarity: int = 0
    verified: bool = False
    examples: list[str] = Field(default_factory=list)


class LookupOut(BaseModel):
    query: str
    term: str | None = None  # 사전 표제어 (히트했을 때)
    mine: LookupSenseOut | None = None  # 우리 조직(내 집단)에서의 뜻
    others: list[LookupSenseOut] = Field(default_factory=list)  # 다른 데서는 (같은 말 다른 뜻)
    team_phrases: list[str] = Field(default_factory=list)  # 우리 조직 말로는 (퀴즈 정답용 등가 표현)
    meaning: str = ""  # 화면 머리에 보여 줄 뜻 (mine > 지식DB > 없음)
    basis: Literal["사전", "말뭉치", "지식DB", "모름"] = "모름"
    confidence: float = 0.0
    hint: str = ""
    sources: list[dict[str, str]] = Field(default_factory=list)  # 지식DB 출처 {title,url}
    evidence_count: int = 0  # 말뭉치 사용례 수
    examples: list[str] = Field(default_factory=list)  # 사용례(사전 예문 또는 말뭉치)
    safe: bool = True  # 수위 높은 표현 가리기(요청 토글) — 켜져 있으면 예문·등가 표현에서 가린다
    hidden: int = 0  # 가린 예문·표현 수 (safe일 때)
    explicit: bool = False  # 찾은 말 자체가 수위 높은 표현


class LookupSaveIn(BaseModel):
    term: str = Field(min_length=1, max_length=40)
    meaning: str = Field(min_length=1, max_length=200)
    my_group: str = Field(min_length=1, max_length=40)
    other_meaning: str | None = Field(default=None, max_length=200)  # 오답 보기로 쓸 '다른 데서의 뜻'
    team_phrases: list[str] = Field(default_factory=list, max_length=5)
    origin_group: str | None = Field(default=None, max_length=40)  # 이 말이 주로 쓰이는 집단 (카드 라벨)

    @field_validator("term", "meaning")
    @classmethod
    def _not_blank(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("비어 있어요")
        return v.strip()


class LookupSaveOut(BaseModel):
    cards: int
    card_ids: list[int] = Field(default_factory=list)
    already: bool = False  # 같은 카드가 이미 있음


# ---------- 문서 읽기 (11주차 피벗, ADR-015) — 개발명세서 부록 v1.5 ----------
DocLang = Literal["ko", "en", "zh", "vi", "ja"]
DocLevel = Literal["easy", "detail"]
DocSource = Literal["paste", "photo", "pdf", "voice", "sample"]
Severity = Literal["high", "mid", "low", "info"]
Provenance = Literal["sourced", "computed", "derived", "season", "user"]


class DocAnalyzeIn(BaseModel):
    text: str = Field(min_length=1, max_length=60_000)
    doc_type: str | None = Field(default=None, max_length=24)  # 비우면 자동 인식
    lang: DocLang = "ko"
    level: DocLevel = "easy"
    source: DocSource = "paste"
    llm: bool = False  # true 면 쉬운 설명·다국어·추가 발견까지 (느림). 화면은 false → true 순으로 두 번 부른다
    doc_id: int | None = None  # 이미 저장한 문서를 다시 점검(AI 단계)할 때
    sample: str | None = Field(default=None, max_length=16)  # 가상 예시 문서 코드
    segment: Literal["A", "B"] | None = None  # 비회원이 고른 세그먼트


class FactOut(BaseModel):
    key: str
    label: str
    value: str


class FindingOut(BaseModel):
    id: int | None = None
    code: str
    severity: Severity
    title: str
    explain: str
    ai_note: str = ""  # AI가 덧붙인 '이 문서에서는' 한마디 (숫자·날짜가 원문과 맞는 것만)
    action: str
    basis: str
    confidence: float
    conf_label: Literal["높음", "보통", "낮음"]
    origin: Literal["rule", "ai"]
    expert: bool = False
    quote: str | None = None  # 원문 발췌 — 방금 분석했거나 원문 저장을 켠 경우에만
    start: int | None = None  # 원문(text) 안의 위치 — text 와 함께 올 때만
    end: int | None = None
    hl: list[list[Any]] = Field(default_factory=list)  # [[시작, 끝, 종류]] 발췌 안의 강조
    more: int = 0


class DocTermOut(BaseModel):
    """서류에 나온 사전 용어 한 개 ('용어' 탭, ADR-016). 뜻풀이는 사람이 쓴 사전 문안이다(LLM 0회)."""

    code: str
    term: str  # 서류에 적힌 한국어 표제어
    name: str  # 설명 언어로 보여 줄 이름
    domain: str
    domain_label: str
    explain: str
    check: str = ""  # 서류에서 확인할 것
    basis: str = ""  # 근거 법령 — 전문가 검수 전
    count: int  # 이 서류에 나온 횟수
    clause: str = ""  # 처음 나온 조항 ('특약 ③' · '공문 3번')
    quote: str | None = None  # 처음 나온 문장 — 방금 분석했거나 원문 저장을 켠 경우에만
    hl: list[list[Any]] = Field(default_factory=list)  # [[시작, 끝, 'term']] 발췌 안에서 이 말이 나온 자리
    spans: list[list[int]] = Field(default_factory=list)  # 원문(text) 안의 자리들 — text 와 함께 올 때만


class AnchorOut(BaseModel):
    key: str
    label: str
    date: str


class DeadlineOut(BaseModel):
    id: int | None = None
    document_id: int | None = None
    doc_title: str | None = None
    code: str
    title: str
    due_date: date
    dday: int  # 남은 날 (음수 = 지남)
    dlabel: str  # D-3 · D-day · D+2
    place: str
    note: str
    basis: str
    provenance: Provenance
    expert: bool
    confidence: float
    conf_label: Literal["높음", "보통", "낮음"]
    quote: str | None = None
    hl: list[list[Any]] = Field(default_factory=list)
    anchor: AnchorOut | None = None  # 기준일을 바꾸면 다시 계산할 수 있다
    verified: bool = False  # 사용자가 원문과 대조해 확인함
    done: bool = False
    snooze_until: datetime | None = None
    remind: bool = True
    sample: bool = False  # 가상 예시 문서에서 나온 기한


class LlmNote(BaseModel):
    available: bool  # 서버에 LLM이 켜져 있다 (AI 단계 호출 가능)
    used: bool  # 이 결과에 AI 설명이 반영됐다
    note: str = ""


class DocOut(BaseModel):
    id: int | None = None  # 비회원 체험은 저장하지 않는다 (null)
    saved: bool = False
    doc_type: str
    doc_type_label: str
    type_confidence: float
    type_candidates: list[dict[str, Any]] = Field(default_factory=list)
    title: str
    source: str
    lang: str
    level: str
    segment: str
    sample: bool = False
    summary: str
    facts: list[FactOut]
    findings: list[FindingOut]
    deadlines: list[DeadlineOut]
    checklist: list[str]
    warnings: list[str]
    counts: dict[str, int]
    terms: list[DocTermOut] = Field(default_factory=list)  # 이 서류에 나온 사전 용어 (나온 순서)
    text: str | None = None  # 정규화한 원문 — 분석 응답, 또는 원문 저장을 켠 문서
    text_saved: bool = False  # 서버에 원문이 저장돼 있다
    llm: LlmNote
    disclaimer: str
    created_at: datetime | None = None


class DocListItem(BaseModel):
    id: int
    title: str
    doc_type: str
    doc_type_label: str
    source: str
    sample: bool
    high: int
    findings: int
    deadlines: int  # 아직 처리하지 않은 기한 수
    next_due: date | None
    created_at: datetime
    terms: int = 0  # 이 서류에 나온 사전 용어 수


class GlossaryTermOut(BaseModel):
    code: str
    term: str
    name: str
    domain: str
    domain_label: str
    easy: str  # 쉬운 뜻 (설명 언어)
    detail: str  # 자세히 (한국어만)
    check: str
    basis: str
    aliases: list[str]


class GlossaryDomainOut(BaseModel):
    code: str
    label: str
    count: int


class GlossaryOut(BaseModel):
    """서류 용어 사전 전체 — 화면이 한 번 받아 찾기·거르기를 한다."""

    domains: list[GlossaryDomainOut]
    terms: list[GlossaryTermOut]


class TermCountOut(BaseModel):
    code: str
    count: int
    clause: str = ""


class DocTermsOut(BaseModel):
    """내 서류 한 건에 나온 용어 (용어 탭의 '내 서류')."""

    document_id: int
    title: str
    doc_type: str
    doc_type_label: str
    sample: bool
    created_at: datetime
    terms: list[TermCountOut]


class DocSampleOut(BaseModel):
    code: str
    title: str
    doc_type: str
    segment: str
    hint: str
    text: str


class DocTypeOut(BaseModel):
    """문서 유형 하나 — 서류를 넣기 전에도 그 종류의 '서명 전에 볼 것'을 보여 주려고 낸다 (유저테스트 2026-11-28)."""

    code: str
    label: str
    label_en: str
    segment: str
    checklist: list[str]


class DocGuideOut(BaseModel):
    types: list[DocTypeOut]
    rules: int  # 사람이 쓴 점검 규칙 수 ('어떻게 찾았나요?'에 쓴다)


class ExtractOut(BaseModel):
    text: str
    pages: int
    method: Literal["pdf_text", "ocr", "fake"]
    confidence: float
    warnings: list[str] = Field(default_factory=list)


class DocQaIn(BaseModel):
    text: str = Field(min_length=1, max_length=60_000)
    question: str = Field(min_length=2, max_length=300)
    doc_type: str | None = Field(default=None, max_length=24)
    lang: DocLang = "ko"
    level: DocLevel = "easy"


class QuoteOut(BaseModel):
    start: int
    end: int
    text: str


class DocQaOut(BaseModel):
    answer: str
    quotes: list[QuoteOut]
    grounded: bool  # 답의 근거 인용을 원문에서 확인했다
    unknown: bool  # 문서에 답이 없다
    by: Literal["llm", "search", "none"]
    note: str = ""


TrLang = Literal["en", "zh", "vi", "ja"]


class DocTranslateIn(BaseModel):
    """발췌 번역 (유저테스트 R4 '원문과 번역을 함께', ADR-019).
    화면이 이미 가진 발췌만 보낸다. 서버는 저장하지 않는다."""

    lang: TrLang
    quotes: list[str] = Field(min_length=1, max_length=20)
    doc_type: str | None = Field(default=None, max_length=24)

    @field_validator("quotes")
    @classmethod
    def _quotes(cls, v: list[str]) -> list[str]:
        out = [q.strip() for q in v]
        if any(not q or len(q) > 2000 for q in out):  # 글자 인식한 글은 문장이 길게 이어지기도 한다
            raise ValueError("발췌는 1~2000자")
        return out


class QuoteTrOut(BaseModel):
    ok: bool  # 검증을 통과한 번역이 있다
    text: str | None = None  # 번역 — 숫자·날짜·부정 표현이 원문과 같은 것만
    # [[시작, 끝, 종류]] 번역 안의 날짜·금액·부정 (원문 강조와 같은 종류)
    hl: list[list[Any]] = Field(default_factory=list)
    # mismatch = 원문과 달라 버림 · off = AI를 쓸 수 없음(꺼짐·예산) · failed = 받지 못함
    reason: Literal["ok", "mismatch", "off", "failed"]
    by: Literal["sample", "llm", "none"]  # sample = 예시 서류의 미리 둔 번역


class DocTranslateOut(BaseModel):
    lang: str
    items: list[QuoteTrOut]  # 보낸 순서 그대로


class SeasonOut(BaseModel):
    code: str
    title: str
    due_date: date
    dday: int
    dlabel: str
    place: str
    note: str
    basis: str
    added: bool  # 이미 내 기한에 넣었다


class BandOut(BaseModel):
    n: int
    title: str  # '이번 주 처리할 기한 3건'
    sub: str


class AlertPreview(BaseModel):
    deadline_id: int | None
    title: str  # '전입신고 D-3 · 11/28까지'
    body: str  # '주민센터 또는 정부24 · 특약 ③ 기준'


class DeadlineHome(BaseModel):
    segment: str
    scope: Literal["week", "month"]
    window_days: int
    count: int  # 배지 숫자 = 처리할 기한 수 (지난 기한 + 창 안의 기한)
    title: str  # '기한 카드' | '기한 달력'
    subtitle: str
    band: BandOut
    next: list[DeadlineOut]  # 다음 기한 3건
    later: list[DeadlineOut]
    done: list[DeadlineOut]
    season: list[SeasonOut]
    season_label: str | None
    season_tip: str | None
    alerts_on: bool
    alert_time: str
    season_on: bool
    preview: AlertPreview | None


class DeadlinePatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    done: bool | None = None
    snooze_until: str | None = Field(default=None, max_length=40)  # ISO 8601, "" 이면 해제
    verified: bool | None = None
    due_date: date | None = None  # 날짜를 직접 고친다 → provenance 'user'
    anchor_date: date | None = None  # 기준일을 바꾼다 → 같은 기준일을 쓰는 기한을 다시 계산
    remind: bool | None = None


class SeasonAddIn(BaseModel):
    code: str = Field(min_length=3, max_length=40)


class EventIn(BaseModel):
    name: str = Field(min_length=2, max_length=32, pattern=r"^[a-z0-9_]+$")
    props: dict[str, Any] = Field(default_factory=dict)


class MetricsOut(BaseModel):
    since: datetime
    days: int
    users: dict[str, int]
    funnel: dict[str, int]
    rates: dict[str, float | None]
    notes: list[str]
