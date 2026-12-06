import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import type { FormEvent } from 'react'
import { api, errMessage, type Group, type LookupOut, type LookupSense } from '../api/client'
import { AppbarActions } from '../components/AppbarActions'
import { TermsNav } from '../components/TermsNav'
import { ErrorBox, LoadingDots } from '../components/Card'
import { SearchIcon } from '../components/Icons'
import { confidenceText, LOW } from '../lib/confidence'
import { features } from '../lib/features'
import { labelOf, myGroups, orgOf, shortLabel, tagClass, tgtGroups } from '../lib/labels'
import { qk } from '../queryClient'
import { useStore } from '../store'

// 먼저 눌러 볼 말: 사전에 있는 조직 표현(개발팀·기획팀) — '스파이크'는 '스파이크 치다'로 이어지는 부분 일치 예
const SAMPLES = ['나중에', '스파이크', '얼라인', '야크 털기']
const BASIS_HELP: Record<LookupOut['basis'], string> = {
  사전: '우리 사전에 있는 말',
  말뭉치: '커뮤니티 사용례로 추정',
  지식DB: 'AI가 조사해 쌓아 둔 뜻',
  모름: '확인된 뜻 없음',
}

/**
 * 찾기 (ADR-011 핵심 플로우 ①②③): 모르는 말 입력 → 우리 조직에서의 뜻 + 다른 데서는 어떻게 다른지 → 학습 카드로 저장.
 * 단어 조회라 문장 LLM 호출이 없다(사전 히트는 즉시). 사전에 없는 말만 AI가 조사한다(첫 조회 10~25초, 이후 즉시).
 */
export function Lookup() {
  const s = useStore()
  const { groups, me, you, lookupQuery, setLookupQuery, lookupSubmitted, submitLookup, recentLookups, showToast, hideExplicit, setHideExplicit } = s
  const authed = !!s.tokens
  const my = myGroups(me)
  const bg = tgtGroups(you).filter((c) => !my.includes(c))
  const org = orgOf(me)
  const orgLabel = org ? shortLabel(labelOf(groups, org)) : '우리 조직'
  const q = useQuery({
    queryKey: qk.lookup(lookupSubmitted, my, bg, hideExplicit),
    queryFn: () => api.lookup(lookupSubmitted, my, bg, hideExplicit),
    enabled: !!lookupSubmitted,
    staleTime: 5 * 60_000,
  })
  // 가벼운 게이미피케이션: 오늘 진도·연속일을 홈에서도 (로그인했을 때만)
  const today = useQuery({ queryKey: qk.today, queryFn: api.today, enabled: authed, staleTime: 30_000 })
  const onSubmit = (e: FormEvent) => {
    e.preventDefault()
    const t = lookupQuery.trim()
    if (!t) {
      showToast('찾을 말을 입력해 주세요')
      return
    }
    submitLookup(t)
  }
  const busy = q.isFetching

  return (
    <section className="screen active" id="lookup">
      <div className="appbar">
        <div>
          <h2>모르는 말 찾기</h2>
          <div className="sub">{orgLabel}에서는 이런 뜻 · 다른 데서는 이렇게</div>
        </div>
        <AppbarActions />
      </div>
      <TermsNav active="lookup" />
      <form className="search" role="search" onSubmit={onSubmit}>
        <SearchIcon />
        <input
          type="search"
          id="lookupInput"
          placeholder="예: 나중에, 스파이크, 얼라인"
          aria-label="찾을 말"
          value={lookupQuery}
          onChange={(e) => setLookupQuery(e.target.value)}
          autoComplete="off"
          maxLength={40}
          enterKeyHint="search"
        />
        <button className="btn primary full" type="submit" id="btnLookup" style={{ marginTop: 10 }} disabled={busy}>
          {busy ? '찾는 중…' : '찾기'}
        </button>
      </form>
      {recentLookups.length > 0 && (
        <div className="chips hscroll" style={{ marginTop: 10 }} role="group" aria-label="최근 찾은 말">
          {recentLookups.map((r) => (
            <button key={r} className={'chip' + (r === lookupSubmitted ? ' on' : '')} type="button" onClick={() => submitLookup(r)}>
              {r}
            </button>
          ))}
        </div>
      )}
      <div className="row" style={{ justifyContent: 'space-between', marginTop: 10, gap: 8, flexWrap: 'nowrap' }}>
        <span className="small muted" id="lblSafeLookup">
          수위 높은 표현 가리기
        </span>
        <button
          className="switch"
          type="button"
          role="switch"
          aria-checked={hideExplicit}
          aria-labelledby="lblSafeLookup"
          id="swSafeLookup"
          onClick={() => setHideExplicit(!hideExplicit)}
        ></button>
      </div>
      {authed && today.data && (
        <button className="yellowrow" type="button" id="lookupProgress" onClick={() => s.go('learn')}>
          <span>
            오늘 학습 {Math.min(today.data.done, today.data.goal)}/{today.data.goal} · 연속 {today.data.streak}일
          </span>
          <span aria-hidden="true">▸</span>
        </button>
      )}
      <div className="stack" style={{ marginTop: 12 }}>
        {busy && <LoadingDots label="찾는 중… 사전에 없는 말은 AI가 조사해요 (최대 30초)" />}
        {q.isError && !busy && <ErrorBox message={errMessage(q.error)} onRetry={() => q.refetch()} />}
        {q.data && !busy && <LookupResult key={q.data.query + (q.data.term ?? '')} d={q.data} org={org} orgLabel={orgLabel} />}
        {!lookupSubmitted && <Intro orgLabel={orgLabel} onPick={submitLookup} />}
      </div>
    </section>
  )
}

