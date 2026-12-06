// localStorage는 비공개 창·차단 설정에서 없거나 예외를 던진다 → 항상 try/catch, 없으면 메모리로
const mem = new Map<string, string>()
export function load<T>(key: string, fallback: T): T {
  try {
    const v = localStorage.getItem(key)
    return v ? (JSON.parse(v) as T) : fallback
  } catch {
    const v = mem.get(key)
    return v ? (JSON.parse(v) as T) : fallback
  }
}
export function save(key: string, value: unknown) {
  const s = JSON.stringify(value)
  try {
    localStorage.setItem(key, s)
  } catch {
    mem.set(key, s)
  }
}
export function remove(key: string) {
  mem.delete(key)
  try {
    localStorage.removeItem(key)
  } catch {
    /* 무시 */
  }
}
// 자동 로그인을 끄면 토큰은 탭을 닫을 때까지만 (sessionStorage)
const smem = new Map<string, string>()
export function sload<T>(key: string, fallback: T): T {
  try {
    const v = sessionStorage.getItem(key)
    return v ? (JSON.parse(v) as T) : fallback
  } catch {
    const v = smem.get(key)
    return v ? (JSON.parse(v) as T) : fallback
  }
}
export function ssave(key: string, value: unknown) {
  const s = JSON.stringify(value)
  try {
    sessionStorage.setItem(key, s)
  } catch {
    smem.set(key, s)
  }
}
export function sremove(key: string) {
  smem.delete(key)
  try {
    sessionStorage.removeItem(key)
  } catch {
    /* 무시 */
  }
}
export function today(): string {
  const d = new Date()
  return `${d.getFullYear()}-${d.getMonth() + 1}-${d.getDate()}`
}
