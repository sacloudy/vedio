import assert from 'node:assert/strict'
import { test } from 'node:test'
import { buildPathway, durationText, isInProgress, topicSummary } from '../src/topicGuide.ts'

const mkVideo = (id, order, extra = {}) => ({
  id,
  title: `课程 ${order}：核心机制`,
  kind: 'course',
  category: '编程与源码学习',
  topic: '存储引擎',
  tags: ['WAL', '恢复'],
  role: 'core',
  order,
  projects: ['MiniWAL'],
  summary: `第 ${order} 课简介`,
  courseId: '',
  version: 1,
  duration: 1200,
  size: 1000,
  width: 1920,
  height: 1080,
  codec: 'h264',
  audio: true,
  created: '2026-12-20T00:00:00Z',
  file: `videos/${id}.mp4`,
  original: '',
  cover: '',
  guide: '',
  available: true,
  archived: false,
  progress: 0,
  favorite: false,
  lastPlayed: '',
  anchorCount: 2,
  cueCount: 10,
  sourceCount: 3,
  hasGuide: true,
  hasNote: false,
  entryId: '',
  previousId: '',
  nextId: '',
  versionChange: '',
  versionManaged: false,
  ...extra,
})

test('topicSummary selects resume > first unwatched > replay accurately', () => {
  const v1 = mkVideo('aaaaaaaaaaaaaaaa', 1, { progress: 1199, lastPlayed: '2026-12-21T00:00:00Z' })
  const v2 = mkVideo('bbbbbbbbbbbbbbbb', 2, { progress: 300, lastPlayed: '2026-12-22T00:00:00Z' })
  const v3 = mkVideo('cccccccccccccccc', 3)

  assert.equal(isInProgress(v2), true)
  assert.equal(durationText(3720), '1 小时 2 分')

  const s1 = topicSummary([v1, v2, v3])
  assert.equal(s1.completed, 1)
  assert.equal(s1.started, 1)
  assert.equal(s1.action?.video.id, v2.id)
  assert.equal(s1.action?.resume, true)

  const s2 = topicSummary([v1, { ...v2, progress: 1200 }, { ...v3, progress: 1200 }])
  assert.equal(s2.completed, 3)
  assert.equal(s2.action?.replay, true)
})

test('buildPathway groups lessons by stages and preserves bridges and electives', () => {
  const v1 = mkVideo('aaaaaaaaaaaaaaaa', 1)
  const v2 = mkVideo('bbbbbbbbbbbbbbbb', 2)
  const v3 = mkVideo('cccccccccccccccc', 3, { role: 'elective' })
  const topic = {
    slug: 'storage',
    stages: [{ title: '核心主线', videos: [v1.id, v2.id] }],
    bridges: {
      [v1.id]: { label: '日志写入', takeaway: '顺序追加写', nextPrompt: '接着看崩溃恢复' },
    },
  }
  const { steps, stages } = buildPathway([v3, v2, v1], topic)
  assert.equal(steps.length, 3)
  assert.equal(stages.length, 2)
  assert.equal(stages[0].title, '核心主线')
  assert.equal(stages[1].title, '延伸选修')
  assert.equal(steps[0].label, '日志写入')
  assert.equal(steps[0].nextPrompt, '接着看崩溃恢复')
})
