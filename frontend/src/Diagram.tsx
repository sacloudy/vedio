import type { VideoSummary } from './api'
import { CoverArt, inferArt } from './CoverArt'
import { coverFont, coverLines, fitCaption, fitText } from './coverText'

const HUE_COUNT = 9

function coverHue(v: VideoSummary) {
  const seed = parseInt(v.id.slice(-4), 16) || 0
  return v.topicOrder ? (v.topicOrder - 1) % HUE_COUNT : seed % HUE_COUNT
}

export function Diagram({ video: v }: { video: VideoSummary }) {
  const paper = 'var(--cover-paper)'
  const ink = 'var(--cover-ink)'
  const accent = 'var(--cover-accent)'
  const tone = 'hue-' + coverHue(v)
  const art = inferArt([v.topic, v.title, ...v.tags, ...v.projects].join(' '), v.id)
  const lines = coverLines(v.title, 8)
  const space = 429
  const size = Math.max(38, Math.min(...lines.map(line => fitText(line, space, 64, 750))))
  const series = fitCaption(v.topic || v.category, 434, 33, 24, 650)
  const deckSource = v.summary || v.projects.join(' · ') || v.tags.slice(0, 3).join(' · ')
  const deck = fitCaption(deckSource, 568, 32, 25, 550)
  return <svg className={'diagram ' + tone} viewBox="0 0 640 360" role="img" style={{ fontFamily: coverFont }}
    aria-label={[series.text, lines.join(''), deck.text].filter(Boolean).join('，')}>
    <rect width="640" height="360" fill={paper} />
    <CoverArt art={art} accent={accent} paper={paper} />
    <path d="M36 30h9v30h-9z" fill={accent} />
    <text className="cover-series" x="60" y="57" fill={accent} fontWeight="650" fontSize={series.size}>{series.text}</text>
    <g fontWeight="750" className="cover-title">
      {lines.map((line, i) => <text key={i} x="33" y={lines.length === 1 ? 190 : 153 + i * 76}
        fill={i ? accent : ink} fontSize={size}>{fitCaption(line, space, size, 38, 750).text}</text>)}
    </g>
    {deck.text && <g className="cover-deck">
      <path d="M36 268H604" stroke={ink} opacity=".21" strokeWidth="1.5" />
      <text x="36" y="321" fill={ink} fontWeight="550" fontSize={deck.size}>{deck.text}</text>
    </g>}
  </svg>
}
