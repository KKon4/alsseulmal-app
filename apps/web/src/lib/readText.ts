// 글 파일(.txt 등)을 이 기기에서 읽는다 — 서버로 올리지 않는다 (R1 서류 넣기, ADR-016).
// 글자 부호는 알아서 판별한다: UTF-8 · UTF-16(BOM) · 한글 윈도우의 CP949(EUC-KR).

/** 글 파일로 볼 수 있는가 (이름·종류 표시 기준 — 내용은 decodeBytes 가 다시 본다) */
export const isTextFile = (f: File) => /^text\//.test(f.type) || /\.(txt|md|csv|log|html?)$/i.test(f.name)

/** PDF로 저장해서 넣어야 하는 문서 파일 (한글·워드 등) */
export const isOfficeFile = (f: File) => /\.(hwp|hwpx|doc|docx|xls|xlsx|ppt|pptx|zip)$/i.test(f.name)

export function decodeBytes(b: Uint8Array): string {
  if (b.length >= 3 && b[0] === 0xef && b[1] === 0xbb && b[2] === 0xbf) return new TextDecoder('utf-8').decode(b.subarray(3))
  if (b.length >= 2 && b[0] === 0xff && b[1] === 0xfe) return new TextDecoder('utf-16le').decode(b.subarray(2))
  if (b.length >= 2 && b[0] === 0xfe && b[1] === 0xff) return new TextDecoder('utf-16be').decode(b.subarray(2))
  try {
    return new TextDecoder('utf-8', { fatal: true }).decode(b)
  } catch {
    /* UTF-8 이 아니다 */
  }
  try {
    return new TextDecoder('euc-kr', { fatal: true }).decode(b)
  } catch {
    /* CP949 도 아니다 */
  }
  const s = new TextDecoder('utf-8').decode(b)
  const bad = [...s].filter((ch) => ch === '�').length
  if (bad > s.length / 20) throw new Error('이 파일의 글자를 읽지 못했어요. 글을 복사해 붙여넣어 주세요')
  return s
}

/** 웹 문서(.html)는 꼬리표를 걷어 글만 남긴다 */
function htmlToText(html: string): string {
  const doc = new DOMParser().parseFromString(html, 'text/html')
  doc.querySelectorAll('script,style,noscript,template').forEach((el) => el.remove())
  doc.querySelectorAll('br').forEach((el) => el.replaceWith('\n'))
  doc.querySelectorAll('p,div,li,tr,h1,h2,h3,h4,h5,h6,table,section,article,dt,dd').forEach((el) => el.append('\n'))
  doc.querySelectorAll('td,th').forEach((el) => el.append(' '))
  return doc.body?.textContent ?? ''
}

const NUL = String.fromCharCode(0)
const NBSP = String.fromCharCode(0xa0)
const tidy = (s: string) =>
  s
    .replace(/\r\n?/g, '\n')
    .split(NUL)
    .join(' ')
    .split(NBSP)
    .join(' ')
    .replace(/[ \t]+\n/g, '\n')
    .replace(/\n{3,}/g, '\n\n')
    .trim()

/** 파일의 바이트 — 옛 브라우저에는 Blob.arrayBuffer 가 없어 FileReader 로 읽는다 */
function bytesOf(file: File): Promise<Uint8Array> {
  if (typeof file.arrayBuffer === 'function') return file.arrayBuffer().then((b) => new Uint8Array(b))
  return new Promise((resolve, reject) => {
    const r = new FileReader()
    r.onload = () => resolve(new Uint8Array(r.result as ArrayBuffer))
    r.onerror = () => reject(new Error('파일을 읽지 못했어요'))
    r.readAsArrayBuffer(file)
  })
}

export async function readTextFile(file: File, maxChars = 60_000): Promise<{ text: string; cut: boolean }> {
  const buf = await bytesOf(file)
  let text = decodeBytes(buf)
  if (/\.html?$/i.test(file.name) || /^\s*<(!doctype html|html[\s>])/i.test(text)) text = htmlToText(text)
  text = tidy(text)
  if (!text) throw new Error('글이 들어 있지 않은 파일이에요')
  return { text: text.slice(0, maxChars), cut: text.length > maxChars }
}