function LookupResult({ d, org, orgLabel }: { d: LookupOut; org: string; orgLabel: string }) {
  const s = useStore()
  const qc = useQueryClient()
  const authed = !!s.tokens
  const term = d.term ?? d.query
  // 생성 타입에서 기본값 있는 목록은 선택 필드라 빈 배열로 받는다
  const allOthers = d.others ?? []
  const examples = d.examples ?? []
  const teamPhrases = d.team_phrases ?? []
  const sources = d.sources ?? []
  const others = allOthers.filter((o) => o.group) // 지식DB의 '어감' 줄(집단 없음)은 비교 카드가 아니다
  const nuanceOnly = allOthers.find((o) => !o.group)
  const unknown = d.basis === '모름' || !d.meaning
  const hidden = d.hidden ?? 0
  const save = useMutation({
    mutationFn: () =>
      api.lookupSave({
        term,
        meaning: d.meaning,
        my_group: org || s.me.gen,
        other_meaning: others[0]?.meaning ?? null,
        team_phrases: teamPhrases,
        origin_group: others[0]?.group ?? null,
      }),
    onSuccess: (r) => {
      s.showToast(r.already ? '이미 저장한 말이에요 · 학습 탭에서 복습하세요' : `학습 카드 ${r.cards}장을 저장했어요`)
      qc.invalidateQueries({ queryKey: qk.today })
      qc.invalidateQueries({ queryKey: qk.me })
    },
    onError: (e) => s.showToast(errMessage(e)),
  })
  const onSave = () => {
    if (!authed) {
      s.requireLogin('lookup', '로그인하면 카드로 저장해 퀴즈로 복습할 수 있어요')
      return
    }
    save.mutate()
  }
  const head = d.mine
    ? `${shortLabel(d.mine.label)}에서는` // 내 조직 sense가 없고 내 세대 sense만 있으면 '20대에서는'
    : d.basis === '사전'
      ? `${orgLabel} 사전엔 아직 없어요 · 다른 데서는`
      : d.basis === '지식DB'
        ? 'AI가 조사한 뜻'
        : d.basis === '말뭉치'
          ? '커뮤니티 사용례로 추정'
          : '확인된 뜻 없음'

  return (
    <div className="card result pop" id="lookupResult" data-basis={d.basis} data-done="true">
      <span className="label ko">{head}</span>
      <div className="quote" style={{ marginTop: 6 }} id="lookupTerm">
        {term}
      </div>
      <div className="out" id="lookupMeaning" style={{ fontSize: 18, marginTop: 8 }} role={unknown ? 'alert' : undefined}>
        {unknown ? '아직 확인된 뜻이 없어요' : d.meaning}
      </div>
      <div className="meta">
        {d.mine?.nuance && (
          <div>
            <b>어감:</b> {d.mine.nuance}
          </div>
        )}
        {!d.mine && nuanceOnly && (
          <div>
            <b>어감:</b> {nuanceOnly.meaning}
          </div>
        )}
        <div className="row" style={{ gap: 6 }}>
          <span className="tag yellow">
            {d.basis} · {BASIS_HELP[d.basis]}
          </span>
          {!unknown && <span className={'tag ' + (d.confidence >= LOW ? 'teal' : 'danger')}>{confidenceText(d.confidence)}</span>}
          {d.mine?.register && <span className="tag">{d.mine.register}</span>}
          {d.evidence_count > 0 && <span className="tag">사용례 {d.evidence_count}건</span>}
          {d.explicit && <span className="tag danger">수위 높은 표현</span>}
        </div>
        {d.hint && <div className="muted">{d.hint}</div>}
        {hidden > 0 && (
          <div className="small muted" role="note" id="lookupHidden">
            수위 높은 예문·표현 {hidden}건을 가렸어요 ·{' '}
            <button className="linkbtn" type="button" onClick={() => s.setHideExplicit(false)}>
              보기
            </button>
          </div>
        )}
      </div>
      {examples.length > 0 && (
        <div style={{ marginTop: 10 }}>
          <span className="label ko">예문</span>
          <ul style={{ margin: '6px 0 0', paddingLeft: 18 }} id="lookupExamples">
            {examples.map((x) => (
              <li key={x} className="small">
                {x}
              </li>
            ))}
          </ul>
        </div>
      )}
      {teamPhrases.length > 0 && (
        <div style={{ marginTop: 10 }}>
          <span className="label ko">{orgLabel} 말로는</span>
          <div className="row" style={{ gap: 6, marginTop: 6 }} id="teamPhrases">
            {teamPhrases.map((p) => (
              <span key={p} className="chip on">
                {p}
              </span>
            ))}
          </div>
        </div>
      )}
      {others.length > 0 && (
        <div style={{ marginTop: 12 }}>
          <span className="label ko">다른 데서는</span>
          <div className="cmp" id="lookupOthers" style={{ marginTop: 6 }}>
            {others.map((o) => (
              <OtherCard key={o.group} o={o} groups={s.groups} />
            ))}
          </div>
        </div>
      )}
      {sources.length > 0 && (
        <p className="small muted" style={{ marginTop: 10 }}>
          출처:{' '}
          {sources.map((x, i) => (
            <span key={(x.url || x.title || '') + i}>
              {i > 0 && ' · '}
              {x.url ? (
                <a href={x.url} target="_blank" rel="noreferrer">
                  {x.title || x.url}
                </a>
              ) : (
                x.title
              )}
            </span>
          ))}
        </p>
      )}
      <div className="actions">
        {unknown ? (
          features.community ? (
            <button
              className="btn soft"
              type="button"
              onClick={() => {
                s.setAskDraft(`'${term}'가 뭐예요?`)
                if (authed) s.go('community-ask')
                else s.requireLogin('community-ask')
              }}
            >
              커뮤니티에 묻기
            </button>
          ) : (
            <span className="small muted">다른 표기로 다시 찾아보세요</span>
          )
        ) : (
          <button
            className="btn soft"
            type="button"
            onClick={() => {
              s.setDictQuery(term)
              s.setDictGroup('') // 다른 집단 뜻도 보이게 전체 필터로 연다
              if (authed) s.go('dictionary')
              else s.requireLogin('dictionary')
            }}
          >
            사전에서 보기
          </button>
        )}
        {save.isSuccess ? (
          <button className="btn primary" type="button" id="btnLookupReview" onClick={() => s.go('learn')}>
            저장됨 ✓ 바로 복습하기
          </button>
        ) : (
          <button className="btn primary" type="button" id="btnLookupSave" onClick={onSave} disabled={unknown || save.isPending}>
            {save.isPending ? '저장 중…' : '학습 카드로 저장'}
          </button>
        )}
      </div>
    </div>
  )
}

