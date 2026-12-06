import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { api, errMessage, type DocSample } from '../api/client'
import { AddWays } from '../components/AddWays'
import { AppbarActions } from '../components/AppbarActions'
import { LoadingDots } from '../components/Card'
import { GuideSheet, PrivacyLine, Steps } from '../components/DocSheets'
import { LoginSheet } from '../components/LoginSheet'
import { MascotStatus } from '../components/Mascot'
import { forgetQuotes } from '../lib/docCache'
import { resetTr } from '../lib/quoteTr'
import { forgetChecks } from '../lib/docChecks'
import { track } from '../lib/docs'
import { tx } from '../lib/i18n'
import { useDropFile } from '../lib/useDropFile'
import { qk } from '../queryClient'
import { readClipboard } from '../lib/clipboard'
import { useStore } from '../store'

/** 가상 예시 문서 칩 — 고른 쪽의 것만 먼저 보이고 나머지는 '다른 예시'로 접는다 (유저테스트 R6: 첫 화면에 누를 것이 많다) */
export function SampleChips({ onPick, busy }: { onPick: (s: DocSample) => void; busy?: boolean }) {
  const segment = useStore((s) => s.segment)
  const [more, setMore] = useState(false)
  const q = useQuery({ queryKey: qk.docSamples, queryFn: api.docSamples, staleTime: 3600_000 })
  if (!q.data) return q.isLoading ? <LoadingDots label="예시 문서 불러오는 중" /> : null
  const seg = segment === 'B' ? 'B' : 'A'
  const own = q.data.filter((x) => x.segment === seg)
  const other = q.data.filter((x) => x.segment !== seg)
  const chip = (smp: DocSample) => (
    <button key={smp.code} type="button" className="chip" data-sample={smp.code} disabled={busy} title={smp.hint} onClick={() => onPick(smp)}>
      {smp.title}
    </button>
  )
  return (
    <div className="chips samples" aria-label="가상 예시 문서">
      {own.map(chip)}
      {more && other.map(chip)}
      {other.length > 0 && (
        <button type="button" className="chip more" id="btnMoreSamples" aria-expanded={more} onClick={() => setMore(!more)}>
          {more ? '접기' : `다른 예시 ${other.length}개`}
        </button>
      )}
    </div>
  )
}

/**
 * 문서 탭 (첫 화면): 이 화면에서 할 일은 하나 — 서류 넣기. 넣는 방법(촬영·사진 / PDF·파일 / 붙여넣기 / 말로 입력)은
 * 설명글이 아니라 바로 누르는 버튼이다 (ADR-017). 그 바로 아래에 내 서류가 어떻게 되는지 한 줄 (유저테스트 2026-11-28, R7·R8).
 * 서류가 없으면 이용 순서 세 걸음을 보여 준다(R2·R6). 가상 예시 문서로 해 볼 수 있고, 회원은 점검한 서류 목록이 남는다.
 * '서명 전에 볼 것'은 서류가 없어도 종류별로 본다(R12). 파일을 이 화면에 끌어다 놓아도 된다.
 * 원문은 저장하지 않는다 — 목록에 남는 것은 결과(유형·확인할 곳 수·기한)뿐이다.
 */
