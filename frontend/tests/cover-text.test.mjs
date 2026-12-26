import assert from 'node:assert/strict'
import { test } from 'node:test'
import { coverLines, fitCaption, joinHeadline } from '../src/coverText.ts'

test('coverLines respects explicit breaks and avoids splitting inside ASCII words', () => {
  assert.deepEqual(coverLines('WAL 日志如何\n保证崩溃恢复？'), ['WAL 日志如何', '保证崩溃恢复？'])
  assert.deepEqual(coverLines('断线重连'), ['断线重连'])
  assert.ok(!coverLines('工具调用结束后 SQLite 怎样恢复会话').some(line => /^(QLite|Lite|ite)/.test(line)))
  assert.equal(fitCaption('完整副标题', 500, 32, 24, 550).text, '完整副标题')
  assert.equal(joinHeadline('第一行，\n第二行'), '第一行，第二行')
  assert.equal(joinHeadline('第一行\n第二行'), '第一行 第二行')
})
