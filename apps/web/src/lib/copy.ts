// 클립보드 복사 (비보안 주소에선 clipboard API가 없어 선택 영역으로 대신)
export function copyText(text: string, el: HTMLElement | null, toast: (m: string) => void) {
  const fallback = () => {
    try {
      const sel = window.getSelection()
      if (el && sel) {
        const r = document.createRange()
        r.selectNodeContents(el)
        sel.removeAllRanges()
        sel.addRange(r)
      }
    } catch {
      /* 선택 실패해도 안내만 */
    }
    toast('길게 눌러 복사하세요')
  }
  if (navigator.clipboard?.writeText) navigator.clipboard.writeText(text).then(() => toast('복사했어요'), fallback)
  else fallback()
}
