import { useEffect, useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'

/** 后端 quick_task_progress 事件携带的真实执行进度（SSR 工具循环每轮上报）。 */
export interface StreamProgress {
  round: number
  maxRounds: number
  action?: string
}

/**
 * Subscribe to the project's SSE execution-event stream and invalidate the
 * project query whenever new workflow events arrive, so plan/result views
 * refresh in near real time while agents run.
 */
// 后端 SSE 全部以 `event: <type>` 命名事件发送（onmessage 只收匿名消息，
// 收不到任何一条），必须按类型 addEventListener
const STREAM_EVENT_TYPES = [
  'quick_task_progress',
  'quick_task_message',
  'workplan_registered',
  'item_claimed',
  'item_completed',
  'item_failed',
  'item_reviewed',
] as const

export function useEventStream(projectId: string, enabled: boolean) {
  const queryClient = useQueryClient()
  const [connected, setConnected] = useState(false)
  const [progress, setProgress] = useState<StreamProgress | null>(null)

  // 切换项目时清掉上一个项目的进度残留
  useEffect(() => {
    setProgress(null)
  }, [projectId])

  useEffect(() => {
    if (!enabled || !projectId) {
      setConnected(false)
      return
    }
    const source = new EventSource(
      `/api/projects/${encodeURIComponent(projectId)}/events/stream`,
    )
    let timer: ReturnType<typeof setTimeout> | null = null
    const scheduleInvalidate = () => {
      if (timer) return
      timer = setTimeout(() => {
        timer = null
        void queryClient.invalidateQueries({ queryKey: ['project', projectId] })
      }, 200)
    }
    source.onopen = () => {
      setConnected(true)
      // 连接（含断线重连，服务端按 Last-Event-ID 补发）建立后立即刷新一次
      scheduleInvalidate()
    }
    source.onerror = () => setConnected(false)
    for (const type of STREAM_EVENT_TYPES) {
      source.addEventListener(type, scheduleInvalidate)
    }
    // 真实进度：解析 quick_task_progress 里的轮次信息，供进度条显示
    const progressHandler = (event: MessageEvent) => {
      try {
        const row = JSON.parse(event.data) as { payload?: Record<string, unknown> }
        const payload = row?.payload ?? {}
        if (typeof payload.round === 'number') {
          setProgress({
            round: payload.round,
            maxRounds: typeof payload.max_rounds === 'number' ? payload.max_rounds : 0,
            action: typeof payload.action === 'string' ? payload.action : undefined,
          })
        }
      } catch {
        // 进度事件解析失败不影响主流程
      }
    }
    source.addEventListener('quick_task_progress', progressHandler)
    return () => {
      source.close()
      if (timer) {
        clearTimeout(timer)
        timer = null
      }
      setConnected(false)
    }
  }, [projectId, enabled, queryClient])

  return { connected, progress }
}
