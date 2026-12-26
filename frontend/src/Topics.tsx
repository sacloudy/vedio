import { Fragment, useEffect, useId, useMemo, useRef, useState } from 'react'
import {
  ArrowLeft, ArrowRight, ArrowUpRight, BookOpenText, Check, ChevronRight, ClipboardCheck,
  ExternalLink, FolderOpen, Grid2X2, Layers3, List, ListTree, Network, PencilLine, Play, Plus, Route,
} from 'lucide-react'
import { getVideo } from './api'
import type { Architecture, Capstone, Reference, SaveState, TopicView, VideoDetail, VideoSummary } from './api'
import {
  clock, completion, groupKey, isHistorical, knowledgeLink, noteLines, topicLink, videoLink,
} from './format.ts'
import type { Route as ParsedRoute } from './format.ts'
import { Find, useLibrary, VideoMenu } from './QuickOrganize'
import { buildPathway, courseOrder, isInProgress, topicSummary } from './topicGuide.ts'
import { Empty, Favorite, KindBadge, Loading, RoleBadge, Thumbnail, usePreference } from './ui'

const matches = (term: string, ...parts: (string | undefined)[]) =>
  parts.join(' ').toLowerCase().includes(term)

function anchorPoint(
  a: { x: number; y: number; w?: number; h?: number },
  b: { x: number; y: number; w?: number; h?: number },
) {
  const aw = a.w ?? 156, ah = a.h ?? 54, bw = b.w ?? 156, bh = b.h ?? 54
  const acx = a.x + aw / 2, acy = a.y + ah / 2, bcx = b.x + bw / 2, bcy = b.y + bh / 2
  const dx = bcx - acx, dy = bcy - acy
  if (Math.abs(dx) * ah >= Math.abs(dy) * aw) {
    return { x1: dx >= 0 ? a.x + aw : a.x, y1: acy, x2: dx >= 0 ? b.x : b.x + bw, y2: bcy }
  }
  return { x1: acx, y1: dy >= 0 ? a.y + ah : a.y, x2: bcx, y2: dy >= 0 ? b.y : b.y + bh }
}

