import { memo, useEffect, useMemo, useRef, useState } from 'react'
import {
  ArrowLeft, ArrowUpDown, ArrowUpRight, BookOpen, Captions, ChevronDown, Clock3, Code2,
  FileText, Grid2X2, Layers3, List, ListTree, ListVideo, NotebookPen, Play, RotateCcw,
  Route, Search, Sparkle, Tag, X,
} from 'lucide-react'
import { search } from './api'
import type { SaveState, SearchHit, SearchKind, VideoKind, VideoSummary } from './api'
import {
  clock, completion, dateText, isHistorical, knowledgeLink, searchLink, shelfLink, topicLink, videoLink,
} from './format.ts'
import type { Route as ParsedRoute } from './format.ts'
import { useLibrary, VideoMenu } from './QuickOrganize'
import { Empty, Favorite, illustrated, KindBadge, Loading, RoleBadge, Thumbnail, usePreference } from './ui'

function Hero({ video, save }: { video: VideoSummary; save: SaveState }) {
  const { findTopic } = useLibrary()
  const progress = completion(video)
  const resume = progress > 0 && progress < 100
  const link = videoLink(video.id)
  const topicObj = findTopic(video.category, video.topic)
  return <section className="hero" aria-label={resume ? '继续观看' : '最新收录'}>
    <div className="intro">
      <div className="kicker">
        {resume ? <RotateCcw size={14} /> : <Sparkle fill="currentColor" size={14} />}
        {resume ? '继续观看' : '最新收录'}<i />
        <a href={topicObj ? topicLink(topicObj) : topicLink({ category: video.category, topic: video.topic })}>
          {video.topic || video.category}
        </a>
      </div>
      <h1><a href={link} title={video.title}>{video.title}</a></h1>
      {video.summary && <p className="hero-goal">{video.summary}</p>}
      <div className="meta">
        <span><Clock3 size={14} />{clock(video.duration)}</span>
        {!!video.version && <span>v{video.version}</span>}
        {!!video.anchorCount && <span><ListVideo size={15} />{video.anchorCount} 锚点</span>}
        {!!video.cueCount && <span><Captions size={15} />字幕</span>}
        {!!video.sourceCount && <span><Code2 size={15} />源码</span>}
        {video.hasGuide && <span><BookOpen size={15} />讲解</span>}
      </div>
      <div className="actions">
        <a className="primary" href={link}>
          <Play size={14} fill="currentColor" />
          {resume ? '从 ' + clock(video.progress) + ' 继续' : '立即播放'}
        </a>
        <Favorite video={video} save={save} />
        <VideoMenu video={video} />
      </div>
    </div>
    <a href={link} aria-label={'播放 ' + video.title} className="hero-art"><Thumbnail video={video} hero /></a>
  </section>
}

function Shortcuts() {
  const { topics, videos } = useLibrary()
  const richTopics = topics.filter(t => t.videoCount > 0 && (t.stages?.length || t.architecture?.nodes?.length))
  const hasAnnotated = videos.some(v => !isHistorical(v) && v.available && (v.anchorCount > 0 || v.kind === 'course'))
  if (!richTopics.length && !hasAnnotated) return null
  return <div className="shortcuts">
    <span><Route size={16} />推荐路线</span>
    {richTopics.map(t => (
      <a key={t.slug} href={topicLink(t)}>{t.name}<ArrowUpRight size={14} /></a>
    ))}
    {hasAnnotated && <a href={knowledgeLink()}><ListTree size={15} />按知识点回看</a>}
  </div>
}

