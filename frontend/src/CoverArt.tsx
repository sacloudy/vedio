import {
  AudioLines, BookOpen, BrainCircuit, Braces, ChartNoAxesCombined, CloudUpload,
  Database, FileText, GitBranch, Layers3, ListChecks, ListOrdered, MessagesSquare, Network,
  RefreshCcw, Search, ShieldCheck, Split, SquareTerminal, Timer, Wrench,
} from 'lucide-react'

const marks = {
  database: Database, branch: GitBranch, queue: ListOrdered,
  clock: Timer, code: Braces, document: FileText, search: Search,
  cloud: CloudUpload, compare: Split, terminal: SquareTerminal,
  chat: MessagesSquare, network: Network, replay: RefreshCcw,
  chart: ChartNoAxesCombined, check: ListChecks, stack: Layers3,
  model: BrainCircuit, tool: Wrench, signal: AudioLines, shield: ShieldCheck,
} as const

export type ArtKey = keyof typeof marks

const rules: [RegExp, ArtKey][] = [
  [/wal|sqlite|db|存储|数据库|日志|索引/i, 'database'],
  [/重放|恢复|restart|durable|retry|回滚|检查点/i, 'replay'],
  [/检索|search|rag|召回|向量|记忆/i, 'search'],
  [/网络|协议|rpc|http|网关|路由|socket/i, 'network'],
  [/队列|调度|scheduler|queue|并发|异步/i, 'queue'],
  [/分支|git|版本|树|编排/i, 'branch'],
  [/终端|cli|shell|沙箱|容器/i, 'terminal'],
  [/隔离|安全|权限|鉴权|sandbox|acl/i, 'shield'],
  [/模型|llm|agent|推理|注意力|transformer/i, 'model'],
  [/工具|tool|mcp|插件|skill/i, 'tool'],
  [/对比|评测|benchmark|赛马/i, 'compare'],
  [/架构|分层|内核|运行时|runtime/i, 'stack'],
]

export function inferArt(hint: string, id: string): ArtKey {
  for (const [pattern, key] of rules) {
    if (pattern.test(hint)) return key
  }
  const fallback: ArtKey[] = ['code', 'stack', 'database', 'branch', 'terminal', 'network', 'tool', 'model']
  const seed = parseInt(id.slice(-4), 16) || 0
  return fallback[seed % fallback.length]
}

export function CoverArt({ art, accent, paper }: { art?: ArtKey; accent: string; paper: string }) {
  const Icon = art && Object.hasOwn(marks, art) ? marks[art] : BookOpen
  const dot = (x: number, y: number, r = 9) =>
    <circle key={x + ',' + y} cx={x} cy={y} r={r} stroke={accent} strokeWidth="5" fill={paper} />
  return <g transform="translate(549 169)" color={accent} strokeLinejoin="round" strokeLinecap="round">
    {art === 'network' ? <>
      <path d="M-51-41L0-12L51-41M0-12V47M-51-41V18L0 47L51 18V-41" stroke={accent} strokeWidth="4.5" fill="none" />
      <path d="M-51-41L0-12L51-41 0-67Z" fill={accent} opacity=".16" />
      {dot(-51, -41)}{dot(51, -41)}{dot(0, 47)}{dot(-51, 18, 6)}{dot(51, 18, 6)}
      <circle cy="-12" r="11" fill={accent} />
    </> : art === 'signal' ?
      [9, 23, 15, 42, 57, 34, 13, 29, 41, 17, 9].map((h, i) =>
        <path key={i} d={'M' + (i - 5) * 12 + ' -' + h + 'v' + 2 * h} stroke={accent} opacity={0.44 + 0.56 * h / 57} strokeWidth="7" />) :
    art === 'compare' ? <>
      <path d="M-49-58V58M-19-58V58M11-58V58M41-58V58" stroke={accent} opacity=".15" strokeWidth="2" />
      <path d="M-54 32L-24 11L14 33L54-43V55H-54Z" fill={accent} opacity=".11" />
      <path d="M-54-20L-24-42L14-21L54 22" fill="none" stroke={accent} strokeWidth="5" strokeDasharray="7 9" />
      <path d="M-54 32L-24 11L14 33L54-43" fill="none" stroke={accent} strokeWidth="6" />
      {dot(-54, 32, 6)}{dot(54, -43, 7)}
    </> : art === 'clock' || art === 'replay' ? <>
      <circle r="63" stroke={accent} strokeWidth="4" strokeDasharray="1 14.2" fill="none" opacity=".42" />
      <Icon x="-48" y="-48" width={96} height={96} strokeWidth={1.6} />
    </> : art === 'search' ? <>
      <path d="M-60-51H46M-60-26H27M-60-1H46M-60 24H18M-60 49H1" stroke={accent} opacity=".2" strokeWidth="7" />
      <Icon x="-42" y="-42" width={114} height={114} strokeWidth={1.6} />
    </> : <>
      <path d="M-63 48L-6-54H64L7 48Z" fill={accent} opacity=".085" />
      <Icon x="-54" y="-54" width={108} height={108} strokeWidth={1.5} />
    </>}
  </g>
}