function ArchitectureMap({
  architecture, videos, activeVideoId, onSelectVideo,
}: {
  architecture: Architecture
  videos: VideoSummary[]
  activeVideoId?: string
  onSelectVideo?: (id: string) => void
}) {
  const arrowId = 'arch-arrow-' + useId().replace(/[^a-zA-Z0-9]/g, '')
  const [hovered, setHovered] = useState('')
  const byId = useMemo(() => new Map(videos.map(v => [v.id, v])), [videos])
  const nodesById = useMemo(() => new Map(architecture.nodes.map(n => [n.id, n])), [architecture.nodes])
  const width = architecture.width ?? 760
  const height = architecture.height ?? 240
  const focusVideo = activeVideoId ? byId.get(activeVideoId) : undefined
  const activeNodeIds = new Set(
    architecture.nodes
      .filter(n => (hovered ? n.id === hovered : !!activeVideoId && n.videos.includes(activeVideoId)))
      .map(n => n.id),
  )
  const pick = (nodeVideos: string[]) => {
    const valid = nodeVideos.filter(id => byId.has(id))
    if (!valid.length || !onSelectVideo) return
    const current = activeVideoId ? valid.indexOf(activeVideoId) : -1
    onSelectVideo(valid[(current + 1) % valid.length])
  }
  return <div className="topic-drawer arch-drawer">
    <div className="arch-head">
      <span>{architecture.caption || '点击任意组件可切换下方对应课程'}</span>
      {focusVideo && <small>当前高亮：<strong>{focusVideo.title}</strong></small>}
    </div>
    <svg className="arch-svg" viewBox={`0 0 ${width} ${height}`} role="img" aria-label="系统架构图">
      <defs>
        <marker id={arrowId} viewBox="0 0 10 10" refX="8.5" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
          <path d="M 1 1.5 L 9 5 L 1 8.5 z" fill="currentColor" />
        </marker>
      </defs>
      {architecture.edges.map((edge, i) => {
        const a = nodesById.get(edge.source), b = nodesById.get(edge.target)
        if (!a || !b) return null
        const { x1, y1, x2, y2 } = anchorPoint(a, b)
        const mx = (x1 + x2) / 2, my = (y1 + y2) / 2
        const hot = activeNodeIds.has(a.id) || activeNodeIds.has(b.id)
        const labelW = edge.label
          ? Math.max(32, Math.round(Array.from(edge.label).reduce((w, c) => w + (c.charCodeAt(0) < 128 ? 6.5 : 10.5), 0) + 10))
          : 0
        return <g key={i} className={'arch-edge' + (hot ? ' hot' : '')}>
          <line x1={x1} y1={y1} x2={x2} y2={y2} markerEnd={`url(#${arrowId})`} />
          {edge.label && <>
            <rect x={mx - labelW / 2} y={my - 10} width={labelW} height={20} rx={6} />
            <text x={mx} y={my + 4} textAnchor="middle">{edge.label}</text>
          </>}
        </g>
      })}
      {architecture.nodes.map(node => {
        const w = node.w ?? 156, h = node.h ?? 54
        const linked = node.videos.filter(id => byId.has(id))
        const active = activeNodeIds.has(node.id)
        const clickable = !!linked.length && !!onSelectVideo
        return <g key={node.id}
          className={'arch-node' + (active ? ' active' : '') + (clickable ? ' clickable' : '')}
          tabIndex={clickable ? 0 : undefined}
          role={clickable ? 'button' : undefined}
          aria-label={clickable ? `${node.label}，关联 ${linked.length} 部课程` : node.label}
          onMouseEnter={() => setHovered(node.id)}
          onMouseLeave={() => setHovered('')}
          onClick={() => pick(linked)}
          onKeyDown={e => { if (clickable && (e.key === 'Enter' || e.key === ' ')) { e.preventDefault(); pick(linked) } }}>
          <rect x={node.x} y={node.y} width={w} height={h} rx={11} />
          <text className="arch-label" x={node.x + w / 2} y={node.y + (node.role ? 23 : h / 2 + 5)} textAnchor="middle">{node.label}</text>
          {node.role && <text className="arch-role" x={node.x + w / 2} y={node.y + 42} textAnchor="middle">{node.role}</text>}
        </g>
      })}
    </svg>
  </div>
}

function CapstonePanel({ capstone, storageKey }: { capstone: Capstone; storageKey: string }) {
  const [checked, setChecked] = useState<number[]>(() => {
    try {
      const raw = JSON.parse(localStorage.getItem(storageKey) || '[]')
      return Array.isArray(raw) ? raw.filter(n => typeof n === 'number') : []
    } catch { return [] }
  })
  const toggle = (index: number) => {
    const next = checked.includes(index) ? checked.filter(i => i !== index) : [...checked, index]
    setChecked(next)
    try { localStorage.setItem(storageKey, JSON.stringify(next)) } catch { /* private webview */ }
  }
  return <div className="topic-drawer capstone-drawer">
    {!!capstone.checklist.length && <>
      <div className="capstone-head">
        <strong>学完后自检清单</strong>
        <small>已完成 {checked.filter(i => i < capstone.checklist.length).length} / {capstone.checklist.length}</small>
      </div>
      <div className="capstone-list">
        {capstone.checklist.map((item, i) => {
          const done = checked.includes(i)
          return <label key={i} className={'check-item' + (done ? ' done' : '')}>
            <input type="checkbox" checked={done} onChange={() => toggle(i)} />
            <span className="check-box" aria-hidden="true">{done && <Check size={12} />}</span>
            <span>{item}</span>
          </label>
        })}
      </div>
    </>}
    {capstone.scenario && <div className="capstone-case">
      <strong>综合实战题</strong>
      <p>{capstone.scenario}</p>
      {capstone.hint && <details>
        <summary>查看参考排查思路<ChevronRight size={14} /></summary>
        <p>{capstone.hint}</p>
      </details>}
    </div>}
  </div>
}

