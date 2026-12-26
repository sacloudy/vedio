import { lazy, memo, Suspense, useCallback, useEffect, useMemo, useRef, useState } from 'react'
import {
  ArrowLeft, ArrowUpRight, BookOpen, Captions, CheckCheck, ChevronDown, ClipboardPen, Code2,
  ExternalLink, FileText, FolderOpen, Gauge, GitBranch, Layers3, ListVideo, PencilLine, Plus,
  RotateCcw, Save as SaveIcon, Trash2, TriangleAlert, Upload, Waypoints, X,
} from 'lucide-react'
import { endpoint, getVideo, putAnchors } from './api'
import type { Anchor, Resource, SaveState, Source, VideoDetail, VideoSummary } from './api'
import {
  activeIndex, bytes, clock, completion, dateText, isHistorical, noteLines, parseStamp,
  shelfLink, splitNames, stamp, topicLink, videoLink,
} from './format.ts'
import { useLibrary, VideoMenu } from './QuickOrganize'
import { CopyButton, Empty, Favorite, KindBadge, Loading, RoleBadge, usePreference } from './ui'

const GuideSection = lazy(() => import('./Guide'))

type Tab = 'anchor' | 'subtitle' | 'source'
type Seek = (time: number, focusPlayer?: boolean) => void

const tabs = [
  { key: 'anchor', label: '锚点', Icon: ListVideo },
  { key: 'subtitle', label: '字幕', Icon: Captions },
  { key: 'source', label: '源码', Icon: Code2 },
] as const

function cursorUrl(source: Source): string {
  if (!source.verified || !source.cursorTarget || !source.cursorTarget.startsWith('/')) return ''
  return 'cursor://file' + source.cursorTarget.split('/').map(encodeURIComponent).join('/') + ':' + source.line
}

function verificationLabel(basis?: Source['verificationBasis']): string {
  if (basis === 'snapshot') return '库内快照已核验'
  if (basis === 'manifest') return '与制片源码一致'
  return '与入库快照一致'
}

function CodeBlock({ source }: { source: Source }) {
  const focus = useRef<HTMLDivElement>(null)
  useEffect(() => {
    const line = focus.current, container = line?.parentElement
    if (line && container) container.scrollTop = Math.max(0, line.offsetTop - 60)
  }, [source])
  if (!source.snippet) return <p className="subtle">这处定位没有附带代码片段。</p>
  return <div className="snippet" tabIndex={0} aria-label="源码片段">
    {source.snippet.split('\n').map((text, i) => {
      const n = (source.firstLine || source.line) + i
      const selected = n >= source.line && n <= (source.endLine || source.line)
      return <div key={i} className={selected ? 'focus-line' : ''} ref={n === source.line ? focus : undefined}>
        <span>{n}</span><code>{text}</code>
      </div>
    })}
  </div>
}

function SourceDetail({ source, seek }: { source: Source; seek: Seek }) {
  const label = source.line > 0
    ? '第 ' + source.line + (source.endLine && source.endLine !== source.line ? '–' + source.endLine : '') + ' 行'
    : ''
  const link = cursorUrl(source)
  const displayPath = source.externalPath || source.path
  return <div className="source">
    <div className="row">
      <button className="stamp" onClick={() => seek(source.start)}>{clock(source.start)}</button>
      {link
        ? <span className="status"><CheckCheck size={15} />{verificationLabel(source.verificationBasis)}</span>
        : <span className="status caution"><TriangleAlert size={14} />版本未核验</span>}
    </div>
    <h3>{source.symbol || displayPath.split('/').at(-1)}</h3>
    <div className="source-path"><code>{displayPath}</code><CopyButton value={displayPath} /></div>
    <div className="row">
      <small>{label}</small>
      {link && <a href={link} className="link">在 Cursor 打开<ExternalLink size={13} /></a>}
    </div>
    <CodeBlock source={source} />
  </div>
}

interface AnchorDraft {
  editingIndex: number | null
  at: string
  title: string
  note: string
  concepts: string
}

