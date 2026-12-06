// GET /api/jobs/{id} 폴링 — 저장(카드 생성)·녹음 전사 공용
import { api, ApiFail, type JobOut } from './client'

export async function pollJob(
  jobId: number,
  { intervalMs, timeoutMs, signal, onTick }: { intervalMs: number; timeoutMs: number; signal?: AbortSignal; onTick?: (j: JobOut) => void },
): Promise<JobOut> {
  const t0 = Date.now()
  for (;;) {
    if (signal?.aborted) throw new ApiFail(0, { code: 'ABORTED', message: '취소했어요' })
    const j = await api.job(jobId)
    onTick?.(j)
    if (j.status === 'done') return j
    if (j.status === 'failed') throw new ApiFail(200, { code: 'JOB_FAILED', message: j.error || '작업이 실패했어요' })
    if (Date.now() - t0 > timeoutMs) throw new ApiFail(0, { code: 'CLIENT_TIMEOUT', message: '작업이 너무 오래 걸려요. 잠시 후 다시 확인해 주세요' })
    await new Promise((r) => setTimeout(r, intervalMs))
  }
}