function ReferenceNotes({ references }: { references: Reference[] }) {
  return <div className="reading-notes">
    {references.map((ref, i) => <details key={i}>
      <summary><BookOpenText size={16} />{ref.title}<ChevronRight size={15} /></summary>
      <p>{ref.text}</p>
      {ref.url && /^https:\/\/[^/\s]/i.test(ref.url) &&
        <a className="link" href={ref.url} target="_blank" rel="noreferrer noopener">查看资料<ExternalLink size={13} /></a>}
    </details>)}
  </div>
}

function Pathway({
  topic, videos, activeVideoId, onSelectVideo,
}: {
  topic: TopicView
  videos: VideoSummary[]
  activeVideoId?: string
  onSelectVideo?: (id: string) => void
}) {
  const { steps, stages } = useMemo(() => buildPathway(videos, topic), [videos, topic])
  const defaultIndex = useMemo(() => {
    const resume = steps.findIndex(s => isInProgress(s.video))
    if (resume >= 0) return resume
    const unwatched = steps.findIndex(s => completion(s.video) < 100)
    return unwatched >= 0 ? unwatched : 0
  }, [steps])
  const [selectedIndex, setSelectedIndex] = useState(defaultIndex)
  useEffect(() => { setSelectedIndex(defaultIndex) }, [topic.slug, defaultIndex])

  const activeIdx = useMemo(() => {
    if (!steps.length) return 0
    const clamped = Math.min(selectedIndex, steps.length - 1)
    if (activeVideoId && steps[clamped]?.video.id !== activeVideoId) {
      const idx = steps.findIndex(s => s.video.id === activeVideoId)
      if (idx >= 0) return idx
    }
    return clamped
  }, [activeVideoId, steps, selectedIndex])

  useEffect(() => {
    if (!steps.length || !onSelectVideo || activeVideoId) return
    onSelectVideo(steps[Math.min(defaultIndex, steps.length - 1)].video.id)
  }, [topic.slug, steps, activeVideoId, defaultIndex, onSelectVideo])

  if (!steps.length) return null
  const current = steps[activeIdx]
  const resume = isInProgress(current.video)
  const select = (idx: number) => {
    setSelectedIndex(idx)
    if (steps[idx]) onSelectVideo?.(steps[idx].video.id)
  }

  return <section className="pathway" aria-label="推荐学习路径">
    <div className="pathway-head">
      <h3><Route size={17} />推荐学习路径</h3>
      <small>点击任意一课查看前后衔接与学习要点</small>
    </div>
    <div className={'pathway-stages' + (stages.length > 1 ? ' staged' : '') + (steps.length > 6 ? ' dense' : '')}>
      {stages.map((stage, si) => <div className="pathway-stage" key={stage.title || si}
        style={{ flexGrow: stage.steps.length }}>
        {stage.title && <div className="stage-label"><span>{stage.title}</span></div>}
        <div className="stage-steps" role="group" aria-label={stage.title || '学习步骤'}>
          {stage.steps.map((step, i) => {
            const idx = step.index - 1
            const stepPct = completion(step.video)
            const showPct = isInProgress(step.video)
            return <Fragment key={step.key}>
              <button type="button" className={'step-tab' + (stepPct === 100 ? ' done' : '')}
                aria-pressed={idx === activeIdx} onClick={() => select(idx)}>
                <span className="step-top">
                  <b>{stepPct === 100 && <Check size={11} />}{String(step.index).padStart(2, '0')}</b>
                  {showPct && <span className="step-pct">{stepPct}%</span>}
                </span>
                <strong>{step.label}</strong>
              </button>
              {i < stage.steps.length - 1 && <ChevronRight className="step-arrow" size={14} aria-hidden="true" />}
            </Fragment>
          })}
        </div>
      </div>)}
    </div>
    <div className="pathway-detail" aria-live="polite">
      <div className="step-body">
        <div className="step-meta">
          <span className="step-lesson">第 {String(current.index).padStart(2, '0')} 课 · {current.video.title}</span>
          <span className="step-meta-end">
            {!!current.concepts.length && <span className="step-concepts">
              {current.concepts.map(c => <span key={c}>{c}</span>)}
            </span>}
            <span className="step-duration">全片 {clock(current.video.duration)}</span>
          </span>
        </div>
        <h4>{current.headline}</h4>
        {current.takeaway && <p className="step-takeaway">{current.takeaway}</p>}
      </div>
      <div className="step-footer">
        {current.nextPrompt && (activeIdx < steps.length - 1 ? (
          <button type="button" className="step-bridge" onClick={() => select(activeIdx + 1)}>
            <b>接着看第 {String(activeIdx + 2).padStart(2, '0')} 课<ArrowRight size={13} /></b>
            <span>{current.nextPrompt}</span>
          </button>
        ) : (
          <div className="step-bridge static"><b>学完这一步</b><span>{current.nextPrompt}</span></div>
        ))}
        <div className="step-actions">
          {resume ? <>
            <a className="primary" href={videoLink(current.video.id)}>
              <Play size={13} fill="currentColor" />继续观看 · {clock(current.video.progress)}
            </a>
            <a className="secondary" href={videoLink(current.video.id, 0)}>从头看</a>
          </> : <a className="primary" href={videoLink(current.video.id, 0)}>
            <Play size={13} fill="currentColor" />从头学习
          </a>}
        </div>
      </div>
    </div>
  </section>
}

