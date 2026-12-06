// 시험용 워드(.docx) · 한글(.hwpx) 꾸러미 — prototype/v3/make_office_fixtures.mjs 와 같은 뼈대.
// 실제 파일에서 읽기를 어렵게 하는 것들을 일부러 넣는다: 한 줄이 낱말 한가운데서 여러 조각으로 쪼개짐 ·
// 글이 아닌 것(맞춤법 표시 · 책갈피 · 줄 배치 정보 · 지운 글자 <w:delText>) · XML 문자 참조

const CRC = (() => {
  const t = new Uint32Array(256)
  for (let n = 0; n < 256; n++) {
    let c = n
    for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1
    t[n] = c >>> 0
  }
  return t
})()
const crc32 = (buf: Uint8Array) => {
  let c = 0xffffffff
  for (const b of buf) c = CRC[(c ^ b) & 0xff] ^ (c >>> 8)
  return (c ^ 0xffffffff) >>> 0
}
const enc = new TextEncoder()

/** 웹 표준 압축(deflate-raw) — 브라우저와 Node 20 이 같이 쓴다 */
async function deflateRaw(data: Uint8Array): Promise<Uint8Array> {
  const cs = new CompressionStream('deflate-raw')
  const writer = cs.writable.getWriter()
  void writer.write(data as unknown as BufferSource).then(() => writer.close())
  return new Uint8Array(await new Response(cs.readable).arrayBuffer())
}

/** files = [[이름, 내용, 압축 안 함?]] → ZIP 바이트 */
export async function zip(files: [string, string, boolean?][], opts: { store?: boolean } = {}): Promise<Uint8Array> {
  const parts: Uint8Array[] = []
  const central: Uint8Array[] = []
  let offset = 0
  for (const [name, content, keep] of files) {
    const data = enc.encode(content)
    const stored = keep || opts.store
    const body = stored ? data : await deflateRaw(data)
    const nameBuf = enc.encode(name)
    const crc = crc32(data)
    const local = new DataView(new ArrayBuffer(30))
    local.setUint32(0, 0x04034b50, true)
    local.setUint16(4, 20, true)
    local.setUint16(6, 0x0800, true)
    local.setUint16(8, stored ? 0 : 8, true)
    local.setUint32(14, crc, true)
    local.setUint32(18, body.length, true)
    local.setUint32(22, data.length, true)
    local.setUint16(26, nameBuf.length, true)
    const cen = new DataView(new ArrayBuffer(46))
    cen.setUint32(0, 0x02014b50, true)
    cen.setUint16(4, 20, true)
    cen.setUint16(6, 20, true)
    cen.setUint16(8, 0x0800, true)
    cen.setUint16(10, stored ? 0 : 8, true)
    cen.setUint32(16, crc, true)
    cen.setUint32(20, body.length, true)
    cen.setUint32(24, data.length, true)
    cen.setUint16(28, nameBuf.length, true)
    cen.setUint32(42, offset, true)
    parts.push(new Uint8Array(local.buffer), nameBuf, body)
    central.push(new Uint8Array(cen.buffer), nameBuf)
    offset += 30 + nameBuf.length + body.length
  }
  const cdSize = central.reduce((n, x) => n + x.length, 0)
  const end = new DataView(new ArrayBuffer(22))
  end.setUint32(0, 0x06054b50, true)
  end.setUint16(8, files.length, true)
  end.setUint16(10, files.length, true)
  end.setUint32(12, cdSize, true)
  end.setUint32(16, offset, true)
  const all = [...parts, ...central, new Uint8Array(end.buffer)]
  const out = new Uint8Array(all.reduce((n, x) => n + x.length, 0))
  let at = 0
  for (const x of all) {
    out.set(x, at)
    at += x.length
  }
  return out
}

const xml = (s: string) => s.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
/** 한 줄을 두세 조각으로 (낱말 한가운데가 걸리게) */
function pieces(line: string, i: number): string[] {
  if (line.length < 8) return [line]
  const a = 2 + ((i * 7) % Math.max(1, line.length - 5))
  const b = Math.min(line.length - 1, a + 3 + ((i * 5) % 9))
  return [line.slice(0, a), line.slice(a, b), line.slice(b)].filter((x) => x.length)
}

export async function docx(text: string, opts: { store?: boolean } = {}): Promise<Uint8Array> {
  const paras = text
    .split('\n')
    .map((line, i) => {
      if (!line.trim()) return '<w:p/>'
      const runs = pieces(line, i)
        .map((p, j) => (j === 1 ? '<w:proofErr w:type="spellStart"/>' : '') + `<w:r><w:t xml:space="preserve">${xml(p)}</w:t></w:r>` + (j === 1 ? '<w:proofErr w:type="spellEnd"/>' : ''))
        .join('')
      const del = i === 1 ? '<w:del w:id="9"><w:r><w:delText>지운 글자는 읽지 않는다</w:delText></w:r></w:del>' : ''
      return `<w:p><w:bookmarkStart w:id="${i}" w:name="b${i}"/>${runs}${del}<w:bookmarkEnd w:id="${i}"/></w:p>`
    })
    .join('')
  return zip(
    [
      ['[Content_Types].xml', '<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"/>'],
      ['word/document.xml', `<?xml version="1.0" encoding="UTF-8"?><w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>${paras}</w:body></w:document>`],
    ],
    opts,
  )
}

export async function hwpx(text: string, opts: { store?: boolean } = {}): Promise<Uint8Array> {
  const paras = text
    .split('\n')
    .map((line, i) => {
      const runs = line.trim() ? pieces(line, i).map((p, j) => `<hp:run charPrIDRef="${j}"><hp:t>${xml(p)}</hp:t></hp:run>`).join('') : '<hp:run charPrIDRef="0"/>'
      return `<hp:p id="${i}">${runs}<hp:linesegarray><hp:lineseg textpos="0" vertpos="${i * 1600}"/></hp:linesegarray></hp:p>`
    })
    .join('')
  return zip(
    [
      ['mimetype', 'application/hwp+zip', true],
      ['Contents/section0.xml', `<?xml version="1.0" encoding="UTF-8"?><hs:sec xmlns:hp="http://www.hancom.co.kr/hwpml/2011/paragraph" xmlns:hs="http://www.hancom.co.kr/hwpml/2011/section">${paras}</hs:sec>`],
    ],
    opts,
  )
}
