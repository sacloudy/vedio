import assert from 'node:assert/strict'
import { existsSync, readFileSync } from 'node:fs'
import { registerHooks } from 'node:module'
import { test } from 'node:test'
import { JSDOM } from 'jsdom'
import { act, createElement } from 'react'
import { createRoot } from 'react-dom/client'
import ts from 'typescript'

function setupTsxLoader() {
  const src = new URL('../src/', import.meta.url).href
  return registerHooks({
    resolve(specifier, context, next) {
      if (specifier.startsWith('.') && context.parentURL?.startsWith(src) && !/\.[a-z]+$/i.test(specifier)) {
        for (const ext of ['.tsx', '.ts']) {
          const candidate = new URL(specifier + ext, context.parentURL)
          if (existsSync(candidate)) return { url: candidate.href, shortCircuit: true }
        }
      }
      return next(specifier, context)
    },
    load(url, context, next) {
      if (url.startsWith(src) && /\.(?:ts|tsx)$/.test(url)) {
        const source = readFileSync(new URL(url), 'utf8')
        const { outputText } = ts.transpileModule(source, {
          fileName: url,
          compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022, jsx: ts.JsxEmit.ReactJSX },
        })
        return { format: 'module', source: outputText, shortCircuit: true }
      }
      return next(url, context)
    },
  })
}

test('SearchResults relies purely on backend GET /api/search across 6 kinds', async t => {
  const hooks = setupTsxLoader()
  t.after(() => hooks.deregister())
  const { SearchResults } = await import('../src/Catalog.tsx')

  const dom = new JSDOM('<!doctype html><div id="root"></div>', { url: 'http://127.0.0.1:4319/#/search?q=WAL' })
  globalThis.window = dom.window
  globalThis.document = dom.window.document
  globalThis.history = dom.window.history
  globalThis.IS_REACT_ACT_ENVIRONMENT = true

  const requestedUrls = []
  globalThis.fetch = async url => {
    requestedUrls.push(String(url))
    return new Response(JSON.stringify([
      {
        id: 'aaaaaaaaaaaaaaaa',
        kind: 'source',
        start: 32.5,
        text: 'append_record  source-maps/aaaaaaaaaaaaaaaa/snapshot/wal.py:44',
        snippet: 'def append_record(self, payload):',
        videoTitle: 'Mini WAL 核心实现',
        category: '编程与源码学习',
        topic: '存储引擎',
        archived: false,
      },
      {
        id: 'aaaaaaaaaaaaaaaa',
        kind: 'guide',
        start: 10,
        text: 'WAL 刷盘顺序说明',
        snippet: '先写 WAL 再刷页缓存',
        videoTitle: 'Mini WAL 核心实现',
        category: '编程与源码学习',
        topic: '存储引擎',
        archived: false,
      },
    ]), { status: 200 })
  }

  const root = createRoot(document.getElementById('root'))
  await act(async () => {
    root.render(createElement(SearchResults, { videos: [], term: 'WAL', initialKind: '' }))
  })

  assert.equal(requestedUrls.length, 1)
  assert.ok(requestedUrls[0].startsWith('/api/search?q=WAL'))
  const hits = [...document.querySelectorAll('.hit')]
  assert.equal(hits.length, 2)
  assert.equal(hits[0].getAttribute('href'), '#/watch/aaaaaaaaaaaaaaaa?t=32.5&panel=source')
  assert.equal(hits[1].getAttribute('href'), '#/watch/aaaaaaaaaaaaaaaa?t=10&panel=guide')

  // Verify 6 kind filter chips + '全部' = 7 chips
  const chips = [...document.querySelectorAll('.filters .chip')]
  assert.equal(chips.length, 7)
  await act(async () => { chips.find(c => c.textContent?.startsWith('源码')).click() })
  assert.equal(document.querySelectorAll('.hit').length, 1)

  await act(async () => { root.unmount() })
})
