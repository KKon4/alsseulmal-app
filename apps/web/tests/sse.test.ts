import { describe, expect, it } from 'vitest'
import { createSseParser, readSse } from '../src/api/sse'

describe('SSE 파서', () => {
  it('\\r\\n 줄 끝, ping 주석, 조각 경계, 여러 줄 data', () => {
    const p = createSseParser()
    const out = [
      ...p.feed(': ping\r\n\r\nevent: meta\r'),
      ...p.feed('\ndata: {"id":"tr_1",'),
      ...p.feed('"sources":[]}\r\n\r\nevent: token\ndata: 오늘\n\n'),
      ...p.feed('event: fields\rdata: 줄1\rdata: 줄2\r\r'), // 끝의 \r은 다음 \n을 기다린다
      ...p.end(),
    ]
    expect(out).toEqual([
      { event: 'meta', data: '{"id":"tr_1","sources":[]}' },
      { event: 'token', data: '오늘' },
      { event: 'fields', data: '줄1\n줄2' },
    ])
  })

  it('마지막 빈 줄 없이 끝나도 end()가 내보낸다', () => {
    const p = createSseParser()
    expect(p.feed('event: done\ndata: {"a":1}')).toEqual([])
    expect(p.end()).toEqual([{ event: 'done', data: '{"a":1}' }])
  })

  it('ReadableStream을 읽어 이벤트 순서대로 핸들러 호출 (한글이 바이트 경계에서 잘려도)', async () => {
    const text = 'event: meta\r\ndata: {"id":"tr_9","sources":[]}\r\n\r\nevent: token\r\ndata: {"text":"물이 올랐네"}\r\n\r\nevent: done\r\ndata: {"confidence":0.9,"gloss_regenerated":false,"answered_by":"dict","phrase":"물이 올랐네"}\r\n\r\n'
    const bytes = new TextEncoder().encode(text)
    const stream = new ReadableStream<Uint8Array>({
      start(c) {
        for (let i = 0; i < bytes.length; i += 5) c.enqueue(bytes.slice(i, i + 5))
        c.close()
      },
    })
    const seen: string[] = []
    await readSse(new Response(stream), {
      meta: (d) => seen.push('meta:' + d.id),
      token: (d) => seen.push('token:' + d.text),
      done: (d) => seen.push('done:' + d.answered_by),
    })
    expect(seen).toEqual(['meta:tr_9', 'token:물이 올랐네', 'done:dict'])
  })
})