const Inspector = memo(function Inspector({
  data, time, preferredPanel, seek, getTime, onAnchorsSaved,
}: {
  data: VideoDetail
  time: number
  preferredPanel: string
  seek: Seek
  getTime: () => number
  onAnchorsSaved: (anchors: Anchor[]) => void
}) {
  const { anchors, cues, sources } = data
  const archived = isHistorical(data)
  const [tab, setTab] = useState<Tab>(() => {
    if (preferredPanel === 'subtitle' || preferredPanel === 'source' || preferredPanel === 'anchor') return preferredPanel
    if (anchors.length) return 'anchor'
    if (sources.length) return 'source'
    if (cues.length) return 'subtitle'
    return 'anchor'
  })
  const [query, setQuery] = useState('')
  const [form, setForm] = useState<AnchorDraft | null>(null)
  const [saving, setSaving] = useState(false)
  const [formError, setFormError] = useState('')
  const list = useRef<HTMLDivElement>(null)
  const lower = query.toLowerCase().trim()

  const anchorIdx = activeIndex(anchors, a => a.time, time)
  const cueIdx = activeIndex(cues, c => c.start, time)
  const sourceIdx = activeIndex(sources, s => s.start, time)
  const current = tab === 'anchor' ? anchorIdx : tab === 'subtitle' ? cueIdx : sourceIdx

  useEffect(() => {
    const parent = list.current
    if (!parent || lower || form) return
    const child = parent.querySelector<HTMLElement>('[aria-current=true]')
    if (child) parent.scrollTop = Math.max(0, child.offsetTop - parent.clientHeight * 0.32)
  }, [current, tab, lower, form])

  const filteredAnchors = useMemo(() =>
    anchors.map((item, index) => ({ index, item })).filter(({ item }) =>
      !lower || [item.title, item.note || '', ...(item.concepts || [])].join(' ').toLowerCase().includes(lower),
    ), [anchors, lower])

  const filteredCues = useMemo(() =>
    cues.map((item, index) => ({ index, item })).filter(({ item }) =>
      !lower || item.text.toLowerCase().includes(lower),
    ), [cues, lower])

  const filteredSources = useMemo(() =>
    sources.map((item, index) => ({ index, item })).filter(({ item }) =>
      !lower || [item.symbol, item.path, item.externalPath || '', String(item.line), item.snippet || '']
        .join(' ').toLowerCase().includes(lower),
    ), [sources, lower])

  const showingSources = tab === 'source' ? sources.filter(s => s.start <= time && time < s.end) : []

  function startAddAnchor() {
    setFormError('')
    setForm({
      editingIndex: null,
      at: stamp(Math.min(getTime(), Math.max(0, data.duration - 0.1))),
      title: '',
      note: '',
      concepts: '',
    })
  }

  function startEditAnchor(index: number) {
    const item = anchors[index]
    setFormError('')
    setForm({
      editingIndex: index,
      at: stamp(item.time),
      title: item.title,
      note: item.note || '',
      concepts: (item.concepts || []).join('，'),
    })
  }

  async function saveAnchor(e: React.FormEvent) {
    e.preventDefault()
    if (!form || saving) return
    const t = parseStamp(form.at)
    const cleanTitle = form.title.trim()
    if (!cleanTitle) { setFormError('请输入锚点标题。'); return }
    if (!Number.isFinite(t) || t < 0 || (data.duration > 0 && t >= data.duration)) {
      setFormError('时间点须在 0 到视频总时长之内。'); return
    }
    const nextItem: Anchor = {
      time: Math.round(t * 1000) / 1000,
      title: cleanTitle,
      note: form.note.trim(),
      concepts: splitNames(form.concepts),
    }
    const base = anchors.filter((_, i) => i !== form.editingIndex)
    if (base.some(a => Math.abs(a.time - nextItem.time) < 0.001)) {
      setFormError('该时间点已存在锚点，请微调秒数或编辑原有锚点。'); return
    }
    const next = [...base, nextItem].sort((a, b) => a.time - b.time)
    setSaving(true); setFormError('')
    try {
      const res = await putAnchors(data.id, next)
      onAnchorsSaved(res.anchors)
      setForm(null)
    } catch (err) {
      setFormError((err as Error).message)
    } finally {
      setSaving(false)
    }
  }

  async function removeAnchor(index: number) {
    if (saving) return
    const next = anchors.filter((_, i) => i !== index)
    setSaving(true)
    try {
      const res = await putAnchors(data.id, next)
      onAnchorsSaved(res.anchors)
      if (form?.editingIndex === index) setForm(null)
    } catch (err) {
      setFormError((err as Error).message)
    } finally {
      setSaving(false)
    }
  }

  const count = tab === 'anchor' ? filteredAnchors.length : tab === 'subtitle' ? filteredCues.length : filteredSources.length

  return <aside className="inspector">
    <div className="panel-tabs">
      {tabs.map(({ key, label, Icon }) => <button key={key}
        className={tab === key ? 'on' : ''} aria-pressed={tab === key}
        onClick={() => { setTab(key); setQuery(''); setForm(null) }}>
        <Icon size={16} />{label}
        {key === 'anchor' && anchors.length > 0 && <small>({anchors.length})</small>}
        {key === 'source' && sources.length > 0 && <small>({sources.length})</small>}
      </button>)}
    </div>

    {tab === 'anchor' && !archived && <div className="anchor-toolbar">
      <button type="button" className="secondary add-anchor-btn" onClick={startAddAnchor} disabled={saving}>
        <Plus size={14} />在当前时间添加锚点
      </button>
    </div>}

    {tab === 'anchor' && form && <form className="anchor-form" onSubmit={saveAnchor}>
      <div className="anchor-form-row">
        <input name="time" aria-label="锚点时间" required value={form.at}
          onChange={e => setForm({ ...form, at: e.target.value })} placeholder="01:25" />
        <input name="title" aria-label="锚点标题" required maxLength={500} value={form.title}
          onChange={e => setForm({ ...form, title: e.target.value })} placeholder="这段讲什么？" autoFocus />
      </div>
      <textarea name="note" rows={2} maxLength={4000} aria-label="简短讲解"
        value={form.note} onChange={e => setForm({ ...form, note: e.target.value })}
        placeholder="补充关键结论、步骤或源码思路（可选）" />
      <input name="concepts" aria-label="知识点标签" value={form.concepts}
        onChange={e => setForm({ ...form, concepts: e.target.value })}
        placeholder="知识点标签，逗号分隔（如 故障恢复，检查点）" />
      {formError && <p role="alert" className="caution">{formError}</p>}
      <div className="anchor-form-actions">
        <button type="button" className="secondary" disabled={saving} onClick={() => setForm(null)}>取消</button>
        <button type="submit" className="primary" disabled={saving}>
          {saving ? '保存中…' : form.editingIndex !== null ? '更新锚点' : '保存锚点'}
        </button>
      </div>
    </form>}

    {(tab === 'anchor' ? anchors.length : tab === 'subtitle' ? cues.length : sources.length) === 0 ? (
      <div className="empty">
        {tab === 'anchor'
          ? '暂未添加时间锚点。点击上方按钮即可在任意画面位置做标记。'
          : `暂未收录本片的${tabs.find(t => t.key === tab)?.label}。`}
      </div>
    ) : <>
      <div className="within">
        <input type="search" aria-label="在本片内查找"
          placeholder={'搜索本片' + tabs.find(t => t.key === tab)?.label}
          value={query} onChange={e => setQuery(e.target.value)} />
        <small>{count} 条</small>
      </div>
      {tab === 'source' && !lower && (showingSources.length
        ? <div className="sources" key={sourceIdx}>{showingSources.map((s, i) => <SourceDetail key={i} source={s} seek={seek} />)}</div>
        : <p className="subtle source-hint">此时段没有源码定位。选择下方的函数跳转到对应片段。</p>)}
      <div className="inspector-list" ref={list}>
        {tab === 'anchor' && filteredAnchors.map(({ index, item }) => (
          <div key={item.time} className={'anchor-row' + (index === anchorIdx ? ' active' : '')}>
            <button type="button" aria-current={index === anchorIdx} onClick={() => seek(item.time)}>
              <time>{clock(item.time)}</time>
              <span>
                {item.title}
                {item.note && <small className="summary">{item.note}</small>}
                {!!item.concepts?.length && <span className="anchor-concepts">
                  {item.concepts.map(c => <em key={c}>{c}</em>)}
                </span>}
              </span>
            </button>
            {!archived && <div className="anchor-ops">
              <button type="button" className="icon" title="编辑锚点" aria-label={'编辑锚点 ' + item.title}
                onClick={() => startEditAnchor(index)}><PencilLine size={13} /></button>
              <button type="button" className="icon danger" title="删除锚点" aria-label={'删除锚点 ' + item.title}
                onClick={() => void removeAnchor(index)}><Trash2 size={13} /></button>
            </div>}
          </div>
        ))}
        {tab === 'subtitle' && filteredCues.map(({ index, item }) => (
          <button key={index} aria-current={item.start <= time && time < item.end} onClick={() => seek(item.start)}>
            <time>{clock(item.start)}</time><span>{item.text}</span>
          </button>
        ))}
        {tab === 'source' && filteredSources.map(({ index, item }) => (
          <button key={index} aria-current={item.start <= time && time < item.end}
            onClick={() => { seek(item.start); setQuery('') }}>
            <time>{clock(item.start)}</time>
            <span>
              {item.symbol || item.path.split('/').at(-1)}
              <small>{(item.externalPath || item.path).split('/').at(-1)} · {item.line}</small>
            </span>
          </button>
        ))}
        {count === 0 && <div className="empty">未找到匹配内容。</div>}
      </div>
    </>}
  </aside>
})