export function Topics({ route, save }: { route: ParsedRoute; save: SaveState }) {
  const { open, topics, videos } = useLibrary()
  const active = useMemo(() => videos.filter(v => !isHistorical(v)), [videos])

  const selected = useMemo(() => {
    if (route.slug) return topics.find(t => t.slug === route.slug)
    if (route.topic) {
      return topics.find(t =>
        t.name === route.topic && (!route.category || t.category === route.category),
      ) || {
        slug: '',
        category: route.category || active.find(v => v.topic === route.topic)?.category || '其它视频',
        name: route.topic,
        summary: '',
        order: 999,
        videoCount: 0,
        ephemeral: true,
      }
    }
    return undefined
  }, [route.slug, route.topic, route.category, topics, active])

  return <div className="workspace learning">
    <div className="work-head">
      <h1>学习主题</h1>
      <button className="primary" onClick={() => open({ type: 'topic' })}><Plus size={16} />新建主题</button>
    </div>
    <div className="study-views" role="group" aria-label="学习视角">
      <a href="#/topics" aria-current={!route.knowledge ? 'page' : undefined}><FolderOpen size={16} />按主题与项目</a>
      <a href={knowledgeLink()} aria-current={route.knowledge ? 'page' : undefined}><ListTree size={16} />按知识点</a>
    </div>
    {route.knowledge
      ? <Knowledge videos={active} concept={route.concept} />
      : selected
      ? <TopicPage key={selected.slug || groupKey(selected.category, selected.name)}
          topic={selected} project={route.project} save={save}
          list={active.filter(v => groupKey(v.category, v.topic) === groupKey(selected.category, selected.name)).sort(courseOrder)} />
      : <TopicCards videos={active} topics={topics} />}
  </div>
}

