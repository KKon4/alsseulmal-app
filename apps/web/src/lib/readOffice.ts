// 워드(.docx) · 한글(.hwpx) 파일을 이 기기에서 읽는다 — 서버로 올리지 않는다 (유저테스트 2026-11-28, R1·R6·R10: 계약서는 워드·한글 파일로 오간다).
// 두 형식 모두 ZIP 꾸러미 안의 XML 이다. 꾸러미를 풀어(브라우저의 DecompressionStream) 글자 조각(<w:t> · <hp:t>)만 모은다.
// 프로토타입(prototype/v3/reader.js)의 readOffice 와 같은 방식이다 — 한쪽을 고치면 다른 쪽도 고친다.
// 옛 한글(.hwp) · 옛 워드(.doc)는 형식이 달라 읽지 못한다 → HWPX·DOCX·PDF 로 저장해 넣으라고 안내한다.

/** 이 기기에서 풀어 읽는 문서 파일 */
export const isOfficeXml = (f: File) => /\.(docx|hwpx)$/i.test(f.name)
/** 여기서 읽지 못하는 문서 파일 (옛 한글·옛 워드·표 계산·발표 자료·그 밖의 압축 파일) */
export const isOldOffice = (f: File) => /\.(hwp|doc|xls|xlsx|ppt|pptx|zip)$/i.test(f.name)

export const OLD_OFFICE_MSG = '옛 한글(HWP)·옛 워드(.doc) 파일은 여기서 바로 읽지 못해요. 한글·워드에서 HWPX·DOCX 또는 PDF로 저장해서 넣거나, 글을 복사해 붙여넣어 주세요'
const OTHER_ZIP_MSG = '워드(.docx)·한글(.hwpx)이 아닌 압축 파일은 읽지 못해요. PDF로 저장(인쇄 → PDF)해서 넣거나, 글을 복사해 붙여넣어 주세요'
const MAX_XML_BYTES = 40 * 1024 * 1024

type Entry = { method: number; csize: number; usize: number; offset: number }
const u16 = (b: Uint8Array, o: number) => b[o] | (b[o + 1] << 8)
const u32 = (b: Uint8Array, o: number) => (b[o] | (b[o + 1] << 8) | (b[o + 2] << 16) | (b[o + 3] << 24)) >>> 0
const utf8 = (b: Uint8Array) => new TextDecoder('utf-8').decode(b)

/** ZIP 의 가운데 목록 → {이름: 자리}. ZIP 이 아니면 null */
export function zipEntries(b: Uint8Array): Record<string, Entry> | null {
  let end = -1
  for (let i = b.length - 22; i >= Math.max(0, b.length - 65557); i--) {
    if (u32(b, i) === 0x06054b50) {
      end = i
      break
    }
  }
  if (end < 0) return null
  const out: Record<string, Entry> = {}
  let off = u32(b, end + 16)
  for (let i = 0, n = u16(b, end + 10); i < n && off + 46 <= b.length && u32(b, off) === 0x02014b50; i++) {
    const nameLen = u16(b, off + 28)
    out[utf8(b.subarray(off + 46, off + 46 + nameLen))] = { method: u16(b, off + 10), csize: u32(b, off + 20), usize: u32(b, off + 24), offset: u32(b, off + 42) }
    off += 46 + nameLen + u16(b, off + 30) + u16(b, off + 32)
  }
  return out
}

/** 꾸러미 안의 파일 하나를 푼다 (저장 0 · deflate 8) */
async function unzip(b: Uint8Array, e: Entry): Promise<Uint8Array> {
  if (e.usize > MAX_XML_BYTES || e.offset + 30 > b.length || u32(b, e.offset) !== 0x04034b50) throw new Error('zip')
  const start = e.offset + 30 + u16(b, e.offset + 26) + u16(b, e.offset + 28)
  const data = b.subarray(start, start + e.csize)
  if (e.method === 0) return data
  if (e.method !== 8) throw new Error('zip')
  if (typeof DecompressionStream === 'undefined') throw new Error('nostream')
  const ds = new DecompressionStream('deflate-raw')
  const writer = ds.writable.getWriter()
  const sent = writer
    .write(data as unknown as BufferSource)
    .then(() => writer.close())
    .catch(() => undefined) // 깨진 꾸러미면 읽는 쪽이 알린다
  const reader = ds.readable.getReader()
  const chunks: Uint8Array[] = []
  let total = 0
  for (;;) {
    const { done, value } = await reader.read()
    if (done) break
    chunks.push(value as Uint8Array)
    total += (value as Uint8Array).length
    if (total > MAX_XML_BYTES) throw new Error('zip')
  }
  await sent
  const out = new Uint8Array(total)
  let at = 0
  for (const c of chunks) {
    out.set(c, at)
    at += c.length
  }
  return out
}