const Card = memo(function Card({ video: v, save, recent }: { video: VideoSummary; save: SaveState; recent: boolean }) {
  const { findTopic } = useLibrary()
  const pct = completion(v)
  const topicObj = findTopic(v.category, v.topic)
  return <article className="tile">
    <a href={videoLink(v.id)} aria-label={'播放 ' + v.title} title={v.title}>
      <Thumbnail video={v} />
    </a>
    <div className="tile-copy">
      <div className="tile-heading">
        <h3><a href={videoLink(v.id)} title={v.title}>{v.title}</a></h3>
        <VideoMenu video={v} />
      </div>
      {v.summary && <p className="intro-excerpt">{v.summary}</p>}
      <div className="meta">
        <KindBadge kind={v.kind} />
        <a className="topic-jump" title={'进入主题 ' + v.topic}
          href={topicObj ? topicLink(topicObj) : topicLink({ category: v.category, topic: v.topic })}>
          {v.topic || v.category}
        </a>
        {illustrated(v) && <span>{clock(v.duration)}</span>}
        <RoleBadge role={v.role} />
        {!!v.version && <span>v{v.version}</span>}
        {recent ? <span>{pct}% · {dateText(v.lastPlayed)}</span> : <>
          {!!v.anchorCount && <span>{v.anchorCount} 锚点</span>}
          {!!v.cueCount && <span title="含字幕"><Captions size={15} aria-label="含字幕" /></span>}
          {!!v.sourceCount && <span title="含源码定位"><Code2 size={15} aria-label="含源码定位" /></span>}
          {v.hasGuide && <span title="含文本讲解"><BookOpen size={14} aria-label="含文本讲解" /></span>}
        </>}
      </div>
    </div>
    <Favorite video={v} save={save} />
  </article>
})

function Shelf({ sorted, save, recent, mode }: { sorted: VideoSummary[]; save: SaveState; recent: boolean; mode: string }) {
  const step = 12
  const [limit, setLimit] = useState(step)
  const more = useRef<HTMLButtonElement>(null)
  useEffect(() => {
    if (!more.current || !window.IntersectionObserver) return
    const observer = new IntersectionObserver(entries => {
      if (entries.some(item => item.isIntersecting)) {
        observer.disconnect()
        setLimit(n => n + step)
      }
    }, { rootMargin: '0px 0px 180px 0px' })
    observer.observe(more.current)
    return () => observer.disconnect()
  }, [limit, sorted.length])

  return <>
    <div className={mode === 'list' ? 'list' : 'grid'}>
      {sorted.slice(0, limit).map(v => <Card key={v.id} video={v} save={save} recent={recent} />)}
    </div>
    {limit < sorted.length && <button className="secondary load-more" ref={more} onClick={() => setLimit(n => n + step)}>
      加载更多<ChevronDown size={15} />
    </button>}
  </>
}

const byDate = (a: VideoSummary, b: VideoSummary) => Date.parse(b.created) - Date.parse(a.created)
const byRecent = (a: VideoSummary, b: VideoSummary) => Date.parse(b.lastPlayed) - Date.parse(a.lastPlayed)
const sorts = {
  '源码课优先': (a: VideoSummary, b: VideoSummary) =>
    Number(b.sourceCount > 0 || b.kind === 'course') - Number(a.sourceCount > 0 || a.kind === 'course') || byDate(a, b),
  '最新收录': byDate,
  '最早收录': (a: VideoSummary, b: VideoSummary) => byDate(b, a),
  '时长从长到短': (a: VideoSummary, b: VideoSummary) => b.duration - a.duration,
  '标题顺序': (a: VideoSummary, b: VideoSummary) => a.title.localeCompare(b.title, 'zh-CN'),
}

const kindTabs: { key: VideoKind | ''; label: string }[] = [
  { key: '', label: '全部视频' },
  { key: 'course', label: '学习视频' },
  { key: 'raw', label: '原始与私人视频' },
]

