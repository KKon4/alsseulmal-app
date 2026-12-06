import { useRef, useState, type DragEvent } from 'react'

/**
 * 파일을 화면에 끌어다 놓기 (문서 · 서류 넣기 화면). 끌어오는 동안 over=true — 놓을 자리를 표시한다.
 * 놓은 첫 파일을 onFile 로 넘긴다. 파일이 아닌 것(글·링크)을 끌어오면 아무것도 하지 않는다.
 */
export function useDropFile(onFile: (file: File) => void, enabled = true) {
  const [over, setOver] = useState(false)
  const depth = useRef(0)
  const hasFiles = (e: DragEvent) => Array.from(e.dataTransfer?.types ?? []).includes('Files')
  return {
    over: over && enabled,
    props: {
      onDragEnter: (e: DragEvent) => {
        if (!enabled || !hasFiles(e)) return
        depth.current += 1
        setOver(true)
      },
      onDragOver: (e: DragEvent) => {
        if (enabled && hasFiles(e)) e.preventDefault()
      },
      onDragLeave: (e: DragEvent) => {
        if (!hasFiles(e)) return
        depth.current = Math.max(0, depth.current - 1)
        if (!depth.current) setOver(false)
      },
      onDrop: (e: DragEvent) => {
        depth.current = 0
        setOver(false)
        const f = e.dataTransfer?.files?.[0]
        if (!f || !enabled) return
        e.preventDefault()
        onFile(f)
      },
    },
  }
}