function TopicCards({ videos, topics }: { videos: VideoSummary[]; topics: TopicView[] }) {
  const { open } = useLibrary()
  const [query, setQuery] = useState('')
  const term = query.trim().toLowerCase()

  const items = topics.map(topic => {
    const list = videos.filter(v => groupKey(v.category, v.topic) === groupKey(topic.category, topic.name)).sort(courseOrder)
    const projects = [...new Set(list.flatMap(v => v.projects))]
    return { topic, list, projects }
  }).filter(({ topic, list, projects }) =>
    !term || matches(term, topic.name, topic.category, topic.summary, ...projects, ...list.map(v => v.title + ' ' + v.tags.join(' '))),
  )

  return <>
    <Find value={query} onChange={setQuery} hint="按主题、项目、标签或课程标题查找" />
    <div className="topic-grid">
      {items.map(({ topic, list, projects }) => {
        const electives = list.filter(v => v.role === 'elective').length
        return <article key={topic.slug || groupKey(topic.category, topic.name)}>
          <a href={topicLink(topic)}>
            <span className="eyebrow"><Layers3 size={15} /> {topic.category}</span>
            <div className="card-heading">
              {topic.order < 999 && <b>{String(topic.order).padStart(2, '0')}</b>}
              <h2>{topic.name}</h2><ArrowUpRight size={16} />
            </div>
            <p>{topic.summary || list[0]?.summary || (list.length ? list[0].title : '点击进入主题或移入视频。')}</p>
          </a>
          {!!projects.length && <div className="project-links">
            {projects.map(name => <a key={name} href={topicLink(topic, name)}>{name}</a>)}
          </div>}
          <div className="row">
            <small>
              {electives
                ? `${list.length - electives} 部主课 · ${electives} 部选修`
                : `${list.length} 部视频 · ${list.reduce((n, v) => n + v.anchorCount, 0)} 个锚点`}
            </small>
            <div className="tool-row">
              <button className="link" aria-label={'编辑主题 ' + topic.name} onClick={() => open({ type: 'topic', topic })}>
                <PencilLine size={15} />编辑
              </button>
            </div>
          </div>
        </article>
      })}
    </div>
    {!items.length && <Empty>{term ? '没有符合条件的主题。' : '新建一个主题，开始按体系组织你的视频与源码课程。'}</Empty>}
  </>
}