const xmlText = (t: string) =>
  t
    .replace(/&lt;/g, '<')
    .replace(/&gt;/g, '>')
    .replace(/&quot;/g, '"')
    .replace(/&apos;/g, "'")
    .replace(/&#x([0-9a-f]+);/gi, (_m, n: string) => String.fromCharCode(parseInt(n, 16)))
    .replace(/&#(\d+);/g, (_m, n: string) => String.fromCharCode(Number(n)))
    .replace(/&amp;/g, '&')

/**
 * 문서 XML → 글. 글자 조각(<w:t> · <hp:t>) 안의 글자만 모으고, 문단마다 줄을 바꾼다.
 * 표는 한 줄에 한 행(칸은 한 칸 띄움). 지운 글자(<w:delText>)·줄 배치 정보는 글이 아니다. ns = 'w'(워드) | 'hp'(한글)
 */
export function officeXmlToText(xml: string, ns: 'w' | 'hp'): string {
  const re = /<([^>]+)>|([^<]+)/g
  let out = ''
  let inT = false
  let cell = 0
  for (let m = re.exec(xml); m; m = re.exec(xml)) {
    if (m[2] != null) {
      if (inT) out += xmlText(m[2])
      continue
    }
    const tag = m[1]
    const name = tag.replace(/^\//, '').split(/[\s/]/)[0]
    if (name === ns + ':t') inT = tag[0] !== '/' && tag[tag.length - 1] !== '/'
    else if (name === ns + ':tc') {
      if (tag[0] === '/') {
        cell = Math.max(0, cell - 1)
        out += ' '
      } else if (tag[tag.length - 1] !== '/') cell++
    } else if (tag === '/' + ns + ':tr') out += '\n'
    else if (tag === '/' + ns + ':p') out += cell ? ' ' : '\n'
    else if (name === ns + ':br' || name === ns + ':lineBreak') out += cell ? ' ' : '\n'
    else if (name === ns + ':tab') out += '\t'
    else if (name === ns + ':fwSpace' || name === ns + ':nbSpace') out += ' ' // 한글의 고정폭 빈칸 · 묶음 빈칸
  }
  return out
}

const tidy = (s: string) =>
  s
    .replace(/\r\n?/g, '\n')
    .replace(/[ \t]+\n/g, '\n')
    .replace(/\n{3,}/g, '\n\n')
    .trim()

/** 워드·한글 꾸러미의 바이트 → 글. 읽지 못하면 사용자에게 보여 줄 말로 던진다 */
export async function readOfficeBytes(bytes: Uint8Array): Promise<{ text: string; kind: 'docx' | 'hwpx' }> {
  const entries = zipEntries(bytes)
  if (!entries) throw new Error(OTHER_ZIP_MSG)
  let kind: 'docx' | 'hwpx' | '' = ''
  let names: string[] = []
  if (entries['word/document.xml']) {
    kind = 'docx'
    names = ['word/document.xml']
  } else {
    names = Object.keys(entries)
      .filter((n) => /^Contents\/section\d+\.xml$/.test(n))
      .sort((a, b) => Number(a.replace(/\D/g, '')) - Number(b.replace(/\D/g, '')))
    if (names.length) kind = 'hwpx'
  }
  if (!kind) throw new Error(OTHER_ZIP_MSG)
  let xmls: string[]
  try {
    xmls = await Promise.all(names.map(async (n) => utf8(await unzip(bytes, entries[n]))))
  } catch (e) {
    throw new Error(
      e instanceof Error && e.message === 'nostream'
        ? '이 브라우저에서는 워드·한글 파일을 풀 수 없어요. PDF로 저장(인쇄 → PDF)해서 넣어 주세요'
        : '파일을 풀지 못했어요. PDF로 저장(인쇄 → PDF)해서 넣거나, 글을 복사해 붙여넣어 주세요',
    )
  }
  const text = tidy(xmls.map((x) => officeXmlToText(x, kind === 'docx' ? 'w' : 'hp')).join('\n'))
  if (!text) throw new Error('글이 들어 있지 않은 파일이에요')
  return { text, kind }
}

function bytesOf(file: File): Promise<Uint8Array> {
  if (typeof file.arrayBuffer === 'function') return file.arrayBuffer().then((b) => new Uint8Array(b))
  return new Promise((resolve, reject) => {
    const r = new FileReader()
    r.onload = () => resolve(new Uint8Array(r.result as ArrayBuffer))
    r.onerror = () => reject(new Error('파일을 읽지 못했어요'))
    r.readAsArrayBuffer(file)
  })
}

export async function readOfficeFile(file: File, maxChars = 60_000): Promise<{ text: string; kind: 'docx' | 'hwpx'; cut: boolean }> {
  const r = await readOfficeBytes(await bytesOf(file))
  return { text: r.text.slice(0, maxChars), kind: r.kind, cut: r.text.length > maxChars }
}
