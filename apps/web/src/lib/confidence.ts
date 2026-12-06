export const LOW = 0.6

export function confidenceText(c: number): string {
  // 색만으로 상태를 전하지 않는다 (IR-1): 확신도는 글자로
  return c >= LOW ? `확신도 높음 (${c.toFixed(2)})` : `확신도 낮음 (${c.toFixed(2)})`
}
