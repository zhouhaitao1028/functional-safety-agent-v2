import { ArrowRight, FileText, Link2, PenLine, ShieldAlert, Target } from 'lucide-react'

interface WelcomeProps {
  onStarter: (task: 'general' | 'interface_generation' | 'ssr_requirement_rewrite', presetRequest?: string) => void
}

// 追溯类子任务的预置请求模板：走通用 Manager 流程，用户补路径后发送
const PRESET_CHANGE_IMPACT =
  '软件安全需求发生变更，请做变更影响分析：找出受影响的软件安全需求、架构元素与测试用例，输出带证据的追溯影响清单。'
const PRESET_FSR_MISSING =
  '请做需求覆盖检查：识别哪些技术安全需求（TSR）还缺少软件安全需求支撑，输出缺失对照表。'

export function Welcome({ onStarter }: WelcomeProps) {
  return (
    <div className="flex flex-1 items-center justify-center p-8">
      <div className="w-full max-w-5xl animate-fade-up">
        <div className="text-center">
          <div className="mx-auto mb-6 flex h-20 w-20 items-center justify-center rounded-2xl bg-gradient-to-br from-primary via-primary/80 to-accent text-3xl font-bold text-primary-foreground shadow-lg shadow-primary/25">
            FS
          </div>
          <h2 className="bg-gradient-to-r from-foreground to-foreground/60 bg-clip-text text-4xl font-bold tracking-tight text-transparent">
            今天要完成什么功能安全任务？
          </h2>
        </div>

        <div className="mt-10 grid gap-6 md:grid-cols-2">
          {/* 任务线 A：报告撰写（概率层主导，计划人工批准） */}
          <button
            className="group flex flex-col rounded-2xl border bg-card p-6 text-left shadow-sm transition-all hover:-translate-y-1 hover:border-primary/40 hover:shadow-xl hover:shadow-primary/10"
            onClick={() => onStarter('general')}
          >
            <div className="flex items-center gap-4">
              <div className="flex h-12 w-12 shrink-0 items-center justify-center rounded-xl bg-primary/10 text-primary transition-colors group-hover:bg-primary group-hover:text-primary-foreground">
                <FileText className="h-6 w-6" />
              </div>
              <div>
                <div className="text-xs font-semibold uppercase tracking-wider text-primary">
                  通用任务
                </div>
                <strong className="mt-0.5 block text-lg leading-7">按指南模板写报告</strong>
              </div>
            </div>
            <div className="flex flex-1 flex-wrap content-center gap-2 py-5">
              {[
                '项目裁剪',
                '安全计划',
                '工具鉴定',
                '软件安全需求',
                '安全分析',
                '安全架构',
                '单元设计',
                '单元验证',
                '集成测试',
                '合格测试',
                '支持过程',
              ].map((chip) => (
                <span
                  key={chip}
                  className="rounded-full border bg-background px-3 py-1 text-xs text-muted-foreground transition-colors group-hover:border-primary/30"
                >
                  {chip}
                </span>
              ))}
            </div>
            <div className="flex items-center gap-1.5 text-xs font-medium text-primary">
              点击开始
              <ArrowRight className="h-3.5 w-3.5 transition-transform group-hover:translate-x-0.5" />
            </div>
          </button>

          {/* 任务线 B：追溯确认（确定性层主导，无证据不输出） */}
          <div className="flex flex-col rounded-2xl border bg-card p-6 shadow-sm transition-all hover:-translate-y-1 hover:border-primary/40 hover:shadow-xl hover:shadow-primary/10">
            <div className="flex items-center gap-4">
              <div className="flex h-12 w-12 shrink-0 items-center justify-center rounded-xl bg-success/10 text-success">
                <Link2 className="h-6 w-6" />
              </div>
              <div>
                <div className="text-xs font-semibold uppercase tracking-wider text-success">
                  指定任务
                </div>
                <strong className="mt-0.5 block text-lg leading-7">变更追溯与一致性确认</strong>
              </div>
            </div>
            <small className="mt-3 block text-sm leading-6 text-muted-foreground">
              模型只提名候选，判定由确定性工具完成，无证据不输出。
            </small>
            <div className="mt-4 flex-1 space-y-2">
              <button
                className="flex w-full items-center gap-2.5 rounded-lg border bg-background px-3.5 py-2.5 text-left text-sm transition-colors hover:border-primary/40 hover:bg-accent/60"
                onClick={() => onStarter('interface_generation')}
              >
                <Link2 className="h-4 w-4 shrink-0 text-muted-foreground" />
                <span className="flex-1">软件接口总览表生成 / 对比追溯</span>
                <ArrowRight className="h-3.5 w-3.5 shrink-0 text-muted-foreground" />
              </button>
              <button
                className="flex w-full items-center gap-2.5 rounded-lg border bg-background px-3.5 py-2.5 text-left text-sm transition-colors hover:border-primary/40 hover:bg-accent/60"
                onClick={() => onStarter('ssr_requirement_rewrite')}
              >
                <PenLine className="h-4 w-4 shrink-0 text-muted-foreground" />
                <span className="flex-1">SSR 需求描述改写（TSR→SSR）</span>
                <ArrowRight className="h-3.5 w-3.5 shrink-0 text-muted-foreground" />
              </button>
              <button
                className="flex w-full items-center gap-2.5 rounded-lg border bg-background px-3.5 py-2.5 text-left text-sm transition-colors hover:border-primary/40 hover:bg-accent/60"
                onClick={() => onStarter('general', PRESET_CHANGE_IMPACT)}
              >
                <Target className="h-4 w-4 shrink-0 text-muted-foreground" />
                <span className="flex-1">软件安全需求变更影响分析</span>
                <ArrowRight className="h-3.5 w-3.5 shrink-0 text-muted-foreground" />
              </button>
              <button
                className="flex w-full items-center gap-2.5 rounded-lg border bg-background px-3.5 py-2.5 text-left text-sm transition-colors hover:border-primary/40 hover:bg-accent/60"
                onClick={() => onStarter('general', PRESET_FSR_MISSING)}
              >
                <ShieldAlert className="h-4 w-4 shrink-0 text-muted-foreground" />
                <span className="flex-1">软件安全需求缺失识别</span>
                <ArrowRight className="h-3.5 w-3.5 shrink-0 text-muted-foreground" />
              </button>
            </div>
          </div>
        </div>
      </div>
    </div>
  )
}
