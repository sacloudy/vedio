declare global {
  interface Window {
    vedioDesktop?: {
      readonly titlebar?: 'overlay'
      reveal: (id?: string) => Promise<void> | void
      revealCurrent: () => Promise<void> | void
      trash: (id: string) => Promise<void> | void
      choose: () => Promise<void> | void
      update: (id: string) => Promise<void> | void
      search: () => void
    }
  }
}

export type VideoKind = 'raw' | 'course'
export type VideoRole = 'core' | 'elective' | 'archive'
export type SearchKind = 'video' | 'anchor' | 'guide' | 'note' | 'subtitle' | 'source'

export interface VideoSummary {
  id: string
  title: string
  kind: VideoKind
  category: string
  topic: string
  tags: string[]
  role: VideoRole
  order: number
  projects: string[]
  summary: string
  courseId: string
  version: number
  duration: number
  size: number
  width: number
  height: number
  codec: string
  audio: boolean
  created: string
  file: string
  original: string
  cover: string
  guide: string
  available: boolean
  archived: boolean
  progress: number
  favorite: boolean
  lastPlayed: string
  anchorCount: number
  cueCount: number
  sourceCount: number
  hasGuide: boolean
  hasNote: boolean
  entryId: string
  previousId: string
  nextId: string
  versionChange: string
  versionManaged: boolean
  topicOrder?: number
}

export interface Anchor {
  time: number
  endTime?: number | null
  title: string
  note?: string
  concepts?: string[]
}

export interface Concept {
  name: string
  time: number
}

export interface Cue {
  start: number
  end: number
  text: string
}

export interface Source {
  start: number
  end: number
  path: string
  externalPath?: string
  line: number
  endLine?: number
  symbol: string
  sha256?: string
  snippet?: string
  firstLine?: number
  verificationBasis?: 'snapshot' | 'manifest' | 'import'
  verified: boolean
  cursorTarget: string
}

export interface Resource {
  name: string
  file: string
  url: string
}

export interface VersionItem {
  id: string
  title: string
  version: number
  change: string
  archived: boolean
  managed: boolean
  current: boolean
}

export interface VideoDetail extends VideoSummary {
  anchors: Anchor[]
  concepts: Concept[]
  cues: Cue[]
  sources: Source[]
  resources: Resource[]
  notes: string
  versions: VersionItem[]
}

export interface GuideDoc {
  exists: boolean
  path: string
  content: string
  updatedAt: string
}

export interface Stage {
  title: string
  summary?: string
  videos: string[]
}

export interface Bridge {
  label?: string
  takeaway?: string
  nextPrompt?: string
}

export interface GlossaryItem {
  term: string
  meaning: string
}

export interface ArchNode {
  id: string
  label: string
  role?: string
  x: number
  y: number
  w?: number
  h?: number
  videos: string[]
}

export interface ArchEdge {
  source: string
  target: string
  label?: string
}

export interface Architecture {
  caption?: string
  width?: number
  height?: number
  nodes: ArchNode[]
  edges: ArchEdge[]
}

export interface Capstone {
  checklist: string[]
  scenario?: string
  hint?: string
}

export interface Reference {
  title: string
  text: string
  url?: string
}

export interface TopicView {
  slug: string
  category: string
  name: string
  summary: string
  order: number
  stages?: Stage[]
  bridges?: Record<string, Bridge>
  architecture?: Architecture
  glossary?: GlossaryItem[]
  capstone?: Capstone
  references?: Reference[]
  videoCount: number
  ephemeral: boolean
}

export interface SearchHit {
  id: string
  kind: SearchKind
  start: number
  text: string
  snippet: string
  videoTitle: string
  category: string
  topic: string
  archived: boolean
}

export interface Management {
  root: string
  total: number
  size: number
  missing: number
  free: number
  duplicates: string[][]
  archivedCount: number
}

export type StatePatch = Partial<{ progress: number; favorite: boolean; notes: string }>
export type SaveState = (id: string, patch: StatePatch) => Promise<void>
export type VideoMetaPatch = Partial<{
  title: string
  kind: VideoKind
  category: string
  topic: string
  tags: string[]
  role: VideoRole
  order: number
  projects: string[]
  summary: string
}>

export const endpoint = (id: string) => '/api/videos/' + encodeURIComponent(id)

async function request<T>(url: string, init?: RequestInit): Promise<T> {
  let response: Response
  try {
    response = await fetch(url, { cache: 'no-store', ...init })
  } catch {
    throw new Error('本地服务连接失败，请检查服务是否正在运行。')
  }
  if (!response.ok) {
    const error = await response.json().catch(() => null)
    throw new Error(typeof error?.detail === 'string' ? error.detail : '请求失败（' + response.status + '）')
  }
  return response.json()
}

const json = (method: string, value: object) => ({
  method,
  headers: { 'Content-Type': 'application/json' },
  body: JSON.stringify(value),
})

export const listVideos = (includeArchived = false) =>
  request<VideoSummary[]>('/api/videos' + (includeArchived ? '?includeArchived=true' : ''))
export const getVideo = (id: string) => request<VideoDetail>(endpoint(id))

export function patchState(id: string, patch: StatePatch) {
  const update = json('PATCH', patch)
  const keepalive = !patch.notes || new Blob([update.body]).size <= 48 * 1024
  return request<VideoSummary>(endpoint(id), { ...update, keepalive })
}

export const patchMeta = (id: string, patch: VideoMetaPatch) =>
  request<VideoSummary>(endpoint(id) + '/meta', json('PATCH', patch))

export const putAnchors = (id: string, anchors: Anchor[]) =>
  request<{ ok: true; anchors: Anchor[] }>(endpoint(id) + '/anchors', json('PUT', { anchors }))

export const getGuide = (id: string) => request<GuideDoc>(endpoint(id) + '/guide')
export const putGuide = (id: string, content: string) =>
  request<{ ok: true; path: string; updatedAt: string }>(endpoint(id) + '/guide', json('PUT', { content }))

export const listTopics = () => request<TopicView[]>('/api/topics')
export const createTopic = (topic: { slug?: string; category: string; name: string; summary?: string; order?: number }) =>
  request<TopicView>('/api/topics', json('POST', topic))
export const updateTopic = (
  slug: string,
  patch: Partial<{ category: string; name: string; summary: string; order: number }>,
) => request<TopicView>('/api/topics/' + encodeURIComponent(slug), json('PATCH', patch))

export const linkVersion = (previous: string, next: string, change = '') =>
  request<{ ok: true; entryId: string }>('/api/versions/link', json('POST', { previous, next, change }))
export const undoVersion = (previous: string, next: string) =>
  request<{ ok: true }>('/api/versions/undo', json('POST', { previous, next }))

export function search(
  q: string,
  opts?: { kind?: string; limit?: number; includeHistory?: boolean },
) {
  const params = new URLSearchParams({ q })
  if (opts?.kind) params.set('kind', opts.kind)
  if (opts?.limit) params.set('limit', String(opts.limit))
  if (opts?.includeHistory === false) params.set('includeHistory', 'false')
  return request<SearchHit[]>('/api/search?' + params)
}

export const management = () => request<Management>('/api/management')
export const rescan = () => request<{ added: number; updated: number; total: number }>('/api/rescan', json('POST', {}))
