import { lazy, Suspense, useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { createRoot } from 'react-dom/client'
import {
  Archive, CodeXml, Film, Folder, Folders, Heart, History, Layers3, LibraryBig,
  Monitor, Moon, NotebookPen, PanelLeft, PencilLine, Plus, Search, SlidersHorizontal, Sun, X,
} from 'lucide-react'
import { listTopics, listVideos, patchState } from './api'
import type { SaveState, TopicView, VideoSummary } from './api'
import { Catalog, SearchResults } from './Catalog'
import { bytes, groupKey, isHistorical, parseRoute, searchLink, shelfLink, topicLink } from './format.ts'
import type { Route } from './format.ts'
import { LibraryProvider, useLibrary } from './QuickOrganize'
import { Notebook, Topics } from './Topics'
import { Empty, Loading, usePreference } from './ui'
import './styles.css'
import './study.css'
import './titlebar.css'

const Player = lazy(() => import('./Player').then(m => ({ default: m.Player })))
const Manage = lazy(() => import('./Manage').then(m => ({ default: m.Manage })))

const tabs = [
  { key: '/', label: '视频库', Icon: LibraryBig },
  { key: '/topics', label: '学习主题', Icon: Layers3 },
  { key: '/notes', label: '学习笔记', Icon: NotebookPen },
  { key: '/recent', label: '最近观看', Icon: History },
  { key: '/favorites', label: '我的收藏', Icon: Heart },
  { key: '/history', label: '历史版本', Icon: Archive },
  { key: '/manage', label: '管理', Icon: SlidersHorizontal },
]

function appearanceIcon(mode: string) {
  return mode === 'dark' ? Moon : mode === 'light' ? Sun : Monitor
}

function Appearance() {
  const [theme, setTheme] = usePreference('appearance', 'auto')
  const Icon = appearanceIcon(theme)
  const [current, next, name] = theme === 'light' ? ['浅色', 'dark', '深色']
    : theme === 'dark' ? ['深色', 'auto', '跟随系统'] : ['跟随系统', 'light', '浅色']
  const title = '外观 · ' + current + '，切换为' + name
  return <button className="tool" title={title} aria-label={title} onClick={() => {
    applyTheme(next)
    setTheme(next)
  }}><Icon size={18} /></button>
}

function Brand() {
  return <a href="#/" className="brand" aria-label="Vedio 视频库">
    <img src="/vedio.svg" width="36" height="36" alt="" /><span>Vedio</span>
  </a>
}

function Navigation({ route }: { route: Route }) {
  return <nav aria-label="主导航">
    {tabs.map(({ key, label, Icon }) => {
      const active = !route.video && route.shelf === key &&
        (key !== '/' || (!route.category && !route.kind && !route.tag)) &&
        (key !== '/topics' || (!route.slug && !route.topic))
      return <a key={key} href={'#' + key} title={label} aria-label={label} aria-current={active ? 'page' : undefined}>
        <Icon size={17} /><span>{label}</span>
      </a>
    })}
  </nav>
}

const programming = '编程与源码学习'

function Sidebar({ route }: { route: Route }) {
  const { videos, topics, open } = useLibrary()
  const activeVideos = videos.filter(v => !isHistorical(v))
  const codeTopics = topics.filter(t => t.category === programming)
  const counts = new Map<string, number>()
  let size = 0, duration = 0
  for (const v of videos) {
    if (!isHistorical(v)) counts.set(v.category, (counts.get(v.category) || 0) + 1)
    size += v.size
    duration += v.duration
  }
  const others = [...counts.entries()].filter(([name]) => name !== programming)

  const isTopicCurrent = (t: TopicView) =>
    !route.video && route.shelf === '/topics' &&
    ((route.slug && route.slug === t.slug) ||
      (!route.slug && route.topic === t.name && (!route.category || route.category === t.category)))

  return <aside className="sidebar">
    <Brand />
    <Navigation route={route} />
    {!!codeTopics.length && <nav className="collections" aria-label="编程主题">
      <a className="collection-title" href={shelfLink('/', { category: programming })} aria-label={programming}
        aria-current={route.shelf === '/' && route.category === programming ? 'page' : undefined}>
        <CodeXml size={16} /><span>{programming}</span><small>{counts.get(programming) || 0}</small>
      </a>
      {codeTopics.map((t, i) => <div className="topic-row" key={t.slug || groupKey(t.category, t.name)}>
        <a href={topicLink(t)} aria-label={t.name} title={t.name}
          aria-current={isTopicCurrent(t) ? 'page' : undefined}>
          <span className="topic-number" aria-hidden="true">{String(i + 1).padStart(2, '0')}</span>
          <span className="topic-name">{t.name}</span>
          <small>{t.videoCount}</small>
        </a>
        <button type="button" title="编辑主题" aria-label={'编辑主题 ' + t.name} onClick={() => open({ type: 'topic', topic: t })}>
          <PencilLine size={14} />
        </button>
      </div>)}
    </nav>}
    {!!others.length && <nav className="other-collections" aria-label="其它分类">
      {others.map(([item, count]) => {
        const Icon = item === '其它视频' ? Film : Folder
        return <a key={item} href={shelfLink('/', { category: item })} aria-label={item}
          aria-current={route.shelf === '/' && route.category === item ? 'page' : undefined}>
          <Icon size={16} /><span>{item}</span><small>{count}</small>
        </a>
      })}
    </nav>}
    {!!videos.length && <div className="storage">
      <a href="#/manage" title="查看存储与扫描状态">
        <Folders size={17} /><span>本地视频库</span><small>{bytes(size)}</small>
      </a>
      <p>{activeVideos.length} 部视频 · {Math.floor(duration / 3600)} 小时 {Math.floor(duration / 60 % 60)} 分</p>
    </div>}
  </aside>
}

function Header({ route, compact, toggle }: { route: Route; compact: boolean; toggle: () => void }) {
  const field = useRef<HTMLInputElement>(null)
  const [q, setQ] = useState(route.query)
  const desktop = window.vedioDesktop
  useEffect(() => setQ(route.query), [route])
  useEffect(() => {
    const shortcut = (event: KeyboardEvent) => {
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'k') {
        event.preventDefault()
        field.current?.focus()
        field.current?.select()
      }
    }
    window.addEventListener('keydown', shortcut)
    return () => window.removeEventListener('keydown', shortcut)
  }, [])
  const toggleTitle = compact ? '显示侧栏' : '隐藏侧栏'
  return <header className="top" data-tauri-drag-region="deep">
    <div className="wrap top-inner">
      <Brand />
      {!route.video && <button className="tool side-toggle" title={toggleTitle} aria-label={toggleTitle} onClick={toggle}>
        <PanelLeft size={18} />
      </button>}
      <Navigation route={route} />
      <form role="search" data-tauri-drag-region="false" onSubmit={event => {
        event.preventDefault()
        location.hash = q.trim() ? searchLink(q.trim()) : '#/'
        field.current?.blur()
      }}>
        <button type="submit" aria-label="搜索"><Search size={17} /></button>
        <input maxLength={256} ref={field} value={q} placeholder="搜索视频、锚点、讲解、笔记、字幕或源码"
          aria-label="搜索视频、锚点、讲解、笔记、字幕或源码"
          onChange={e => setQ(e.target.value)} onKeyDown={e => { if (e.key === 'Escape') field.current?.blur() }} />
        {q ? <button type="button" aria-label="清空" onClick={() => {
          setQ('')
          if (route.shelf === '/search') location.hash = '#/'
          field.current?.focus()
        }}><X size={16} /></button> : <kbd>⌘ K</kbd>}
      </form>
      <div className="toolbar-end">
        <Appearance />
        {desktop && !route.video && <button className="primary import" title="导入视频或课程包" aria-label="导入视频"
          onClick={() => void desktop.choose()}>
          <Plus size={16} /><span>导入视频</span>
        </button>}
      </div>
    </div>
  </header>
}