export function Catalog({ videos, route, save }: { videos: VideoSummary[]; route: ParsedRoute; save: SaveState }) {
  const { shelf, category, tag, kind } = route
  const [preference, setSort] = usePreference('sort', '源码课优先')
  const [mode, setMode] = usePreference('view', 'grid')
  const recent = shelf === '/recent'
  const favorites = shelf === '/favorites'
  const history = shelf === '/history'

  const pool = useMemo(() =>
    videos.filter(v => recent ? v.lastPlayed : favorites ? v.favorite : history ? isHistorical(v) : !isHistorical(v)),
    [videos, recent, favorites, history],
  )

  const byKind = useMemo(() => pool.filter(v => !kind || v.kind === kind), [pool, kind])
  const categories = useMemo(() =>
    [...new Set(byKind.map(v => v.category).filter(Boolean))]
      .sort((a, b) => byKind.filter(v => v.category === b).length - byKind.filter(v => v.category === a).length),
    [byKind],
  )
  const inCategory = useMemo(() => byKind.filter(v => !category || v.category === category), [byKind, category])
  const tags = useMemo(() => [...new Set(inCategory.flatMap(v => v.tags).filter(Boolean))].sort((a, b) => a.localeCompare(b, 'zh-CN')), [inCategory])
  const hasSource = inCategory.some(v => v.sourceCount > 0 || v.kind === 'course')
  const sortOptions = Object.keys(sorts).filter(name => hasSource || name !== '源码课优先')
  const sort = (sortOptions.includes(preference) ? preference : '最新收录') as keyof typeof sorts

  const sorted = useMemo(
    () => inCategory.filter(v => !tag || v.tags.includes(tag)).sort(recent ? byRecent : sorts[sort]),
    [inCategory, tag, recent, sort],
  )

  const title = history ? '历史版本' : recent ? '最近观看' : favorites ? '我的收藏'
    : category || (kind === 'course' ? '学习视频' : kind === 'raw' ? '原始与私人视频' : '视频库')

  const latest = pool.filter(v => v.available).sort(byDate)[0]
  const unfinished = pool.filter(v => v.available && v.lastPlayed && completion(v) > 0 && completion(v) < 100).sort(byRecent)[0]
  const hero = shelf === '/' && !category && !tag && !kind && (unfinished || latest)

  const courseCount = pool.filter(v => v.kind === 'course').length
  const rawCount = pool.filter(v => v.kind === 'raw').length

  return <>
    {hero && <><Hero video={hero} save={save} /><Shortcuts /></>}
    {shelf === '/' && <div className="kind-switcher" role="group" aria-label="按视频类型筛选">
      {kindTabs.map(tab => {
        const count = tab.key === '' ? pool.length : tab.key === 'course' ? courseCount : rawCount
        return <a key={tab.key || 'all'} href={shelfLink('/', { kind: tab.key })}
          className={kind === tab.key ? 'on' : ''} aria-current={kind === tab.key ? 'page' : undefined}>
          {tab.label}<small>{count}</small>
        </a>
      })}
    </div>}

    <div className="section-heading library-heading">
      <h2>{title}<small>{sorted.length} 部</small></h2>
      <div className="selectors">
        {(!!tags.length || tag) && <label className="select-wrap"><Tag size={14} />
          <select value={tag} aria-label="标签" onChange={e => {
            location.hash = shelfLink(shelf, { category, kind, tag: e.target.value })
          }}>
            <option value="">所有标签</option>
            {tags.map(item => <option key={item}>{item}</option>)}
          </select><ChevronDown size={13} />
        </label>}
        {!recent && <label className="select-wrap"><ArrowUpDown size={15} />
          <select value={sort} aria-label="排序" onChange={e => setSort(e.target.value)}>
            {sortOptions.map(name => <option key={name}>{name}</option>)}
          </select><ChevronDown size={13} />
        </label>}
      </div>
      <div className="view" aria-label="布局">
        <button aria-label="网格视图" aria-pressed={mode !== 'list'} title="网格视图" onClick={() => setMode('grid')}><Grid2X2 size={16} /></button>
        <button aria-label="列表视图" aria-pressed={mode === 'list'} title="列表视图" onClick={() => setMode('list')}><List size={17} /></button>
      </div>
    </div>

    {(categories.length > 1 || category) && <div className={'filters' + (shelf === '/' ? ' categories' : '')} aria-label="一级分类">
      {['', ...categories].map(item => (
        <a key={item} className={'chip' + (item === category ? ' selected' : '')}
          aria-current={item === category || undefined}
          href={shelfLink(shelf, { category: item, kind })}>{item || '全部'}</a>
      ))}
    </div>}

    {tag && <div className="filters applied">
      <a className="chip selected" href={shelfLink(shelf, { category, kind })}>#{tag}<X size={13} /></a>
    </div>}

    <Shelf key={shelfLink(shelf, { category, tag, kind })} sorted={sorted} save={save} recent={recent} mode={mode} />

    {!sorted.length && <Empty>
      {category || tag || kind ? '当前筛选条件下没有视频。'
        : history ? '更新视频版本后，旧版本会自动归档在这里。'
        : recent ? '看过的视频会出现在这里。'
        : favorites ? '点视频卡片上的爱心，就能在这里找到收藏。'
        : '视频库为空，可点击右上角「导入视频」或在管理页重新扫描。'}
      {' '}<a className="link" href={videos.length ? '#/' : '#/manage'}>{videos.length ? '查看全部' : '管理视频'}</a>
    </Empty>}
  </>
}