function Notes({ data, save, getTime, seek }: { data: VideoDetail; save: SaveState; getTime: () => number; seek: Seek }) {
  const [text, setText] = useState(data.notes)
  const [state, setState] = useState<'initial' | 'changed' | 'saving' | 'saved' | 'error'>('initial')
  const ref = useRef<HTMLTextAreaElement>(null)
  const dirty = useRef<string | undefined>(undefined)
  const revision = useRef(0)

  useEffect(() => {
    if (dirty.current === undefined && (state === 'initial' || state === 'saved')) setText(data.notes)
  }, [data.notes, state])

  const commit = useCallback(async () => {
    if (dirty.current === undefined) return
    const notes = dirty.current, rev = revision.current
    dirty.current = undefined
    setState('saving')
    try {
      await save(data.id, { notes })
      if (rev === revision.current) setState('saved')
    } catch {
      if (rev === revision.current) {
        dirty.current = notes
        setState('error')
      }
    }
  }, [data.id, save])

  useEffect(() => {
    if (state !== 'changed') return
    const timer = setTimeout(commit, 800)
    return () => clearTimeout(timer)
  }, [text, state, commit])

  useEffect(() => {
    const flush = () => { void commit() }
    window.addEventListener('pagehide', flush)
    window.addEventListener('vedio:close', flush)
    window.addEventListener('blur', flush)
    return () => {
      window.removeEventListener('pagehide', flush)
      window.removeEventListener('vedio:close', flush)
      window.removeEventListener('blur', flush)
      flush()
    }
  }, [commit])

  function change(next: string) {
    setText(next)
    dirty.current = next
    revision.current++
    setState('changed')
  }

  const links = noteLines(text, data.duration).filter(n => n.start !== undefined && n.text.trim().startsWith('['))
  return <div className="panel notes">
    <div className="row">
      <h3><ClipboardPen size={17} />学习笔记</h3>
      <small role="status">{{ initial: '', changed: '正在编辑', saving: '正在保存…', saved: '已保存', error: '未保存，请重试' }[state]}</small>
    </div>
    {!!links.length && <div className="note-times">
      {links.map((n, i) => <button className="stamp" key={i} title={n.text}
        onClick={() => { seek(n.start!); window.scrollTo(0, 0) }}>{clock(n.start!)}</button>)}
    </div>}
    <textarea maxLength={100000} ref={ref} placeholder="记录思路、问题或实验结果…" value={text} aria-label="学习笔记"
      onBlur={() => { void commit() }} onChange={e => change(e.target.value)} />
    <div className="row">
      <button className="link" onClick={() => {
        change((text ? text + '\n' : '') + '[' + clock(getTime()) + '] ')
        ref.current?.focus()
      }}><Waypoints size={15} />插入当前时间</button>
      <button className="secondary" onClick={commit} disabled={state !== 'changed' && state !== 'error'}>
        <SaveIcon size={15} />保存
      </button>
    </div>
  </div>
}

