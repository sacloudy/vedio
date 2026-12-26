import type { TopicView, VideoKind, VideoSummary } from './api.ts'

export function clock(seconds: number): string {
  const s = Number.isFinite(seconds) ? Math.max(0, Math.floor(seconds)) : 0
  const pad = (v: number) => String(v).padStart(2, '0')
  return [s >= 3600 ? String(Math.floor(s / 3600)) : null, pad(Math.floor(s / 60) % 60), pad(s % 60)]
    .filter(x => x !== null)
    .join(':')
}

export function stamp(seconds: number): string {
  const base = clock(seconds)
  const frac = seconds % 1
  if (!Number.isFinite(seconds) || frac < 0.001) return base
  return base + String(Number(frac.toFixed(3))).replace(/^0/, '')
}

export function parseStamp(input: string): number {
  const value = input.trim()
  if (!/^(?:(?:\d+:)?\d{1,2}:)?\d+(?:\.\d+)?$/.test(value)) return NaN
  const parts = value.split(':').map(Number)
  if (parts.slice(1).some(n => n >= 60)) return NaN
  return parts.reduce((total, n) => total * 60 + n, 0)
}

export function bytes(n: number): string {
  if (!Number.isFinite(n)) return '—'
  if (n < 1000) return n + ' B'
  if (n < 1e6) return (n / 1e3).toFixed(1) + ' KB'
  if (n < 1e9) return (n / 1e6).toFixed(1) + ' MB'
  return (n / 1e9).toFixed(2) + ' GB'
}

/** Index the last item at or before the playhead. At a shared boundary, show the next item. */
export function activeIndex<T>(items: T[], getStart: (item: T) => number, time: number): number {
  let lo = 0, hi = items.length
  while (lo < hi) {
    const mid = (lo + hi) >>> 1
    if (getStart(items[mid]) <= time) lo = mid + 1
    else hi = mid
  }
  return lo - 1
}

export function dateText(iso: string, detailed = false): string {
  const date = new Date(iso)
  if (!Number.isFinite(date.getTime())) return '—'
  return new Intl.DateTimeFormat('zh-CN', {
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    ...(detailed ? ({ hour: '2-digit', minute: '2-digit' } as const) : {}),
  }).format(date)
}

export function completion({ progress, duration }: { progress: number; duration: number }): number {
  if (!duration || !progress) return 0
  if (progress >= duration - Math.min(2, duration * 0.02)) return 100
  return Math.min(99, Math.max(1, Math.round((progress / duration) * 100)))
}

export function splitNames(text: string): string[] {
  return [...new Set(text.split(/[,，、\n]/).map(s => s.trim()).filter(Boolean))]
}

export function isHistorical(v: Pick<VideoSummary, 'archived' | 'nextId' | 'role'>): boolean {
  return !!(v.archived || v.nextId || v.role === 'archive')
}

export function groupKey(category: string, topic: string): string {
  return JSON.stringify([category, topic])
}

export function noteLines(text: string, duration: number): { text: string; start?: number }[] {
  let start: number | undefined
  return text.split(/\r?\n/).flatMap(line => {
    const match = line.match(/^\s*\[((?:\d+:)?\d{1,2}:\d{2}(?:\.\d+)?)\]/)
    if (match) {
      const at = parseStamp(match[1])
      start = Number.isFinite(at) && (duration <= 0 || at < duration) ? at : undefined
    } else if (/^\s*\[[^\]]+ \d+:/.test(line) || !line.trim()) {
      start = undefined
    }
    return line.trim() ? [{ text: line, start }] : []
  })
}