const searchKindMeta: Record<SearchKind, { label: string; Icon: typeof BookOpen; panel?: 'anchor' | 'subtitle' | 'source' | 'guide' }> = {
  video: { label: '视频', Icon: FileText },
  anchor: { label: '锚点', Icon: ListVideo, panel: 'anchor' },
  guide: { label: '讲解', Icon: BookOpen, panel: 'guide' },
  note: { label: '笔记', Icon: NotebookPen },
  subtitle: { label: '字幕', Icon: Captions, panel: 'subtitle' },
  source: { label: '源码', Icon: Code2, panel: 'source' },
}

function Match({ term, text }: { term: string; text: string }) {
  const index = text.toLowerCase().indexOf(term.toLowerCase())
  if (index < 0) return <>{text}</>
  const from = Math.max(index - 70, 0)
  return <>{from > 0 && '…'}{text.slice(from, index)}<mark>{text.slice(index, index + term.length)}</mark>{text.slice(index + term.length)}</>
}

export function SearchResults({ videos, term, initialKind }: { videos: VideoSummary[]; term: string; initialKind: string }) {
  const [hits, setHits] = useState<SearchHit[]>()
  const [error, setError] = useState('')
  const [filter, setFilter] = useState<SearchKind | ''>(
    initialKind && Object.hasOwn(searchKindMeta, initialKind) ? (initialKind as SearchKind) : '',
  )
  const [attempt, setAttempt] = useState(0)
  const [limit, setLimit] = useState(40)
  const map = useMemo(() => new Map(videos.map(v => [v.id, v])), [videos])

  useEffect(() => {
    if (!term) return
    let active = true
    setError('')
    setHits(undefined)
    search(term, { limit: 400, includeHistory: true })
      .then(list => { if (active) setHits(list) })
      .catch(e => { if (active) setError((e as Error).message) })
    return () => { active = false }
  }, [term, attempt])

  if (!term) return <Empty>请在顶部输入关键词并按回车。</Empty>
  if (error) return <Empty error retry={() => setAttempt(n => n + 1)}>{error}</Empty>
  if (!hits) return <Loading />

  const results = hits.filter(h => !filter || h.kind === filter)

  return <>
    <a className="back" href="#/"><ArrowLeft size={16} />视频库</a>
    <div className="section-heading">
      <h2 className="result-title"><Search size={21} />{term}<small>{results.length} 条结果</small></h2>
    </div>
    <div className="filters" role="group" aria-label="按结果类型筛选">
      <button className={'chip' + (filter === '' ? ' selected' : '')}
        onClick={() => { setFilter(''); setLimit(40) }}>全部 {hits.length}</button>
      {(Object.keys(searchKindMeta) as SearchKind[]).map(k => {
        const n = hits.filter(h => h.kind === k).length
        return <button key={k} className={'chip' + (filter === k ? ' selected' : '')}
          onClick={() => { setFilter(k); setLimit(40); history.replaceState(history.state, '', searchLink(term, k)) }}>
          {searchKindMeta[k].label} {n}
        </button>
      })}
    </div>

    <div className="results">
      {results.slice(0, limit).map((h, idx) => {
        const v = map.get(h.id)
        const meta = searchKindMeta[h.kind]
        const KindIcon = meta.Icon
        const href = videoLink(h.id, h.start > 0 ? h.start : undefined, meta.panel)
        return <a className="hit" key={`${h.id}-${h.kind}-${h.start}-${idx}`} href={href}>
          {v ? <Thumbnail video={v} /> : <div className="thumbnail"><div className="placeholder"><Layers3 size={24} /></div></div>}
          <div className="hit-body">
            <div className="meta">
              <span><KindIcon size={15} />{meta.label}</span>
              <span>{h.topic || h.category}</span>
              {h.archived && <span>历史版本</span>}
            </div>
            <h3>{h.videoTitle || v?.title || h.id}</h3>
            {(h.text || h.snippet) && <p><Match term={term} text={h.snippet || h.text} /></p>}
          </div>
          <span className="play-at">
            <Play size={13} fill="currentColor" />{h.start > 0 ? clock(h.start) : '打开'}
          </span>
        </a>
      })}
    </div>

    {results.length > limit && <button className="secondary load-more" onClick={() => setLimit(n => n + 40)}>加载更多</button>}
    {!results.length && <Empty>未匹配到内容，可以换一个关键词或切换分类。</Empty>}
  </>
}
