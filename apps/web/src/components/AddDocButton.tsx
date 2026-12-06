import { useStore } from '../store'
import { CameraIcon } from './Icons'

/**
 * "서류 넣기" 전역 버튼 — 어느 화면에서든 R1(촬영·붙여넣기·음성 입력)으로 한 번에 간다.
 * (보고서 표 3·표 6: Todoist Quick Add → 퀵 룩업의 진입 원리를 핵심 제품의 입력 진입점으로)
 */
export function AddDocButton({ from, full }: { from: string; full?: boolean }) {
  const openDocNew = useStore((s) => s.openDocNew)
  return (
    <button className={'btn primary adddoc' + (full ? ' full' : '')} type="button" data-go="doc-new" onClick={() => openDocNew(from)}>
      <CameraIcon />
      <span>서류 넣기</span>
    </button>
  )
}
