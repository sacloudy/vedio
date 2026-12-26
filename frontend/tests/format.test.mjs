import assert from 'node:assert/strict'
import { test } from 'node:test'
import {
  activeIndex, bytes, clock, completion, isHistorical, knowledgeLink,
  noteLines, parseRoute, parseStamp, screenshotUrl, searchLink, shelfLink, splitNames, stamp, topicLink, videoLink,
} from '../src/format.ts'

test('clock, stamp and parseStamp round-trip fractional seconds safely', () => {
  assert.equal(clock(0), '00:00')
  assert.equal(clock(67.9), '01:07')
  assert.equal(clock(3665), '1:01:05')
  assert.equal(stamp(67.125), '01:07.125')
  assert.equal(stamp(60), '01:00')
  assert.equal(parseStamp('01:07.125'), 67.125)
  assert.equal(parseStamp('1:02:03'), 3723)
  assert.ok(Number.isNaN(parseStamp('01:75')))
  assert.ok(Number.isNaN(parseStamp('abc')))
})

test('activeIndex returns last boundary <= time', () => {
  const items = [{ t: 0 }, { t: 10 }, { t: 25 }]
  assert.equal(activeIndex(items, x => x.t, -1), -1)
  assert.equal(activeIndex(items, x => x.t, 0), 0)
  assert.equal(activeIndex(items, x => x.t, 10), 1)
  assert.equal(activeIndex(items, x => x.t, 24.9), 1)
  assert.equal(activeIndex(items, x => x.t, 100), 2)
})

test('parseRoute unifies legacy #/?topic=... into /topics and preserves kind/panel/search', () => {
  const unified = parseRoute('#/?category=%E7%BC%96%E7%A8%8B&topic=WAL')
  assert.equal(unified.shelf, '/topics')
  assert.equal(unified.category, '编程')
  assert.equal(unified.topic, 'WAL')

  const slugTopic = parseRoute('#/topics?slug=storage-wal&project=MiniWAL')
  assert.equal(slugTopic.shelf, '/topics')
  assert.equal(slugTopic.slug, 'storage-wal')
  assert.equal(slugTopic.project, 'MiniWAL')

  const watch = parseRoute('#/watch/0123456789abcdef?t=42.5&panel=source')
  assert.equal(watch.video, '0123456789abcdef')
  assert.equal(watch.time, 42.5)
  assert.equal(watch.panel, 'source')

  const search = parseRoute('#/search?q=checkpoint&kind=anchor')
  assert.equal(search.shelf, '/search')
  assert.equal(search.query, 'checkpoint')
  assert.equal(search.searchKind, 'anchor')
  assert.equal(search.kind, '')

  const rawFilter = parseRoute('#/?kind=raw&tag=demo')
  assert.equal(rawFilter.shelf, '/')
  assert.equal(rawFilter.kind, 'raw')
  assert.equal(rawFilter.tag, 'demo')
})

test('link builders and helpers handle encoding and security boundaries', () => {
  assert.equal(videoLink('0123456789abcdef', 12.5, 'guide'), '#/watch/0123456789abcdef?t=12.5&panel=guide')
  assert.equal(searchLink('WAL 日志', 'source'), '#/search?q=WAL+%E6%97%A5%E5%BF%97&kind=source')
  assert.equal(shelfLink('/', { kind: 'course', tag: 'Rust' }), '#/?tag=Rust&kind=course')
  assert.equal(topicLink({ slug: 'wal-core', category: '编程', name: 'WAL', ephemeral: false }), '#/topics?slug=wal-core')
  assert.equal(knowledgeLink('检查点'), '#/topics?view=knowledge&concept=%E6%A3%80%E6%9F%A5%E7%82%B9')

  assert.equal(screenshotUrl('/api/videos/abcd/resources/0', 'screenshots/a.png'), '/api/videos/abcd/resources/0/images/a.png')
  assert.equal(screenshotUrl('/api/videos/abcd/resources/0', 'https://evil.example/a.png'), '')
  assert.equal(screenshotUrl('/api/videos/abcd/resources/0', '../.secret.png'), '')

  assert.deepEqual(splitNames('WAL，持久化, WAL、恢复\n检查点'), ['WAL', '持久化', '恢复', '检查点'])
  assert.equal(bytes(1500), '1.5 KB')
  assert.equal(completion({ progress: 99, duration: 100 }), 100)
  assert.equal(isHistorical({ archived: false, nextId: '', role: 'core' }), false)
  assert.equal(isHistorical({ archived: false, nextId: '', role: 'archive' }), true)
  const parsed = noteLines('[00:15] 检查点提交\n继续说明\n\n无时间段落', 100)
  assert.equal(parsed[0].start, 15)
  assert.equal(parsed[1].start, 15)
  assert.equal(parsed[2].start, undefined)
})