function Resources({ data }: { data: VideoDetail }) {
  const desktop = window.vedioDesktop
  const archived = isHistorical(data)
  const extraResources = data.resources.filter(r => r.file !== data.guide)
  return <div className="panel materials">
    <h3><BookOpen size={17} />配套资料与文件</h3>
    {extraResources.length ? extraResources.map((r, i) => (
      <a className="resource" key={i} href={r.url} target="_blank" rel="noreferrer" title={r.file}>
        <FileText size={16} /><span>{r.name}</span><ExternalLink size={14} />
      </a>
    )) : <p className="subtle">暂未附带其他外部资料文件。</p>}
    <details open>
      <summary>文件信息 <ChevronDown size={15} /></summary>
      <div className="source-path"><code>{data.file}</code><CopyButton value={data.file} /></div>
      <small>
        {[
          data.width && data.height ? `${data.width} × ${data.height}` : '',
          data.codec ? data.codec.toUpperCase() : '',
          bytes(data.size),
          dateText(data.created),
        ].filter(Boolean).join('　')}
      </small>
      {desktop && data.available && <div className="file-actions">
        <button className="link" onClick={() => void desktop.reveal(data.id)}><FolderOpen size={15} />在访达中显示</button>
        {!archived && <button className="link" onClick={() => void desktop.update(data.id)}><Upload size={14} />更新版本</button>}
        {!archived && <button className="link danger" onClick={() => void desktop.trash(data.id)}><Trash2 size={14} />移到废纸篓</button>}
      </div>}
    </details>
  </div>
}