export function Docs() {
  const s = useStore()
  const qc = useQueryClient()
  const authed = !!s.tokens
  const docs = useQuery({ queryKey: qk.docs, queryFn: api.docs, enabled: authed })
  const home = useQuery({ queryKey: qk.deadlines, queryFn: api.deadlines, enabled: authed }).data
  const [guide, setGuide] = useState(false)
  const drop = useDropFile((file) => s.openDocNew('drop', undefined, { kind: 'file', file, source: 'pdf' }), !s.docBusy)
  const pick = (smp: DocSample) => {
    track('sample_open', { code: smp.code })
    void s.runAnalyze({ text: smp.text, source: 'sample', sample: smp.code })
  }
  const remove = async (id: number, title: string) => {
    if (!window.confirm(tx(`“${title}”을(를) 지울까요? 확인할 곳과 기한 카드도 함께 지워져요.`))) return
    try {
      await api.deleteDoc(id)
      forgetQuotes(id) // 발췌와 그 번역
      resetTr() // 화면에 들고 있던 번역도 버린다 (남은 서류의 번역은 기기에서 다시 읽는다)
      forgetChecks(id)
      await Promise.all([qc.invalidateQueries({ queryKey: qk.docs }), qc.invalidateQueries({ queryKey: qk.deadlines }), qc.invalidateQueries({ queryKey: qk.docTerms })])
      s.showToast('지웠어요')
    } catch (e) {
      s.showToast(errMessage(e))
    }
  }
  const list = docs.data ?? []
  const noDocs = !authed || (docs.isSuccess && list.length === 0)
  return (
    <section className={'screen active' + (drop.over ? ' dropping' : '')} id="docs" {...drop.props}>
      <div className="appbar">
        <h2>문서</h2>
        <AppbarActions add={false} />
      </div>
      {home && home.count > 0 && (
        <button className="yellowrow" type="button" id="docsBand" onClick={() => s.openDeadline(null)}>
          <span>{home.band.title}</span>
          <span aria-hidden="true">›</span>
        </button>
      )}
      <div className="card hero" id="addCard" style={{ marginTop: 12 }}>
        <h3>서류 넣기</h3>
        <AddWays
          busy={s.docBusy}
          onFile={(file, source) => s.openDocNew('way', undefined, { kind: 'file', file, source })}
          onPaste={() => s.openDocNew('way', undefined, { kind: 'paste', text: readClipboard() })}
          onVoice={() => s.openDocNew('way', undefined, { kind: 'voice' })}
        />
        <PrivacyLine />
      </div>
      {noDocs && <Steps />}
      <div className="stack" style={{ marginTop: 16 }}>
        <span className="label ko">예시로 해 보기</span>
        <SampleChips onPick={pick} busy={s.docBusy} />
        {s.docBusy && <MascotStatus label="서류를 점검하는 중" />}
      </div>
      {authed && !noDocs && (
        <div className="stack" id="docList" style={{ marginTop: 20 }}>
          <span className="label ko">점검한 서류</span>
          {docs.isLoading && <LoadingDots label="서류 목록 불러오는 중" />}
          {list.map((d) => (
            <div key={d.id} className="term doc-item" data-doc={d.id}>
              <button className="body" type="button" onClick={() => void s.openDoc(d.id)}>
                <div className="t">{d.title}</div>
                <div className="m">{[d.doc_type_label, d.high > 0 ? `위험 높음 ${d.high}곳` : '', `확인할 곳 ${d.findings}곳`, `남은 기한 ${d.deadlines}건`, d.terms ? `용어 ${d.terms}개` : ''].filter(Boolean).join(' · ')}</div>
              </button>
              <button className="iconbtn" type="button" aria-label={`${d.title} 지우기`} onClick={() => void remove(d.id, d.title)}>
                ×
              </button>
            </div>
          ))}
        </div>
      )}
      <button
        className="rowlink"
        type="button"
        id="btnGuide"
        style={{ marginTop: 16 }}
        onClick={() => {
          track('guide_open', { doc_type: s.segment === 'B' ? 'labor_contract' : 'lease' })
          setGuide(true)
        }}
      >
        <span>서명 전에 볼 것</span>
        <span className="v">종류별 체크 ›</span>
      </button>
      {!authed && (
        <p className="small muted" style={{ marginTop: 16 }}>
          로그인하면 점검한 서류와 기한 카드가 저장되고 알림을 받아요.
        </p>
      )}
      <p className="small muted" style={{ marginTop: 8 }}>
        알쓸말은 정보를 쉽게 풀어 주는 서비스이며 전문 자문·대행이 아니에요.
      </p>
      {guide && <GuideSheet onClose={() => setGuide(false)} />}
      <LoginSheet />
    </section>
  )
}
