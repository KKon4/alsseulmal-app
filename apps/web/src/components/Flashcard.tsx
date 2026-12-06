import { useEffect, useState } from 'react'
import type { Card } from '../api/client'

/** 빈칸 카드의 ____를 강조 */
function Cloze({ text }: { text: string }) {
  const parts = text.split('____')
  return (
    <>
      {parts.map((p, i) => (
        <span key={i}>
          {p}
          {i < parts.length - 1 && <mark aria-label="빈칸">____</mark>}
        </span>
      ))}
    </>
  )
}

/** 퀴즈 카드 (ADR-012: 뜻 고르기·상황·빈칸·눈치·같은 말 다른 뜻·말 고르기·우리 팀 말로는). 정답 뒤에 맥락(예문·어감·다른 데서는)을 보여 준다. */
export function Flashcard({
  card,
  onAnswer,
  onNext,
  scoreDelta,
  nextLabel = '다음 카드',
}: {
  card: Card
  /** 첫 선택에서만 호출 (복습 기록은 카드당 한 번) */
  onAnswer: (correct: boolean) => void
  onNext: () => void
  scoreDelta?: number | null
  nextLabel?: string
}) {
  const [picked, setPicked] = useState<number[]>([])
  const [done, setDone] = useState(false)
  const [shakeKey, setShakeKey] = useState(0)
  useEffect(() => {
    setPicked([])
    setDone(false)
  }, [card.id])

  const pick = (i: number) => {
    if (done) return
    const ok = card.options[i].correct
    if (!picked.length) onAnswer(ok)
    setPicked((p) => (p.includes(i) ? p : [...p, i]))
    if (ok) setDone(true)
    else setShakeKey((k) => k + 1)
  }
  const firstWrong = picked.length > 0 && !card.options[picked[0]].correct
  const lastWrong = picked.length > 0 && !card.options[picked[picked.length - 1]].correct
  const wrongText = card.explanation
    ? card.explanation.startsWith('이 뜻은 아니에요')
      ? card.explanation
      : `이 뜻은 아니에요 → ${card.explanation}`
    : '이 뜻은 아니에요'
  const okText = firstWrong ? '정답! 이 카드는 내일 다시 나와요' : `정답! +${scoreDelta ?? 10}점`

  const quiz = card.quiz ?? ''
  const ctx = card.context
  // 뜻 힌트: 뜻을 묻는 카드(뜻 고르기·상황·눈치)와 뜻이 곧 앞면인 카드(말 고르기)는 숨기고, 빈칸·우리 팀 말로는·같은 말 다른 뜻은 보여 준다
  const showMeaning =
    !!card.meaning &&
    (quiz ? ['cloze', 'phrase', 'contrast'].includes(quiz) : !card.question.endsWith('이 말의 뜻은?'))
  const meaningPrefix = quiz === 'contrast' ? '우리 조직에서는: ' : '뜻: '
  const longFront = card.front.length > 8

  return (
    <div className="flash pop" id="flash" key={card.id} data-quiz={quiz || undefined}>
      <span className="label ko" id="flashLabel">
        {card.label}
      </span>
      {quiz === 'scene' ? (
        <div className="scene">
          {ctx?.situation && <span className="tag yellow">{ctx.situation}</span>}
          <div className="bubble" id="flashWord">
            “{card.front}”
          </div>
        </div>
      ) : quiz === 'cloze' ? (
        <div className="word sm" id="flashWord">
          <Cloze text={card.front} />
        </div>
      ) : quiz === 'reverse' ? (
        <div className="word sm" id="flashWord">
          {card.front}
        </div>
      ) : quiz === 'phrase' ? (
        <div className={'word' + (longFront ? ' sm' : '')} id="flashWord">
          “{card.front}”
        </div>
      ) : (
        <div className="word" id="flashWord" style={longFront ? { fontSize: 28 } : undefined}>
          {card.front}
        </div>
      )}
      {showMeaning && (
        <div className="mean" id="flashMean">
          {meaningPrefix}
          {card.meaning}
        </div>
      )}
      <div className="q" id="flashQ">
        {card.question}
      </div>
      <div className="opts" id="flashOpts" data-done={done ? 'true' : undefined}>
        {card.options.map((o, i) => {
          const cls = picked.includes(i) ? (o.correct ? ' correct' : ' wrong' + (i === picked[picked.length - 1] ? ' shake' : '')) : ''
          return (
            <button
              key={i + '-' + (picked.includes(i) && !o.correct ? shakeKey : 0)}
              className={'opt' + cls}
              type="button"
              data-correct={o.correct ? 'true' : 'false'}
              onClick={() => pick(i)}
            >
              {o.text}
            </button>
          )
        })}
      </div>
      <div className={'feedback' + (lastWrong && !done ? ' bad' : '')} id="flashFeedback" role="status">
        {done ? okText : lastWrong ? wrongText : ''}
      </div>
      {done && ctx && (ctx.example || ctx.nuance || ctx.other_meaning) && (
        <div className="ctx" id="flashContext" role="note">
          {ctx.example && quiz !== 'scene' && quiz !== 'cloze' && (
            <div>
              <b>이렇게 써요</b> “{ctx.example}”{ctx.situation ? ` — ${ctx.situation}` : ''}
            </div>
          )}
          {ctx.nuance && (
            <div>
              <b>어감</b> {ctx.nuance}
            </div>
          )}
          {ctx.other_meaning && (
            <div>
              <b>다른 데서는</b> {ctx.other_label}: {ctx.other_meaning}
            </div>
          )}
        </div>
      )}
      {done && (
        <button className="btn full" type="button" id="btnNextCard" style={{ marginTop: 10 }} onClick={onNext}>
          {nextLabel}
        </button>
      )}
    </div>
  )
}