const speeds = ['0.75', '1', '1.25', '1.5', '1.75', '2']
const numeric = (n: number) => n

interface Props {
  video: VideoSummary
  time?: number
  panel: string
  save: SaveState
  onMutated: () => Promise<void>
}

function Theater({ video, time, panel, save, data, setData, onMutated }: Props & {
  data: VideoDetail
  setData: React.Dispatch<React.SetStateAction<VideoDetail | undefined>>
}) {
  const { findTopic } = useLibrary()
  const start = useRef(time ?? (completion(data) === 100 ? 0 : data.progress || 0))
  const boundaries = useMemo(() => {
    const seconds = new Set<number>()
    for (const a of data.anchors) {
      seconds.add(a.time)
      if (a.endTime != null) seconds.add(a.endTime)
    }
    for (const c of data.cues) { seconds.add(c.start); seconds.add(c.end) }
    for (const s of data.sources) { seconds.add(s.start); seconds.add(s.end) }
    return [...seconds].sort((a, b) => a - b)
  }, [data.anchors, data.cues, data.sources])

  const slot = useCallback((seconds: number) => activeIndex(boundaries, numeric, seconds), [boundaries])
  const [index, setIndex] = useState(() => slot(start.current))
  const [preference, setSpeed] = usePreference('speed', '1')
  const speed = speeds.includes(preference) ? preference : '1'
  const desktop = window.vedioDesktop
  const [failed, setFailed] = useState(false)
  const media = useRef<HTMLVideoElement>(null)
  const captions = useRef<TextTrack | undefined>(undefined)
  const [overlay, setOverlay] = useState(false)
  const getTime = useCallback(() => media.current?.currentTime ?? start.current, [])
  const lastSaved = useRef<number | undefined>(undefined)
  const ready = useRef(false)
  const hasPlayed = useRef(false)

  const seek = useCallback((t: number, focusPlayer = false) => {
    const el = media.current
    if (!el || !Number.isFinite(t)) return
    start.current = t
    setIndex(slot(t))
    if (focusPlayer) el.focus({ preventScroll: true })
    if (el.readyState >= 1) {
      el.currentTime = t
      void el.play().catch(() => {})
    }
  }, [slot])

  useEffect(() => {
    const jump = (e: Event) => seek((e as CustomEvent<number>).detail)
    window.addEventListener('vedio:seek', jump)
    setIndex(slot(getTime()))
    return () => window.removeEventListener('vedio:seek', jump)
  }, [seek, slot, getTime])

  const bookmark = useRef(time)
  useEffect(() => {
    if (time !== undefined && time !== bookmark.current) seek(time)
    bookmark.current = time
  }, [time, seek])

  useEffect(() => {
    const el = media.current
    if (!el || !data.cues.length || !window.VTTCue) return
    const track = el.addTextTrack('subtitles', '课程字幕', 'zh')
    for (const [i, cue] of data.cues.entries()) {
      const beforeNext = data.cues[i + 1]?.start
      const end = beforeNext && beforeNext > cue.start ? Math.min(cue.end, beforeNext - 0.001) : cue.end
      if (end > cue.start) track.addCue(new VTTCue(cue.start, end, cue.text))
    }
    captions.current = track
    track.mode = 'disabled'
    const changed = () => setOverlay(track.mode === 'showing')
    el.textTracks.addEventListener('change', changed)
    return () => {
      el.textTracks.removeEventListener('change', changed)
      track.mode = 'disabled'
      captions.current = undefined
    }
  }, [data.cues])

  const persist = useCallback((el: HTMLVideoElement, force = false) => {
    if (!ready.current || !hasPlayed.current || !Number.isFinite(el.currentTime)) return
    const pos = el.ended ? data.duration : el.currentTime
    if (lastSaved.current !== undefined && Math.abs(lastSaved.current - pos) < (force ? 0.05 : 5)) return
    lastSaved.current = pos
    void save(data.id, { progress: pos }).catch(() => { lastSaved.current = undefined })
  }, [save, data.id, data.duration])

  useEffect(() => {
    const el = media.current
    if (!el) return
    const flush = () => persist(el, true)
    window.addEventListener('pagehide', flush)
    window.addEventListener('vedio:close', flush)
    document.addEventListener('visibilitychange', flush)
    return () => {
      flush()
      window.removeEventListener('pagehide', flush)
      window.removeEventListener('vedio:close', flush)
      document.removeEventListener('visibilitychange', flush)
      ready.current = false
      el.pause()
      el.removeAttribute('src')
      el.load()
    }
  }, [persist])

  const topicObj = findTopic(video.category, video.topic)
  const guideResource: Resource | undefined = data.resources.find(r => r.file === data.guide)
    || data.resources.find(r => /\.(?:md|markdown)$/i.test(r.file))

  const handleAnchorsSaved = useCallback((nextAnchors: Anchor[]) => {
    setData(prev => prev ? { ...prev, anchors: nextAnchors, anchorCount: nextAnchors.length } : prev)
    void onMutated()
  }, [setData, onMutated])

  return <div className="theater">
    <div className="stage">
      {video.available && !failed ? (
        <video controls playsInline tabIndex={0} preload="metadata" ref={media}
          src={endpoint(video.id) + '/stream'} poster={video.cover || undefined}
          onError={() => setFailed(true)}
          onLoadedMetadata={e => {
            const el = e.currentTarget
            el.currentTime = Math.max(0, Math.min(start.current, el.duration || data.duration))
            el.playbackRate = Number(speed)
            ready.current = true
            void el.play().catch(() => {})
          }}
          onPlaying={() => { hasPlayed.current = true }}
          onTimeUpdate={e => { setIndex(slot(e.currentTarget.currentTime)); persist(e.currentTarget) }}
          onRateChange={e => {
            const value = String(e.currentTarget.playbackRate)
            if (ready.current && speeds.includes(value) && value !== speed) setSpeed(value)
          }}
          onPause={e => persist(e.currentTarget, true)}
          onEnded={e => persist(e.currentTarget, true)} />
      ) : (
        <Empty error>{video.available ? '浏览器无法播放此文件。请用本机播放器打开原片。' : '原片已离线，请在管理页重新扫描。'}</Empty>
      )}

      <div className="title-row">
        <div>
          <h1>{video.title}</h1>
          <div className="meta">
            <KindBadge kind={video.kind} />
            <RoleBadge role={video.role} />
            <a className="topic-link" href={topicObj ? topicLink(topicObj) : topicLink({ category: video.category, topic: video.topic })}>
              <Layers3 size={14} />{video.topic || video.category}<ArrowUpRight size={13} />
            </a>
            <span>{clock(data.duration)}</span>
            {!!data.version && <span>v{data.version}</span>}
            {video.available && !failed && <label className="speed"><Gauge size={15} />
              <select aria-label="播放速度" value={speed} onChange={e => {
                const value = e.target.value
                if (media.current) media.current.playbackRate = Number(value)
                setSpeed(value)
              }}>{speeds.map(item => <option key={item} value={item}>{item}×</option>)}</select>
            </label>}
            {!!data.cues.length && <button className="link" aria-pressed={overlay} onClick={() => {
              if (captions.current) captions.current.mode = overlay ? 'disabled' : 'showing'
            }}><Captions size={14} />{overlay ? '隐藏外挂字幕' : '显示外挂字幕'}</button>}
            <button className="link" onClick={() => seek(0)}><RotateCcw size={13} />从头播放</button>
            {data.available && desktop &&
              <button className="link" onClick={() => void desktop.reveal(video.id)}><FolderOpen size={14} />访达</button>}
          </div>
          {video.summary && <p className="lesson-summary">{video.summary}</p>}
          <div className="tags">
            <button className="link" onClick={() => {
              media.current?.pause()
              document.querySelector<HTMLTextAreaElement>('.notes textarea')?.focus()
            }}><ClipboardPen size={14} />记笔记</button>
            {video.projects.map(p => (
              <a key={'p:' + p} className="project-tag"
                href={topicObj ? topicLink(topicObj, p) : topicLink({ category: video.category, topic: video.topic }, p)}>
                {p}
              </a>
            ))}
            {[...new Set(video.tags)].map(tag => <a key={tag} href={shelfLink('/', { tag })}>#{tag}</a>)}
          </div>
          {(data.versions.length > 1 || data.versionChange) && <div className="version-bar">
            <GitBranch size={14} />
            {data.versions.map((ver, i) => (
              <a key={ver.id} href={videoLink(ver.id)}
                className={'version-chip' + (ver.current ? ' current' : '')}
                aria-current={ver.current ? 'page' : undefined}>
                v{ver.version || i + 1}{ver.archived ? '（历史）' : ''}
              </a>
            ))}
            {data.versionChange && <span className="version-note">{data.versionChange}</span>}
          </div>}
        </div>
        <div className="player-actions">
          <Favorite video={video} save={save} />
          <VideoMenu video={video} />
        </div>
      </div>
    </div>

    <Inspector
      data={data}
      time={boundaries[index] ?? -1}
      preferredPanel={panel}
      seek={seek}
      getTime={getTime}
      onAnchorsSaved={handleAnchorsSaved}
    />

    <div className="followup">
      <Suspense fallback={<Loading />}>
        <GuideSection
          videoId={data.id}
          file={data.file}
          duration={data.duration}
          archived={isHistorical(data)}
          guideResource={guideResource}
          autoScroll={panel === 'guide'}
          getTime={getTime}
          seek={seek}
          onSaved={() => { void onMutated() }}
        />
      </Suspense>
      <Notes data={data} save={save} getTime={getTime} seek={seek} />
      <Resources data={data} />
    </div>
  </div>
}

export function Player(props: Props) {
  const [data, setData] = useState<VideoDetail>()
  const [error, setError] = useState('')
  const [attempt, setAttempt] = useState(0)

  useEffect(() => {
    let active = true
    setError('')
    getVideo(props.video.id)
      .then(d => { if (active) setData(d) })
      .catch(e => { if (active) setError((e as Error).message) })
    return () => { active = false }
  }, [props.video.id, attempt])

  return <>
    <a className="back" href="#/"><ArrowLeft size={16} />返回视频库</a>
    {error ? <Empty error retry={() => setAttempt(n => n + 1)}>{error}</Empty>
      : !data ? <Loading />
      : <Theater {...props} data={data} setData={setData} />}
  </>
}
