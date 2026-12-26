import type { TopicView, VideoSummary } from './api.ts'
import { joinHeadline } from './coverText.ts'
import { completion } from './format.ts'

export interface PathStep {
  key: string
  index: number
  video: VideoSummary
  label: string
  headline: string
  takeaway: string
  concepts: string[]
  nextPrompt: string
}

export interface PathStage {
  title: string
  summary: string
  steps: PathStep[]
}

export interface TopicSummary {
  totalDuration: number
  durationLabel: string
  completed: number
  started: number
  total: number
  action: {
    video: VideoSummary
    lessonIndex: number
    resume: boolean
    replay: boolean
  } | null
}

export function durationText(seconds: number): string {
  const total = Math.max(0, Math.round(seconds))
  const hours = Math.floor(total / 3600)
  const minutes = Math.floor((total % 3600) / 60)
  if (hours > 0) return minutes > 0 ? `${hours} 小时 ${minutes} 分` : `${hours} 小时`
  if (minutes > 0) return `${minutes} 分钟`
  return total > 0 ? `${total} 秒` : '0 分钟'
}

export function isInProgress(v: Pick<VideoSummary, 'progress' | 'duration'>): boolean {
  const pct = completion(v)
  return pct > 0 && pct < 100 && (v.progress >= 15 || pct >= 3)
}

export function courseOrder(a: VideoSummary, b: VideoSummary): number {
  return (
    Number(a.role === 'elective') - Number(b.role === 'elective') ||
    (a.order ?? 999) - (b.order ?? 999) ||
    Date.parse(b.created) - Date.parse(a.created)
  )
}

export function topicSummary(videos: VideoSummary[]): TopicSummary {
  const available = videos.filter(v => v.available)
  const totalDuration = available.reduce((sum, v) => sum + (v.duration || 0), 0)
  let completed = 0, started = 0
  for (const v of available) {
    const pct = completion(v)
    if (pct === 100) completed++
    else if (isInProgress(v)) started++
  }
  const byCourse = [...available].sort(courseOrder)
  const indexOf = (target: VideoSummary) => byCourse.findIndex(v => v.id === target.id) + 1
  const unfinished = available
    .filter(v => v.lastPlayed && isInProgress(v))
    .sort((a, b) => Date.parse(b.lastPlayed) - Date.parse(a.lastPlayed))[0]
  const firstUnwatched = byCourse.find(v => completion(v) < 100)
  let action: TopicSummary['action'] = null
  if (unfinished) {
    action = { video: unfinished, lessonIndex: indexOf(unfinished), resume: true, replay: false }
  } else if (firstUnwatched) {
    action = { video: firstUnwatched, lessonIndex: indexOf(firstUnwatched), resume: false, replay: false }
  } else if (byCourse[0]) {
    action = { video: byCourse[0], lessonIndex: 1, resume: false, replay: true }
  }
  return {
    totalDuration,
    durationLabel: durationText(totalDuration),
    completed,
    started,
    total: available.length,
    action,
  }
}

function shortLabel(video: VideoSummary, curated?: string): string {
  if (curated) return curated
  const clean = video.title.replace(/[：:｜|·—-].*$/, '').trim()
  return clean.length <= 10 ? clean : clean.slice(0, 9) + '…'
}

export function buildPathway(
  videos: VideoSummary[],
  topic?: Partial<TopicView>,
): { steps: PathStep[]; stages: PathStage[] } {
  const available = videos.filter(v => v.available).sort(courseOrder)
  if (!available.length) return { steps: [], stages: [] }

  const byId = new Map(available.map(v => [v.id, v]))
  const definedStages = topic?.stages?.filter(s => s.videos.length) || []
  const bridges = topic?.bridges || {}

  const materialize = (list: VideoSummary[]): PathStep[] =>
    list.map((v, i) => {
      const bridge = bridges[v.id]
      return {
        key: `${v.id}@${i}`,
        index: i + 1,
        video: v,
        label: shortLabel(v, bridge?.label),
        headline: joinHeadline(v.title),
        takeaway: bridge?.takeaway || v.summary || '',
        concepts: v.tags.slice(0, 3),
        nextPrompt: bridge?.nextPrompt || '',
      }
    })

  if (definedStages.length) {
    const used = new Set<string>()
    const groups: { title: string; summary: string; items: VideoSummary[] }[] = []
    for (const stage of definedStages) {
      const items: VideoSummary[] = []
      for (const vid of stage.videos) {
        const match = byId.get(vid)
        if (match && !used.has(vid)) {
          used.add(vid)
          items.push(match)
        }
      }
      if (items.length) groups.push({ title: stage.title, summary: stage.summary || '', items })
    }
    const rest = available.filter(v => !used.has(v.id))
    if (rest.length) groups.push({ title: '延伸选修', summary: '', items: rest })
    const ordered = groups.flatMap(g => g.items)
    const steps = materialize(ordered)
    const stages: PathStage[] = []
    let cursor = 0
    for (const g of groups) {
      stages.push({ title: g.title, summary: g.summary, steps: steps.slice(cursor, cursor + g.items.length) })
      cursor += g.items.length
    }
    return { steps, stages }
  }

  // Only show a flat pathway automatically when there are multiple lessons or bridges configured.
  if (available.length < 2 && !Object.keys(bridges).length) return { steps: [], stages: [] }
  const steps = materialize(available)
  return { steps, stages: [{ title: '', summary: '', steps }] }
}