function TopicPage({
  topic, list, project, save,
}: {
  topic: TopicView
  list: VideoSummary[]
  project: string
  save: SaveState
}) {
  const { open } = useLibrary()
  const [activeStepVideo, setActiveStepVideo] = useState('')
  const [drawer, setDrawer] = useState<'arch' | 'glossary' | 'capstone' | ''>('')
  const [mode, setMode] = usePreference('topicView', 'list')
  const topicKey = topic.slug || groupKey(topic.category, topic.name)

  useEffect(() => { setDrawer('') }, [topicKey])

  const projects = useMemo(() => [...new Set(list.flatMap(v => v.projects))], [list])
  const selectedProject = projects.includes(project) ? project : ''
  const visible = selectedProject ? list.filter(v => v.projects.includes(selectedProject)) : list
  const summary = useMemo(() => topicSummary(list), [list])
  const hasArch = !!topic.architecture?.nodes?.length
  const hasGlossary = !!topic.glossary?.length
  const hasCapstone = !!(topic.capstone && (topic.capstone.checklist.length || topic.capstone.scenario))
  const hasAids = hasArch || hasGlossary || hasCapstone
  const toggleDrawer = (name: 'arch' | 'glossary' | 'capstone') => setDrawer(prev => prev === name ? '' : name)

  return <section className="topic-detail">
    <a className="back" href="#/topics"><ArrowLeft size={15} />全部主题</a>
    <div className="row">
      <div>
        <span className="eyebrow">{topic.category}</span>
        <h2>{topic.name}<small>{visible.length} 部</small></h2>
      </div>
      <div className="tool-row">
        <button className="secondary" onClick={() => open({ type: 'topic', topic })}><PencilLine size={14} />编辑主题</button>
        <div className="view" aria-label="布局">
          <button aria-label="列表视图" aria-pressed={mode !== 'grid'} title="列表视图" onClick={() => setMode('list')}><List size={17} /></button>
          <button aria-label="网格视图" aria-pressed={mode === 'grid'} title="网格视图" onClick={() => setMode('grid')}><Grid2X2 size={16} /></button>
        </div>
      </div>
    </div>

    {(topic.summary || hasAids || summary.total > 0) && <section className="topic-intro" aria-label="主题介绍">
      <div className="topic-intro-head">
        <div className="topic-intro-title">
          <h3><Layers3 size={17} />主题导学</h3>
          {summary.total > 0 && <span className="topic-stats">
            共 {summary.durationLabel}
            {(summary.completed > 0 || summary.started > 0) && (
              summary.completed === summary.total ? ' · 已全部看完'
                : summary.completed > 0 ? ` · 已看完 ${summary.completed}/${summary.total}`
                : ` · 进行中 ${summary.started}/${summary.total}`
            )}
          </span>}
        </div>
        {summary.action && <a
          className={(summary.action.replay ? 'secondary' : 'primary') + ' topic-cta'}
          href={summary.action.resume ? videoLink(summary.action.video.id) : videoLink(summary.action.video.id, 0)}>
          <Play size={13} fill="currentColor" />
          {summary.action.resume
            ? `继续第 ${summary.action.lessonIndex} 课 · ${clock(summary.action.video.progress)}`
            : summary.action.replay
            ? '回看第 1 课'
            : `开始第 ${summary.action.lessonIndex} 课`}
        </a>}
      </div>
      {topic.summary && <p>{topic.summary}</p>}
      {hasAids && <div className="topic-aids" role="group" aria-label="主题辅助资料">
        {hasArch && <button type="button" className={'aid-tab' + (drawer === 'arch' ? ' on' : '')}
          aria-expanded={drawer === 'arch'} onClick={() => toggleDrawer('arch')}>
          <Network size={14} />系统架构图
        </button>}
        {hasGlossary && <button type="button" className={'aid-tab' + (drawer === 'glossary' ? ' on' : '')}
          aria-expanded={drawer === 'glossary'} onClick={() => toggleDrawer('glossary')}>
          <BookOpenText size={14} />前置术语（{topic.glossary!.length}）
        </button>}
        {hasCapstone && <button type="button" className={'aid-tab' + (drawer === 'capstone' ? ' on' : '')}
          aria-expanded={drawer === 'capstone'} onClick={() => toggleDrawer('capstone')}>
          <ClipboardCheck size={14} />主题验收
        </button>}
      </div>}
      {drawer === 'arch' && hasArch && <ArchitectureMap
        architecture={topic.architecture!} videos={list}
        activeVideoId={activeStepVideo} onSelectVideo={setActiveStepVideo} />}
      {drawer === 'glossary' && hasGlossary && <div className="topic-drawer glossary-drawer">
        <dl className="glossary-grid">
          {topic.glossary!.map(item => <div key={item.term}><dt>{item.term}</dt><dd>{item.meaning}</dd></div>)}
        </dl>
      </div>}
      {drawer === 'capstone' && hasCapstone && <CapstonePanel
        capstone={topic.capstone!} storageKey={'vedio.capstone.' + topicKey} />}
    </section>}

    {!!topic.references?.length && <ReferenceNotes references={topic.references} />}

    {!!projects.length && <div className="project-links" role="group" aria-label="筛选项目">
      {['', ...projects].map(name => (
        <a key={name} href={topicLink(topic, name)} aria-current={selectedProject === name ? 'page' : undefined}>
          {name || '全部项目'}
        </a>
      ))}
    </div>}

    {!selectedProject && <Pathway topic={topic} videos={list} activeVideoId={activeStepVideo} onSelectVideo={setActiveStepVideo} />}

    {mode === 'grid' ? (
      <div className="grid">
        {visible.map((v, i) => <article key={v.id} className="tile">
          <a href={videoLink(v.id)} aria-label={'播放 ' + v.title}><Thumbnail video={v} /></a>
          <div className="tile-copy">
            <div className="tile-heading">
              <h3><a href={videoLink(v.id)} title={v.title}>{v.title}</a></h3>
              <VideoMenu video={v} />
            </div>
            {v.summary && <p className="intro-excerpt">{v.summary}</p>}
            <div className="meta">
              <span className="lesson-rank">{String(i + 1).padStart(2, '0')}</span>
              <KindBadge kind={v.kind} />
              <RoleBadge role={v.role} />
              <span>{clock(v.duration)}</span>
              {v.anchorCount > 0 && <span>{v.anchorCount} 锚点</span>}
            </div>
          </div>
          <Favorite video={v} save={save} />
        </article>)}
      </div>
    ) : (
      [false, true].map(isElective => {
        const part = visible.filter(v => (v.role === 'elective') === isElective)
        if (!part.length) return null
        return <section className="course-part" key={String(isElective)}>
          <h3>{isElective ? '选修' : '主课'}<small>{part.length} 部</small></h3>
          {part.map((v, i) => <div key={v.id} className="course-line">
            <a className="course-content" href={videoLink(v.id)}>
              <b>{String(i + 1).padStart(2, '0')}</b>
              <Thumbnail video={v} />
              <div>
                <strong>{v.title}</strong>
                {v.summary && <p>{v.summary}</p>}
                <small>{[v.projects.join(' · '), clock(v.duration), v.anchorCount ? `${v.anchorCount} 个锚点` : ''].filter(Boolean).join(' · ')}</small>
              </div>
            </a>
            <Favorite video={v} save={save} />
            <VideoMenu video={v} />
          </div>)}
        </section>
      })
    )}

    {!list.length && <Empty>这个主题还没有视频。可以在视频卡片菜单中选择「移动到主题」。</Empty>}
  </section>
}

