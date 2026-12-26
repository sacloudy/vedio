import { createContext, useContext, useEffect, useId, useLayoutEffect, useMemo, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import { createPortal } from 'react-dom'
import {
  ArrowUpRight, Check, Ellipsis, FolderInput, GitBranch, PencilLine, Search, Trash2, Upload, X,
} from 'lucide-react'
import { createTopic, linkVersion, patchMeta, undoVersion, updateTopic } from './api'
import type { TopicView, VideoKind, VideoMetaPatch, VideoRole, VideoSummary } from './api'
import { clock, groupKey, isHistorical, splitNames, topicLink } from './format.ts'

export type OrganizeAction =
  | { type: 'edit'; video: VideoSummary }
  | { type: 'move'; video: VideoSummary }
  | { type: 'topic'; topic?: TopicView }
  | { type: 'version'; video: VideoSummary }
  | { type: 'undo'; video: VideoSummary }

interface LibraryContextValue {
  videos: VideoSummary[]
  topics: TopicView[]
  reload: () => Promise<void>
  open: (action: OrganizeAction) => void
  findTopic: (category: string, name: string) => TopicView | undefined
}

const Context = createContext<LibraryContextValue>({
  videos: [],
  topics: [],
  reload: async () => {},
  open: () => {},
  findTopic: () => undefined,
})

export const useLibrary = () => useContext(Context)

export function Find({ value, onChange, hint }: { value: string; onChange: (s: string) => void; hint: string }) {
  return <label className="text-find">
    <Search size={16} />
    <input type="search" value={value} aria-label={hint} placeholder={hint} onChange={e => onChange(e.target.value)} />
  </label>
}

export function LibraryProvider({
  videos, topics, reload, children,
}: {
  videos: VideoSummary[]
  topics: TopicView[]
  reload: () => Promise<void>
  children: ReactNode
}) {
  const [action, setAction] = useState<OrganizeAction>()
  const topicMap = useMemo(() => new Map(topics.map(t => [groupKey(t.category, t.name), t])), [topics])
  const findTopic = (category: string, name: string) => topicMap.get(groupKey(category, name))
  const close = () => setAction(undefined)
  return <Context.Provider value={{ videos, topics, reload, open: setAction, findTopic }}>
    {children}
    <MoveNotice />
    {action?.type === 'edit' && <QuickEditModal video={action.video} close={close} />}
    {action?.type === 'move' && <MoveModal video={action.video} close={close} />}
    {action?.type === 'topic' && <TopicModal initial={action.topic} close={close} />}
    {(action?.type === 'version' || action?.type === 'undo') &&
      <VersionModal mode={action.type} video={action.video} close={close} />}
  </Context.Provider>
}

export function VideoMenu({ video }: { video: VideoSummary }) {
  const { open } = useLibrary()
  const desktop = window.vedioDesktop
  const [visible, setVisible] = useState(false)
  const trigger = useRef<HTMLButtonElement>(null)
  const menu = useRef<HTMLDivElement>(null)
  const id = useId()
  const archived = isHistorical(video)

  const dismiss = () => {
    setVisible(false)
    trigger.current?.focus({ preventScroll: true })
  }

  useLayoutEffect(() => {
    const el = menu.current, anchor = trigger.current
    if (!visible || !el || !anchor) return
    const rect = anchor.getBoundingClientRect()
    const above = rect.bottom + el.offsetHeight + 12 > innerHeight
    el.style.top = Math.max(6, above ? rect.top - el.offsetHeight - 5 : rect.bottom + 5) + 'px'
    el.style.left = Math.max(6, Math.min(innerWidth - el.offsetWidth - 6, rect.right - el.offsetWidth)) + 'px'
    el.querySelector<HTMLButtonElement>('button:enabled')?.focus({ preventScroll: true })
    const hide = () => setVisible(false)
    const outside = (event: Event) => {
      const node = event.target as Node
      if (!el.contains(node) && !anchor.contains(node)) hide()
    }
    document.addEventListener('pointerdown', outside, true)
    document.addEventListener('focusin', outside)
    document.addEventListener('scroll', outside, true)
    window.addEventListener('resize', hide)
    window.addEventListener('hashchange', hide)
    return () => {
      document.removeEventListener('pointerdown', outside, true)
      document.removeEventListener('focusin', outside)
      document.removeEventListener('scroll', outside, true)
      window.removeEventListener('resize', hide)
      window.removeEventListener('hashchange', hide)
    }
  }, [visible])

  return <>
    <button type="button" ref={trigger} className="icon video-menu-button" aria-haspopup="menu" aria-expanded={visible}
      title="视频操作" aria-label={'视频操作 ' + video.title} aria-controls={visible ? id : undefined}
      onKeyDown={e => { if (e.key === 'ArrowDown') { e.preventDefault(); setVisible(true) } }}
      onClick={() => setVisible(!visible)}>
      <Ellipsis size={19} />
    </button>
    {visible && createPortal(<div id={id} ref={menu} className="video-menu" role="menu" aria-label="视频操作"
      onKeyDown={e => {
        if (e.key === 'Escape' || e.key === 'Tab') { dismiss(); return }
        const items = [...e.currentTarget.querySelectorAll<HTMLButtonElement>('button:enabled')]
        const index = items.indexOf(document.activeElement as HTMLButtonElement)
        const next = { ArrowDown: index + 1, ArrowUp: index - 1, Home: 0, End: items.length - 1 }[e.key]
        if (next !== undefined && items.length) {
          e.preventDefault()
          items[(next + items.length) % items.length].focus({ preventScroll: true })
        }
      }}>
      {!archived && <>
        <button type="button" role="menuitem" className="link" onClick={() => { dismiss(); open({ type: 'edit', video }) }}>
          <PencilLine size={15} />整理信息
        </button>
        <button type="button" role="menuitem" className="link" onClick={() => { dismiss(); open({ type: 'move', video }) }}>
          <FolderInput size={15} />移动到主题
        </button>
        <button type="button" role="menuitem" className="link" onClick={() => {
          dismiss()
          document.querySelector('video')?.pause()
          if (desktop) void desktop.update(video.id)
          else open({ type: 'version', video })
        }}>
          <Upload size={15} />更新视频版本
        </button>
      </>}
      {video.previousId && !video.nextId && !video.versionManaged &&
        <button type="button" role="menuitem" className="link" onClick={() => { dismiss(); open({ type: 'undo', video }) }}>
          <GitBranch size={15} />撤销版本关联
        </button>}
      {desktop && <button type="button" role="menuitem" className="link danger" disabled={!video.available}
        title={video.available ? '移到系统废纸篓' : '文件已离线，请先恢复文件并重新扫描'}
        onClick={() => {
          dismiss()
          document.querySelector('video')?.pause()
          void desktop.trash(video.id)
        }}>
        <Trash2 size={15} />删除视频
      </button>}
    </div>, document.body)}
  </>
}

function useDialog(busy: boolean, close: () => void) {
  const ref = useRef<HTMLDialogElement>(null)
  useEffect(() => {
    const el = ref.current!
    document.querySelector('video')?.pause()
    el.showModal()
    return () => el.close()
  }, [])
  return {
    ref,
    onCancel: (e: React.SyntheticEvent) => { e.preventDefault(); if (!busy) close() },
  }
}

function QuickEditModal({ video, close }: { video: VideoSummary; close: () => void }) {
  const { topics, videos, reload, findTopic } = useLibrary()
  const [title, setTitle] = useState(video.title)
  const [kind, setKind] = useState<VideoKind>(video.kind)
  const [category, setCategory] = useState(video.category)
  const [topic, setTopic] = useState(video.topic)
  const [role, setRole] = useState<VideoRole>(video.role)
  const [order, setOrder] = useState(String(video.order || 999))
  const [tags, setTags] = useState(video.tags.join('，'))
  const [projects, setProjects] = useState(video.projects.join('，'))
  const [summary, setSummary] = useState(video.summary)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const dialog = useDialog(busy, close)

  const categories = useMemo(
    () => [...new Set([...topics.map(t => t.category), ...videos.map(v => v.category)].filter(Boolean))],
    [topics, videos],
  )
  const topicOptions = useMemo(
    () => [...new Set(topics.filter(t => !category || t.category === category).map(t => t.name))],
    [topics, category],
  )

  async function submit(e: React.FormEvent) {
    e.preventDefault()
    if (busy) return
    const cleanTitle = title.trim()
    const cleanCategory = category.trim()
    const cleanTopic = topic.trim()
    if (!cleanTitle) { setError('请输入视频名称。'); return }
    if (!cleanCategory || !cleanTopic) { setError('请填写分类与主题名称。'); return }
    const numOrder = Number(order)
    if (!Number.isInteger(numOrder) || numOrder < 1 || numOrder > 999) {
      setError('主题内顺序需为 1 至 999 的整数。'); return
    }
    const nextTags = splitNames(tags)
    const nextProjects = splitNames(projects)
    const patch: VideoMetaPatch = {}
    if (cleanTitle !== video.title) patch.title = cleanTitle
    if (kind !== video.kind) patch.kind = kind
    if (cleanCategory !== video.category) patch.category = cleanCategory
    if (cleanTopic !== video.topic) patch.topic = cleanTopic
    if (role !== video.role) patch.role = role
    if (numOrder !== video.order) patch.order = numOrder
    if (JSON.stringify(nextTags) !== JSON.stringify(video.tags)) patch.tags = nextTags
    if (JSON.stringify(nextProjects) !== JSON.stringify(video.projects)) patch.projects = nextProjects
    if (summary.trim() !== video.summary.trim()) patch.summary = summary.trim()
    if (!Object.keys(patch).length) { close(); return }

    setBusy(true); setError('')
    try {
      await patchMeta(video.id, patch)
      await reload()
      close()
      if (cleanCategory !== video.category || cleanTopic !== video.topic) {
        const dest = findTopic(cleanCategory, cleanTopic)
        notifyMoved({ category: cleanCategory, name: cleanTopic, slug: dest?.slug })
      }
    } catch (err) {
      setError((err as Error).message)
      setBusy(false)
    }
  }

  return <dialog {...dialog} className="intro-sheet editor" aria-labelledby="quick-edit-title">
    <form className="sheet-inner" onSubmit={submit}>
      <div className="sheet-bar">
        <h2 id="quick-edit-title">整理视频信息</h2>
        <button type="button" className="icon" aria-label="取消" disabled={busy} onClick={close}><X size={18} /></button>
      </div>
      <div className="sheet-body">
        <label>视频名称
          <input required maxLength={500} value={title} onChange={e => setTitle(e.target.value)} />
        </label>
        <div className="form-row">
          <label>视频类型
            <select value={kind} onChange={e => setKind(e.target.value as VideoKind)}>
              <option value="course">学习视频</option>
              <option value="raw">原始与私人视频</option>
            </select>
          </label>
          <label>学习角色
            <select value={role} disabled={!!video.nextId} onChange={e => setRole(e.target.value as VideoRole)}>
              <option value="core">主课</option>
              <option value="elective">选修</option>
              <option value="archive">归档历史</option>
            </select>
          </label>
        </div>
        <div className="form-row">
          <label>一级分类
            <input required maxLength={200} list="quick-categories" value={category} onChange={e => setCategory(e.target.value)} />
          </label>
          <label>主题内顺序
            <input type="number" required min={1} max={999} value={order} onChange={e => setOrder(e.target.value)} />
          </label>
        </div>
        <datalist id="quick-categories">{categories.map(c => <option key={c} value={c} />)}</datalist>
        <label>所属主题
          <input required maxLength={200} list="quick-topics" value={topic} onChange={e => setTopic(e.target.value)} />
        </label>
        <datalist id="quick-topics">{topicOptions.map(t => <option key={t} value={t} />)}</datalist>
        <div className="form-row">
          <label>标签（逗号分隔）
            <input value={tags} onChange={e => setTags(e.target.value)} placeholder="如 WAL，持久化" />
          </label>
          <label>关联项目
            <input value={projects} onChange={e => setProjects(e.target.value)} placeholder="如 MiniWAL" />
          </label>
        </div>
        <label>简短摘要
          <textarea rows={3} maxLength={8000} value={summary} onChange={e => setSummary(e.target.value)}
            placeholder="一句话说明这部视频解决的问题或学习要点" />
        </label>
      </div>
      {error && <p role="alert">{error}</p>}
      <div className="sheet-end">
        <small>直接写入库内元数据并同步搜索索引</small>
        <button type="button" className="secondary" disabled={busy} onClick={close}>取消</button>
        <button type="submit" className="primary" disabled={busy}>{busy ? '保存中…' : '保存'}</button>
      </div>
    </form>
  </dialog>
}

function MoveModal({ video, close }: { video: VideoSummary; close: () => void }) {
  const { topics, reload } = useLibrary()
  const [query, setQuery] = useState('')
  const [target, setTarget] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const dialog = useDialog(busy, close)

  const term = query.trim().toLowerCase()
  const byCategory = useMemo(() => {
    const map = new Map<string, TopicView[]>()
    for (const t of topics) {
      if (groupKey(t.category, t.name) === groupKey(video.category, video.topic)) continue
      if (term && !(t.category + ' ' + t.name).toLowerCase().includes(term)) continue
      const list = map.get(t.category) ?? []
      list.push(t)
      map.set(t.category, list)
    }
    return map
  }, [topics, video.category, video.topic, term])

  const destination = topics.find(t => groupKey(t.category, t.name) === target)

  async function submit(e: React.FormEvent) {
    e.preventDefault()
    if (busy || !destination) return
    setBusy(true); setError('')
    try {
      await patchMeta(video.id, { category: destination.category, topic: destination.name })
      await reload()
      close()
      notifyMoved({ category: destination.category, name: destination.name, slug: destination.ephemeral ? undefined : destination.slug })
    } catch (err) {
      setError((err as Error).message)
      setBusy(false)
    }
  }

  return <dialog {...dialog} className="intro-sheet editor move-video" aria-labelledby="move-title">
    <form className="sheet-inner" onSubmit={submit}>
      <div className="sheet-bar">
        <h2 id="move-title">移动到主题</h2>
        <button type="button" className="icon" aria-label="取消移动" disabled={busy} onClick={close}><X size={16} /></button>
      </div>
      <div className="sheet-body">
        <h3>{video.title}</h3>
        <small className="move-origin">当前主题　{video.category} / {video.topic}</small>
        <Find value={query} onChange={q => { setQuery(q); setTarget('') }} hint="搜索分类或主题" />
        <div className="move-options" role="radiogroup" aria-label="目标主题">
          {[...byCategory].map(([cat, items]) => <section key={cat}>
            <h4>{cat}</h4>
            {items.map(t => {
              const key = groupKey(t.category, t.name)
              return <label key={key}>
                <input type="radio" name="destination" value={key} checked={key === target} disabled={busy}
                  onChange={() => setTarget(key)} aria-label={cat + ' / ' + t.name} />
                <span>{t.name}</span><small>{t.videoCount} 部</small>
              </label>
            })}
          </section>)}
          {!byCategory.size && <p className="subtle">{term ? '没有匹配的主题。' : '请先在「学习主题」新建另一个主题。'}</p>}
        </div>
      </div>
      {error && <p role="alert">{error}</p>}
      <div className="sheet-end">
        <small>保留原文件、锚点、讲解与笔记</small>
        <button type="button" className="secondary" disabled={busy} onClick={close}>取消</button>
        <button type="submit" className="primary" disabled={!destination || busy}>{busy ? '移动中…' : '确认移动'}</button>
      </div>
    </form>
  </dialog>
}

function TopicModal({ initial, close }: { initial?: TopicView; close: () => void }) {
  const { topics, videos, reload } = useLibrary()
  const [category, setCategory] = useState(initial?.category || '编程与源码学习')
  const [name, setName] = useState(initial?.name || '')
  const [summary, setSummary] = useState(initial?.summary || '')
  const [order, setOrder] = useState(String(initial?.order ?? 999))
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const dialog = useDialog(busy, close)
  const categories = [...new Set([...topics.map(t => t.category), ...videos.map(v => v.category)].filter(Boolean))]

  async function submit(e: React.FormEvent) {
    e.preventDefault()
    if (busy) return
    const cleanCat = category.trim()
    const cleanName = name.trim()
    const cleanSummary = summary.trim()
    const numOrder = Number(order)
    if (!cleanCat || !cleanName) { setError('请填写分类与主题名称。'); return }
    if (!Number.isInteger(numOrder) || numOrder < 1 || numOrder > 999) {
      setError('排序权重需为 1 至 999 的整数。'); return
    }
    setBusy(true); setError('')
    try {
      let saved: TopicView
      if (initial && !initial.ephemeral) {
        saved = await updateTopic(initial.slug, {
          category: cleanCat,
          name: cleanName,
          summary: cleanSummary,
          order: numOrder,
        })
      } else {
        saved = await createTopic({
          category: cleanCat,
          name: cleanName,
          summary: cleanSummary,
          order: numOrder,
        })
      }
      await reload()
      close()
      if (!initial) location.hash = topicLink(saved)
    } catch (err) {
      setError((err as Error).message)
      setBusy(false)
    }
  }

  return <dialog {...dialog} className="intro-sheet editor" aria-labelledby="topic-modal-title">
    <form className="sheet-inner" onSubmit={submit}>
      <div className="sheet-bar">
        <h2 id="topic-modal-title">{initial ? '编辑主题' : '新建学习主题'}</h2>
        <button type="button" className="icon" aria-label="取消" disabled={busy} onClick={close}><X size={18} /></button>
      </div>
      <div className="sheet-body">
        <div className="form-row">
          <label>分类
            <input required maxLength={200} list="topic-categories" value={category} onChange={e => setCategory(e.target.value)} />
          </label>
          <label>排序权重
            <input type="number" required min={1} max={999} value={order} onChange={e => setOrder(e.target.value)} />
          </label>
        </div>
        <datalist id="topic-categories">{categories.map(c => <option key={c} value={c} />)}</datalist>
        <label>主题名称
          <input required maxLength={200} value={name} onChange={e => setName(e.target.value)}
            placeholder="例如 存储引擎与持久化" />
        </label>
        {initial && !initial.ephemeral &&
          <small id="rename-hint">改名将同步更新该主题下的所有视频元数据与索引，原文件和笔记不变。</small>}
        <label>主题简介
          <textarea rows={4} maxLength={4000} value={summary} onChange={e => setSummary(e.target.value)}
            placeholder="这个主题解决什么问题，建议从哪里开始？" />
        </label>
      </div>
      {error && <p role="alert">{error}</p>}
      <div className="sheet-end">
        <button type="button" className="secondary" disabled={busy} onClick={close}>取消</button>
        <button type="submit" className="primary" disabled={busy}>{busy ? '保存中…' : '保存'}</button>
      </div>
    </form>
  </dialog>
}

function VersionModal({ mode, video, close }: { mode: 'version' | 'undo'; video: VideoSummary; close: () => void }) {
  const { videos, reload } = useLibrary()
  const [query, setQuery] = useState('')
  const [target, setTarget] = useState('')
  const [change, setChange] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const dialog = useDialog(busy, close)

  const candidates = useMemo(() => {
    const term = query.trim().toLowerCase()
    return videos.filter(v =>
      v.id !== video.id && !isHistorical(v) && v.available && !v.previousId && !v.nextId &&
      (!term || (v.title + ' ' + v.topic).toLowerCase().includes(term)),
    )
  }, [videos, video.id, query])

  async function submit(e: React.FormEvent) {
    e.preventDefault()
    if (busy) return
    setBusy(true); setError('')
    try {
      if (mode === 'undo') {
        await undoVersion(video.previousId, video.id)
      } else {
        if (!target) { setError('请选择新版视频。'); setBusy(false); return }
        await linkVersion(video.id, target, change.trim())
      }
      await reload()
      close()
      if (mode === 'version' && target) location.hash = '#/watch/' + target
    } catch (err) {
      setError((err as Error).message)
      setBusy(false)
    }
  }

  return <dialog {...dialog} className="intro-sheet editor" aria-labelledby="version-modal-title">
    <form className="sheet-inner" onSubmit={submit}>
      <div className="sheet-bar">
        <h2 id="version-modal-title">{mode === 'undo' ? '撤销版本关联' : '关联新版视频'}</h2>
        <button type="button" className="icon" aria-label="取消" disabled={busy} onClick={close}><X size={18} /></button>
      </div>
      <div className="sheet-body">
        <p className="edit-subject">{video.title} · {clock(video.duration)}</p>
        {mode === 'undo' ? (
          <p>撤销后两部视频将重新独立显示，自动迁移的记录会按快照还原，两个视频文件均不删除。</p>
        ) : (
          <>
            <p>选择库内已导入的新版本视频。旧版自动归档到「历史版本」，进度、收藏与笔记按同名锚点安全迁移。</p>
            <Find value={query} onChange={setQuery} hint="从视频库查找新版视频" />
            <div className="picker">
              {candidates.map(item => <label key={item.id}>
                <input type="radio" name="next-video" checked={target === item.id} onChange={() => setTarget(item.id)} />
                <span>{item.title}<small>{item.topic} · {clock(item.duration)}</small></span>
              </label>)}
              {!candidates.length && <small>暂无可关联的新视频，请先导入新版本视频。</small>}
            </div>
            <label>更新说明
              <textarea rows={2} maxLength={4000} value={change} onChange={e => setChange(e.target.value)}
                placeholder="记录新版本变化与建议重看的内容" />
            </label>
          </>
        )}
      </div>
      {error && <p role="alert">{error}</p>}
      <div className="sheet-end">
        <button type="button" className="secondary" disabled={busy} onClick={close}>取消</button>
        <button type="submit" className="primary" disabled={busy || (mode === 'version' && !target)}>
          {busy ? '处理中…' : mode === 'undo' ? '确认撤销' : '设为新版'}
        </button>
      </div>
    </form>
  </dialog>
}

type MovedPayload = { category: string; name: string; slug?: string }

export function notifyMoved(payload: MovedPayload) {
  window.dispatchEvent(new CustomEvent<MovedPayload>('vedio:moved', { detail: payload }))
}

function MoveNotice() {
  const [last, setLast] = useState<MovedPayload>()
  useEffect(() => {
    const clear = () => setLast(undefined)
    const receive = (event: Event) => setLast((event as CustomEvent<MovedPayload>).detail)
    window.addEventListener('vedio:moved', receive)
    window.addEventListener('hashchange', clear)
    return () => {
      window.removeEventListener('vedio:moved', receive)
      window.removeEventListener('hashchange', clear)
    }
  }, [])
  useEffect(() => {
    if (!last) return
    const timer = setTimeout(() => setLast(undefined), 5000)
    return () => clearTimeout(timer)
  }, [last])
  if (!last) return null
  return <div className="move-notice" role="status">
    <Check size={16} /><span>已移到「{last.name}」</span>
    <a href={topicLink({ category: last.category, topic: last.name, slug: last.slug })} onClick={() => setLast(undefined)}>
      查看主题<ArrowUpRight size={14} />
    </a>
    <button type="button" aria-label="关闭提示" onClick={() => setLast(undefined)}><X size={15} /></button>
  </div>
}