function App() {
  const [route, setRoute] = useState(() => parseRoute(location.hash))
  const [rawVideos, setRawVideos] = useState<VideoSummary[]>()
  const [topics, setTopics] = useState<TopicView[]>([])
  const [error, setError] = useState('')
  const [issue, setIssue] = useState('')
  const [sidebar, setSidebar] = usePreference('sidebar', 'open')
  const [revision, setRevision] = useState(0)
  const requests = useRef(new Map<string, Promise<void>>())
  const generation = useRef(0)

  const reload = useCallback(async () => {
    setError('')
    const task = ++generation.current
    try {
      if (requests.current.size) await Promise.allSettled([...requests.current.values()])
      const [list, topicList] = await Promise.all([listVideos(true), listTopics()])
      if (generation.current === task) {
        setTopics(topicList)
        setRawVideos(list)
      }
    } catch (e) {
      if (generation.current === task) setError((e as Error).message)
    }
  }, [])

  useEffect(() => {
    void reload()
    const navigate = () => { setRoute(parseRoute(location.hash)); window.scrollTo(0, 0) }
    const refresh = () => { setRevision(v => v + 1); void reload() }
    const refreshWhenVisible = () => {
      if (document.visibilityState === 'visible' && !location.hash.startsWith('#/watch/')) refresh()
    }
    window.addEventListener('hashchange', navigate)
    window.addEventListener('vedio:reload', refresh)
    document.addEventListener('visibilitychange', refreshWhenVisible)
    return () => {
      window.removeEventListener('hashchange', navigate)
      window.removeEventListener('vedio:reload', refresh)
      document.removeEventListener('visibilitychange', refreshWhenVisible)
    }
  }, [reload])

  const videos = useMemo(() => {
    if (!rawVideos) return undefined
    const orders = new Map(topics.map(t => [groupKey(t.category, t.name), t.order]))
    return rawVideos.map(v => ({ ...v, topicOrder: orders.get(groupKey(v.category, v.topic)) }))
  }, [rawVideos, topics])

  const patch = useCallback<SaveState>((id, change) => {
    const running = requests.current.get(id)
    const commit = async () => {
      try {
        const updated = await patchState(id, change)
        setRawVideos(old => old?.map(v => v.id === id ? { ...v, ...updated } : v))
        setIssue('')
      } catch (e) {
        setIssue('保存未成功。' + (e as Error).message)
        throw e
      }
    }
    const next = running ? running.then(commit, commit) : commit()
    requests.current.set(id, next)
    const remove = () => { if (requests.current.get(id) === next) requests.current.delete(id) }
    next.then(remove, remove)
    return next
  }, [])

  const current = videos?.find(v => v.id === route.video)
  useEffect(() => {
    document.title = (current?.title ?? (route.shelf === '/search' ? '搜索结果' :
      tabs.find(t => t.key === route.shelf)?.label || '本地学习影库')) + ' · Vedio'
  }, [route, current?.title])

  const compact = sidebar === 'closed'
  return <div className={route.video ? 'watch-page' : compact ? 'compact' : 'with-sidebar'}>
    <LibraryProvider videos={videos ?? []} topics={topics} reload={reload}>
      {!route.video && !compact && <Sidebar route={route} />}
      <Header route={route} compact={compact} toggle={() => setSidebar(compact ? 'open' : 'closed')} />
      {issue && <div role="alert" className="toast">
        {issue}<button className="icon" aria-label="关闭提示" onClick={() => setIssue('')}><X size={16} /></button>
      </div>}
      <main className="wrap">
        <Suspense fallback={<Loading />}>
          {error ? <Empty error retry={reload}>{error}</Empty> :
            !videos ? <Loading /> :
            route.video ? current
              ? <Player key={current.id} video={current} time={route.time} panel={route.panel} save={patch} onMutated={reload} />
              : <Empty error retry={reload}>找不到这部视频，请检查地址或重新扫描视频库。<a className="link" href="#/">返回视频库</a></Empty> :
            route.shelf === '/topics' ? <Topics route={route} save={patch} /> :
            route.shelf === '/notes' ? <Notebook /> :
            route.shelf === '/manage' ? <Manage reload={reload} revision={revision} /> :
            route.shelf === '/search' ? <SearchResults key={route.query} videos={videos} term={route.query} initialKind={route.searchKind} /> :
            <Catalog route={route} videos={videos} save={patch} />}
        </Suspense>
      </main>
    </LibraryProvider>
  </div>
}

const system = window.matchMedia?.('(prefers-color-scheme: dark)')
if (window.vedioDesktop?.titlebar === 'overlay') document.documentElement.dataset.titlebar = 'overlay'
let preference = 'auto'
function applyTheme(value: string) {
  preference = value
  document.documentElement.dataset.theme = value === 'auto' ? (system?.matches ? 'dark' : 'light') : value
}
try { applyTheme(localStorage.getItem('vedio.appearance') ?? 'auto') } catch { applyTheme('auto') }
system?.addEventListener('change', () => { if (preference === 'auto') applyTheme('auto') })
createRoot(document.getElementById('root')!).render(<App />)
