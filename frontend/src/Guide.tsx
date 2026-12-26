import { useEffect, useMemo, useRef, useState } from 'react'
import Markdown from 'react-markdown'
import gfm from 'remark-gfm'
import { ArrowUp, BookOpen, Eye, ExternalLink, PencilLine, Save as SaveIcon, Waypoints, X } from 'lucide-react'
import { getGuide, putGuide } from './api'
import type { GuideDoc, Resource } from './api'
import { clock, parseStamp, screenshotUrl } from './format.ts'
import { Empty, Loading } from './ui'

// Match relative video links (`video.mp4#t=12.5`) or inline hash anchors (`#t=12.5`).
export function videoTarget(href: string, duration: number, file: string): number | 'top' | undefined {
  if (/^#t=\d+(?:\.\d+)?$/.test(href)) {
    const time = Number(href.slice(3))
    return Number.isFinite(time) && (duration <= 0 || time < duration) ? time : undefined
  }
  const match = /^([^?#]+\.(?:mp4|mov|mkv|webm|m4v))(?:\?[^#]*)?(?:#(.*))?$/i.exec(href)
  if (!match) return
  try {
    const path = decodeURIComponent(match[1]).trim()
    if (/^(?:[a-z][\w+.-]*:|\/\/)|[\\\0]/i.test(path)) return
    if (path.startsWith('/') && !path.endsWith('/' + file)) return
  } catch {
    return
  }
  const fragment = match[2]
  if (!fragment?.startsWith('t=')) return 'top'
  if (!/^t=\d+(?:\.\d+)?$/.test(fragment)) return
  const time = Number(fragment.slice(2))
  if (Number.isFinite(time) && (duration <= 0 || time < duration)) return time
}

/** Turn standalone `[MM:SS]` or `[H:MM:SS]` markers outside fenced code blocks into clickable `#t=<sec>` links. */
export function linkifyTimestamps(markdown: string, duration: number): string {
  const lines = markdown.split(/\r?\n/)
  let fenced = false
  return lines.map(line => {
    if (/^\s*```/.test(line)) {
      fenced = !fenced
      return line
    }
    if (fenced) return line
    // Skip timestamps already inside markdown links `[00:12](...)`.
    return line.replace(/\[((?:\d+:)?\d{1,2}:\d{2}(?:\.\d+)?)\](?!\()/g, (full, raw) => {
      const sec = parseStamp(raw)
      if (!Number.isFinite(sec) || (duration > 0 && sec >= duration)) return full
      return `[${raw}](#t=${sec})`
    })
  }).join('\n')
}

interface Props {
  videoId: string
  file: string
  duration: number
  archived?: boolean
  guideResource?: Resource
  autoScroll?: boolean
  getTime: () => number
  seek: (time: number, focusPlayer?: boolean) => void
  onSaved?: () => void
}

export default function GuideSection({
  videoId, file, duration, archived, guideResource, autoScroll, getTime, seek, onSaved,
}: Props) {
  const [doc, setDoc] = useState<GuideDoc>()
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [editing, setEditing] = useState(false)
  const [preview, setPreview] = useState(false)
  const [draft, setDraft] = useState('')
  const [saving, setSaving] = useState(false)
  const [saveError, setSaveError] = useState('')
  const panel = useRef<HTMLElement>(null)
  const area = useRef<HTMLTextAreaElement>(null)

  useEffect(() => {
    let active = true
    setLoading(true)
    setError('')
    setEditing(false)
    setPreview(false)
    getGuide(videoId)
      .then(data => {
        if (!active) return
        setDoc(data)
        setDraft(data.content)
        setLoading(false)
        if (autoScroll) panel.current?.scrollIntoView?.({ block: 'start' })
      })
      .catch(err => {
        if (!active) return
        setError((err as Error).message)
        setLoading(false)
      })
    return () => { active = false }
  }, [videoId, autoScroll])

  const rendered = useMemo(
    () => linkifyTimestamps(editing ? draft : doc?.content || '', duration),
    [editing, draft, doc?.content, duration],
  )

  useEffect(() => {
    if (editing && !preview) area.current?.focus()
  }, [editing, preview])

  function openEditor() {
    setDraft(doc?.content || '')
    setSaveError('')
    setPreview(false)
    setEditing(true)
  }

  function insertTime() {
    const marker = `[${clock(getTime())}] `
    const el = area.current
    if (!el) {
      setDraft(prev => (prev ? prev + '\n' : '') + marker)
      return
    }
    const start = el.selectionStart ?? draft.length
    const end = el.selectionEnd ?? draft.length
    const next = draft.slice(0, start) + marker + draft.slice(end)
    setDraft(next)
    setTimeout(() => {
      el.focus()
      const pos = start + marker.length
      el.setSelectionRange(pos, pos)
    }, 0)
  }

  async function save(e: React.FormEvent) {
    e.preventDefault()
    if (saving) return
    setSaving(true)
    setSaveError('')
    try {
      const res = await putGuide(videoId, draft)
      setDoc({ exists: !!draft.trim(), path: res.path, content: draft, updatedAt: res.updatedAt })
      setEditing(false)
      setPreview(false)
      onSaved?.()
    } catch (err) {
      setSaveError((err as Error).message)
    } finally {
      setSaving(false)
    }
  }

  const hasContent = !!(doc?.exists && doc.content.trim())

  return <section className="panel guide" ref={panel} aria-label="文本讲解">
    <div className="row guide-bar">
      <h3><BookOpen size={17} />文本讲解</h3>
      <div className="tool-row">
        {guideResource && hasContent && !editing &&
          <a className="link" href={guideResource.url} target="_blank" rel="noreferrer">原文<ExternalLink size={13} /></a>}
        {!archived && !editing &&
          <button type="button" className={hasContent ? 'secondary guide-edit-btn' : 'primary guide-edit-btn'} onClick={openEditor}>
            <PencilLine size={14} />{hasContent ? '编辑讲解' : '添加简短文本讲解'}
          </button>}
        {editing && <>
          <button type="button" className="link" onClick={insertTime}>
            <Waypoints size={14} />插入当前时间
          </button>
          <button type="button" className="secondary" onClick={() => setPreview(p => !p)}>
            <Eye size={14} />{preview ? '继续编辑' : '预览'}
          </button>
          <button type="button" className="icon" aria-label="取消编辑讲解" disabled={saving} onClick={() => setEditing(false)}>
            <X size={16} />
          </button>
        </>}
      </div>
    </div>

    {loading ? <Loading /> : error ? <Empty error>{error}</Empty> : editing ? (
      <form className="guide-editor" onSubmit={save}>
        {preview ? (
          <article className="guide-preview">
            {rendered.trim() ? <GuideMarkdown content={rendered} guideUrl={guideResource?.url} file={file} duration={duration} seek={seek} />
              : <p className="subtle">暂无讲解内容。</p>}
          </article>
        ) : (
          <textarea
            ref={area}
            rows={10}
            maxLength={500000}
            aria-label="文本讲解 Markdown"
            placeholder={'支持 Markdown 语法。\n用 [01:25] 或 video.mp4#t=85 标记时间点，阅读时可点击直接跳播。'}
            value={draft}
            onChange={e => setDraft(e.target.value)}
          />
        )}
        {saveError && <p role="alert" className="caution">{saveError}</p>}
        <div className="row guide-editor-end">
          <small>保存至库内 guide.md 并即时更新全文搜索索引</small>
          <div className="tool-row">
            <button type="button" className="secondary" disabled={saving} onClick={() => setEditing(false)}>取消</button>
            <button type="submit" className="primary" disabled={saving}>
              <SaveIcon size={14} />{saving ? '保存中…' : '保存讲解'}
            </button>
          </div>
        </div>
      </form>
    ) : hasContent ? (
      <article>
        <GuideMarkdown content={rendered} guideUrl={guideResource?.url} file={file} duration={duration} seek={seek} />
      </article>
    ) : (
      <p className="subtle">
        尚未撰写文本讲解。{!archived && '点击右上角「添加简短文本讲解」，可用 Markdown 记录核心思路并用 [MM:SS] 绑定画面时间点。'}
      </p>
    )}
  </section>
}

function GuideMarkdown({
  content, guideUrl, file, duration, seek,
}: {
  content: string
  guideUrl?: string
  file: string
  duration: number
  seek: (time: number, focusPlayer?: boolean) => void
}) {
  return <Markdown skipHtml remarkPlugins={[gfm]} components={{
    img: ({ src, alt }) => {
      const image = typeof src === 'string' && guideUrl && screenshotUrl(guideUrl, src)
      return image ? <img src={image} loading="lazy" alt={alt || '讲义插图'} /> : <span>{alt}</span>
    },
    a: ({ href, children }) => {
      const target = videoTarget(href || '', duration, file)
      if (target !== undefined) {
        const action = target === 'top' ? '回到播放器' : '跳转到本片 ' + clock(target)
        return <button type="button" className="link inline-jump" title={action} onClick={() => {
          if (target !== 'top') seek(target, true)
          window.scrollTo(0, 0)
        }}>{children || action}<ArrowUp size={13} aria-hidden="true" /></button>
      }
      return href && /^https?:\/\/[^/\s]/i.test(href)
        ? <a href={href} target="_blank" rel="noopener noreferrer">{children}</a>
        : <span>{children}</span>
    },
    table: ({ children }) => <div className="guide-table"><table>{children}</table></div>,
  }}>{content}</Markdown>
}
