/** 클립보드의 글 — 못 읽으면 ''. 사용자의 클릭 안에서 불러야 한다 (브라우저가 그때만 허락한다) */
export function readClipboard(): Promise<string> {
  try {
    return navigator.clipboard.readText().then(
      (t) => t ?? '',
      () => '',
    )
  } catch {
    return Promise.resolve('')
  }
}