export function screenshotUrl(base: string, src: string): string {
  if (!src || /^(?:[a-z][\w+.-]*:|\/\/)/i.test(src.trim())) return ''
  try {
    const name = decodeURIComponent(src.split(/[?#]/)[0].split('/').at(-1) || '')
    if (/[\\/\0]/.test(name) || name.startsWith('.') || !/\.(?:png|jpe?g|webp|gif|avif)$/i.test(name)) return ''
    return base + '/images/' + encodeURIComponent(name)
  } catch {
    return ''
  }
}

export function videoLink(id: string, seconds?: number, panel?: 'anchor' | 'subtitle' | 'source' | 'guide'): string {
  const params = new URLSearchParams()
  if (seconds !== undefined && Number.isFinite(seconds) && seconds >= 0) params.set('t', String(Math.max(0, seconds)))
  if (panel) params.set('panel', panel)
  return '#/watch/' + encodeURIComponent(id) + (params.size ? '?' + params : '')
}

export function searchLink(term: string, kind = ''): string {
  const params = new URLSearchParams({ q: term })
  if (kind) params.set('kind', kind)
  return '#/search?' + params
}

export function shelfLink(
  shelf: string,
  opts?: { category?: string; tag?: string; kind?: VideoKind | '' },
): string {
  const params = new URLSearchParams()
  if (opts?.category) params.set('category', opts.category)
  if (opts?.tag) params.set('tag', opts.tag)
  if (opts?.kind) params.set('kind', opts.kind)
  return '#' + shelf + (params.size ? '?' + params : '')
}

export function topicLink(
  target: Pick<TopicView, 'slug' | 'category' | 'name' | 'ephemeral'> | { category: string; topic: string; slug?: string },
  project = '',
): string {
  const params = new URLSearchParams()
  const slug = 'slug' in target ? target.slug : undefined
  const ephemeral = 'ephemeral' in target ? target.ephemeral : !slug
  if (slug && !ephemeral) {
    params.set('slug', slug)
  } else {
    params.set('category', target.category)
    params.set('topic', 'name' in target ? target.name : target.topic)
  }
  if (project) params.set('project', project)
  return '#/topics?' + params
}

export function knowledgeLink(concept = ''): string {
  const params = new URLSearchParams({ view: 'knowledge' })
  if (concept) params.set('concept', concept)
  return '#/topics?' + params
}

export interface Route {
  video: string
  time?: number
  panel: string
  shelf: string
  query: string
  searchKind: string
  kind: VideoKind | ''
  slug: string
  category: string
  topic: string
  project: string
  tag: string
  knowledge: boolean
  concept: string
}

export function parseRoute(hash: string): Route {
  const [rawPath, query] = hash.slice(1).split('?')
  const path = rawPath || '/'
  const params = new URLSearchParams(query)
  const start = Number(params.get('t'))
  const time = params.has('t') && Number.isFinite(start) && start >= 0 ? start : undefined
  const id = path.startsWith('/watch/') ? path.slice(7) : ''
  let video = ''
  try {
    video = decodeURIComponent(id)
  } catch {
    /* malformed bookmark */
  }
  const rawKind = params.get('kind') ?? ''
  const kind: VideoKind | '' = rawKind === 'raw' || rawKind === 'course' ? rawKind : ''
  const topic = params.get('topic') ?? ''
  const slug = params.get('slug') ?? ''
  const knownShelf = ['/recent', '/favorites', '/manage', '/search', '/topics', '/notes', '/history'].includes(path)
    ? path
    : '/'
  // Unify any `#/?topic=...` bookmark directly into the single `/topics` learning page.
  const shelf = !video && knownShelf === '/' && (topic || slug) ? '/topics' : knownShelf
  return {
    video,
    time,
    panel: params.get('panel') ?? '',
    shelf,
    query: params.get('q') ?? '',
    searchKind: path === '/search' ? rawKind : '',
    kind: path === '/search' ? '' : kind,
    slug,
    category: params.get('category') ?? '',
    topic,
    project: params.get('project') ?? '',
    tag: params.get('tag') ?? '',
    knowledge: params.get('view') === 'knowledge',
    concept: params.get('concept') ?? '',
  }
}
