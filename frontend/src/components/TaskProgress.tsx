import { useEffect, useState } from 'react'
import type { StreamProgress } from '@/hooks/use-event-stream'

// 没有真实进度信号的任务（如接口快任务）按预估时长做平滑动画：
// 前快后慢（ease-out），最多走到 99%，等真实结果到达后由父级卸载
const ESTIMATED_DURATION_MS = 90000

export function TaskProgress({
  active,
  progress,
}: {
  active: boolean
  progress?: StreamProgress | null
}) {
  const [elapsedPct, setElapsedPct] = useState(0)

  useEffect(() => {
    if (!active) {
      setElapsedPct(0)
      return
    }
    const start = Date.now()
    const timer = setInterval(() => {
      const t = Math.min((Date.now() - start) / ESTIMATED_DURATION_MS, 1)
      const eased = 1 - Math.pow(1 - t, 2)
      setElapsedPct(Math.min(eased * 100, 99))
    }, 120)
    return () => clearInterval(timer)
  }, [active])

  if (!active) return null

  // 有真实轮次就按轮次走，没有再退回时间动画（不再假装精确）
  const realPct =
    progress && progress.maxRounds > 0
      ? Math.min(99, Math.max(3, Math.round((progress.round / progress.maxRounds) * 100)))
      : null
  const pct = realPct ?? elapsedPct
  const label =
    progress && realPct != null
      ? `任务执行进度 · 第 ${progress.round}/${progress.maxRounds} 轮`
      : '任务执行进度'

  return (
    <div className="rounded-xl border bg-card px-4 py-3 animate-fade-up">
      <div className="flex items-center justify-between text-[11px] text-muted-foreground">
        <span>{label}</span>
        <span className="font-medium tabular-nums text-foreground/70">
          {Math.round(pct)}%
        </span>
      </div>
      <div className="relative mt-2 h-2 rounded-full bg-muted">
        <div
          className="h-full rounded-full bg-gradient-to-r from-primary/70 to-primary transition-[width] duration-200 ease-linear"
          style={{ width: `${pct}%` }}
        />
        <div
          className="absolute -top-[13px] transition-[left] duration-200 ease-linear"
          style={{ left: `${pct}%`, transform: 'translateX(-50%)' }}
        >
          <span className="block origin-bottom animate-character-bob text-xl leading-none select-none">
            🏃
          </span>
        </div>
      </div>
      {progress?.action ? (
        <div className="mt-1.5 truncate text-[11px] text-muted-foreground/80" title={progress.action}>
          {progress.action}
        </div>
      ) : null}
    </div>
  )
}