function OtherCard({ o, groups }: { o: LookupSense; groups: Group[] }) {
  const ex = o.examples?.[0]
  return (
    <div className="card" style={{ padding: 12 }}>
      <div className="who">
        <span className={'tag ' + tagClass(groups, o.group)} style={{ marginTop: 0 }}>
          {o.label}
        </span>
      </div>
      <div className="val" style={{ marginTop: 6 }}>
        {o.meaning}
      </div>
      {o.nuance && (
        <p className="small muted" style={{ marginTop: 4 }}>
          {o.nuance}
        </p>
      )}
      {ex && (
        <p className="small muted" style={{ marginTop: 4 }}>
          “{ex}”
        </p>
      )}
    </div>
  )
}

function Intro({ orgLabel, onPick }: { orgLabel: string; onPick: (q: string) => void }) {
  return (
    <div className="card" id="lookupIntro">
      <span className="label ko">이렇게 써요</span>
      <ol className="small" style={{ margin: '8px 0 0', paddingLeft: 18, lineHeight: 1.7 }}>
        <li>회의·단톡에서 모르는 말을 입력</li>
        <li>{orgLabel}에서의 뜻 + 다른 조직·세대에선 어떻게 다른지</li>
        <li>학습 카드로 저장</li>
        <li>학습 탭에서 퀴즈로 복습 — 연속일이 쌓여요</li>
      </ol>
      <p className="small muted" style={{ marginTop: 10 }}>
        먼저 눌러 보기
      </p>
      <div className="row" style={{ gap: 6, marginTop: 6 }}>
        {SAMPLES.map((t) => (
          <button key={t} className="chip" type="button" onClick={() => onPick(t)}>
            {t}
          </button>
        ))}
      </div>
    </div>
  )
}