interface ConceptClip {
  video: VideoSummary
  time: number
  title: string
  note: string
}

function Knowledge({ videos, concept }: { videos: VideoSummary[]; concept: string }) {
  const [details, setDetails] = useState<VideoDetail[]>()
  const [query, setQuery] = useState('')
  const listRef = useRef<HTMLDivElement>(null)

  const candidates = useMemo(
    () => videos.filter(v => v.available && (v.anchorCount > 0 || v.kind === 'course')).sort(courseOrder),
    [videos],
  )

  useEffect(() => {
    let active = true
    Promise.allSettled(candidates.map(v => getVideo(v.id))).then(results => {
      if (!active) return
      const loaded = results.flatMap(r => r.status === 'fulfilled' ? [r.value] : [])
      setDetails(loaded)
    })
    return () => { active = false }
  }, [candidates])

  const term = query.trim().toLowerCase()
  const { index, names } = useMemo(() => {
    const map = new Map<string, ConceptClip[]>()
    if (!details) return { index: map, names: [] as string[] }
    for (const d of details) {
      const seen = new Set<string>()
      const addClip = (name: string, time: number, title: string, note: string) => {
        const dedupe = `${name}\0${Math.round(time * 10)}`
        if (seen.has(dedupe)) return
        seen.add(dedupe)
        if (term && !matches(term, name, d.title, d.topic, ...d.projects, title, note)) return
        const clips = map.get(name) ?? []
        clips.push({ video: d, time, title, note })
        map.set(name, clips)
      }
      for (const a of d.anchors) {
        for (const name of a.concepts || []) addClip(name, a.time, a.title, a.note || d.summary)
      }
      for (const c of d.concepts) {
        const anchor = d.anchors.find(a => Math.abs(a.time - c.time) < 2)
        addClip(c.name, c.time, anchor?.title || d.title, anchor?.note || d.summary)
      }
    }
    const sorted = [...map.keys()].sort((a, b) =>
      Number(matches(term, b)) - Number(matches(term, a)) ||
      map.get(b)!.length - map.get(a)!.length ||
      a.localeCompare(b, 'zh-CN'),
    )
    return { index: map, names: sorted }
  }, [details, term])

  const active = index.has(concept) ? concept : names[0]
  const clips = index.get(active) || []

  useEffect(() => {
    const el = listRef.current
    const selected = el?.querySelector<HTMLElement>('[aria-current]')
    if (!el || !selected) return
    const offset = selected.getBoundingClientRect().top - el.getBoundingClientRect().top
    if (offset < 0 || offset + selected.offsetHeight > el.clientHeight) {
      el.scrollTop += offset - el.clientHeight / 2
    }
  }, [active, term])

  if (!details) return <Loading />

  return <>
    <Find value={query} onChange={setQuery} hint="搜索知识点、项目或锚点说明" />
    {active ? <section className="knowledge-layout">
      <div className="concepts" role="group" aria-label="知识点列表" ref={listRef}>
        {names.map(name => (
          <a key={name} href={knowledgeLink(name)} aria-current={active === name ? 'page' : undefined}>
            {name}<small>{index.get(name)!.length}</small>
          </a>
        ))}
      </div>
      <div className="knowledge-clips">
        <h2>{active}<small>{new Set(clips.map(x => x.video.id)).size} 部视频 · {clips.length} 个片段</small></h2>
        {clips.map(({ video: v, time, title, note }) => (
          <article key={`${v.id}@${time}`}>
            <div className="row">
              <small className="clip-origin">
                <a href={topicLink({ category: v.category, topic: v.topic })}>{v.topic}</a>
                {v.projects.map(p => <a key={p} href={topicLink({ category: v.category, topic: v.topic }, p)}>{p}</a>)}
              </small>
            </div>
            <a className="clip-link" href={videoLink(v.id, time, 'anchor')}>
              <h3>{title}</h3>
              {note && <p>{note}</p>}
              <div>
                <time><Play size={12} fill="currentColor" />{clock(time)}</time>
                <span>{v.title}</span>
              </div>
            </a>
          </article>
        ))}
      </div>
    </section> : (
      <Empty>{term ? '没有找到匹配的知识点或片段。' : '在播放页添加锚点并填写知识点标签，即可在这里跨项目回看。'}</Empty>
    )}
  </>
}

