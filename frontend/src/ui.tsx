import { useState } from 'react'
import type { ReactNode } from 'react'
import { AlertCircle, Check, Copy, Film, Heart, LoaderCircle, Play, SearchX } from 'lucide-react'
import type { SaveState, VideoKind, VideoRole, VideoSummary } from './api'
import { Diagram } from './Diagram'
import { clock, completion } from './format.ts'

export function usePreference(name: string, fallback: string) {
  const key = 'vedio.' + name
  const [value, setValue] = useState(() => {
    try { return localStorage.getItem(key) ?? fallback } catch { return fallback }
  })
  return [value, (next: string) => {
    setValue(next)
    try { localStorage.setItem(key, next) } catch { /* private webview */ }
  }] as const
}

export function Loading() {
  return <div className="empty" role="status"><LoaderCircle className="spin" />正在加载…</div>
}

export function Empty({ children, error, retry }: { children: ReactNode; error?: boolean; retry?: () => void }) {
  return <div className="empty" role={error ? 'alert' : 'status'}>
    {error ? <AlertCircle size={28} /> : <SearchX size={28} />}
    <span>{children}</span>
    {retry && <button className="secondary" onClick={retry}>重试</button>}
  </div>
}

export function Favorite({ video, save }: { video: VideoSummary; save: SaveState }) {
  const [saving, setSaving] = useState(false)
  const title = video.favorite ? '取消收藏' : '收藏视频'
  return <button className={'icon favorite' + (video.favorite ? ' saved' : '')}
    aria-label={title} title={title} disabled={saving} aria-pressed={video.favorite} onClick={() => {
      setSaving(true)
      save(video.id, { favorite: !video.favorite }).catch(() => {}).finally(() => setSaving(false))
    }}>
    <Heart size={18} fill={video.favorite ? 'currentColor' : 'none'} />
  </button>
}

export function CopyButton({ value }: { value: string }) {
  const [copied, setCopied] = useState(false)
  return <button className="icon" aria-label="复制路径" title="复制路径" onClick={async () => {
    try {
      await navigator.clipboard.writeText(value)
      setCopied(true)
      setTimeout(() => setCopied(false), 1600)
    } catch { window.prompt('请复制路径', value) }
  }}>{copied ? <Check size={16} /> : <Copy size={16} />}</button>
}

export function KindBadge({ kind }: { kind: VideoKind }) {
  return <span className={'kind-pill ' + kind}>{kind === 'course' ? '学习视频' : '原始视频'}</span>
}

export function RoleBadge({ role }: { role: VideoRole }) {
  if (role === 'core') return null
  return <span className="role-pill">{role === 'archive' ? '历史' : '选修'}</span>
}

export function illustrated(video: Pick<VideoSummary, 'kind' | 'sourceCount' | 'cover'>): boolean {
  return video.kind === 'course' || video.sourceCount > 0 || !video.cover
}

export function Thumbnail({ video, hero }: { video: VideoSummary; hero?: boolean }) {
  const [broken, setBroken] = useState(false)
  const progress = completion(video)
  const useDiagram = illustrated(video)
  return <div className={'thumbnail' + (hero ? ' hero-cover' : '')}>
    {useDiagram
      ? <Diagram video={video} />
      : video.cover && !broken
      ? <img decoding="async" loading={hero ? 'eager' : 'lazy'} src={video.cover} alt="" onError={() => setBroken(true)} />
      : <div className="placeholder"><Film size={32} /><span>{video.topic || video.category}</span></div>}
    <div className="shade" />
    {video.available && <span className="watch"><Play fill="currentColor" size={21} /></span>}
    {!hero && <>
      {!useDiagram && <span className="duration">{clock(video.duration)}</span>}
      {!video.available ? <span className="badge missing">文件缺失</span> :
        progress === 100 && <span className="badge"><Check size={14} />已看完</span>}
    </>}
    {progress > 0 && progress < 100 && <span className="progress"><i style={{ width: progress + '%' }} /></span>}
  </div>
}