export function Notebook() {
  const { videos } = useLibrary()
  const [query, setQuery] = useState('')
  const [notesMap, setNotesMap] = useState<Map<string, string>>()

  const withNotes = useMemo(
    () => videos.filter(v => v.hasNote).sort((a, b) => b.lastPlayed.localeCompare(a.lastPlayed)),
    [videos],
  )

  useEffect(() => {
    let active = true
    Promise.allSettled(withNotes.map(v => getVideo(v.id))).then(results => {
      if (!active) return
      const next = new Map<string, string>()
      for (const r of results) {
        if (r.status === 'fulfilled' && r.value.notes.trim()) next.set(r.value.id, r.value.notes)
      }
      setNotesMap(next)
    })
    return () => { active = false }
  }, [withNotes])

  const term = query.trim().toLowerCase()
  const items = withNotes.filter(v => {
    const text = notesMap?.get(v.id) || ''
    if (!text.trim()) return false
    return !term || (v.title + ' ' + v.topic + ' ' + text).toLowerCase().includes(term)
  })

  return <div className="workspace notebook">
    <div className="work-head"><h1>学习笔记</h1></div>
    <Find value={query} onChange={setQuery} hint="筛选笔记、视频或主题" />
    {!notesMap ? <Loading /> : items.map(v => <article key={v.id}>
      <div className="row">
        <span className="eyebrow">{v.topic}{isHistorical(v) && ' · 历史版本'}</span>
        <KindBadge kind={v.kind} />
      </div>
      <h2><a href={videoLink(v.id)}>{v.title}</a></h2>
      {noteLines(notesMap.get(v.id)!, v.duration).map((n, i) => n.start === undefined
        ? <p key={i}>{n.text}</p>
        : <a className="note-jump" key={i} href={videoLink(v.id, n.start)}>{n.text}<ChevronRight size={14} /></a>)}
    </article>)}
    {notesMap && !items.length && <Empty>
      {term ? '没有匹配的笔记。' : '在播放页写笔记，点「插入当前时间」标出片段，保存后即可在这里直接回跳。'}
      <a className="link" href="#/">去视频库</a>
    </Empty>}
  </div>
}
