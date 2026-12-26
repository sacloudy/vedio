import assert from 'node:assert/strict'
import { existsSync, readFileSync } from 'node:fs'
import { registerHooks } from 'node:module'
import { test } from 'node:test'
import { JSDOM } from 'jsdom'
import { act, createElement } from 'react'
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

test('GuideSection supports timestamp linkification, safe video targets, and inline PUT /guide editing', async t => {
  const hooks = setupTsxLoader()
  t.after(() => hooks.deregister())
  const { default: GuideSection, linkifyTimestamps, videoTarget } = await import('../src/Guide.tsx')

  assert.equal(videoTarget('#t=42.5', 100, 'videos/a.mp4'), 42.5)
  assert.equal(videoTarget('video.mp4#t=15', 100, 'videos/a.mp4'), 15)
  assert.equal(videoTarget('https://evil.example/video.mp4#t=10', 100, 'videos/a.mp4'), undefined)
  assert.equal(videoTarget('#t=150', 100, 'videos/a.mp4'), undefined)

  const linked = linkifyTimestamps('正文 [00:12] 说明\n```\n[00:20]\n```', 100)
  assert.match(linked, /\[00:12\]\(#t=12\)/)
  assert.match(linked, /```\n\[00:20\]\n```/)

  const dom = new JSDOM('<!doctype html><div id="root"></div>', { url: 'http://127.0.0.1:4319/' })
  globalThis.window = dom.window
  globalThis.document = dom.window.document
  globalThis.HTMLElement = dom.window.HTMLElement
  globalThis.HTMLTextAreaElement = dom.window.HTMLTextAreaElement
  globalThis.IS_REACT_ACT_ENVIRONMENT = true
  window.scrollTo = () => {}
  const { createRoot } = await import('react-dom/client')

  const savedCalls = []
  globalThis.fetch = async (url, init) => {
    if (String(url).endsWith('/guide') && (!init?.method || init.method === 'GET')) {
      return new Response(JSON.stringify({ exists: false, path: '', content: '', updatedAt: '' }), { status: 200 })
    }
    if (String(url).endsWith('/guide') && init?.method === 'PUT') {
      const body = JSON.parse(init.body)
      savedCalls.push(body.content)
      return new Response(JSON.stringify({ ok: true, path: 'guides/0123456789abcdef/guide.md', updatedAt: '2026-12-26T00:00:00Z' }), { status: 200 })
    }
    throw new Error('unexpected fetch: ' + url)
  }

  const seeks = []
  const root = createRoot(document.getElementById('root'))
  await act(async () => {
    root.render(createElement(GuideSection, {
      videoId: '0123456789abcdef',
      file: 'videos/demo.mp4',
      duration: 120,
      getTime: () => 25,
      seek: s => seeks.push(s),
    }))
  })

  // Raw video without guide shows add CTA
  const addBtn = document.querySelector('.guide-edit-btn')
  assert.ok(addBtn?.textContent?.includes('添加简短文本讲解'))

  await act(async () => { addBtn.click() })
  const textarea = document.querySelector('.guide-editor textarea')
  assert.ok(textarea)
  const setVal = Object.getOwnPropertyDescriptor(window.HTMLTextAreaElement.prototype, 'value').set
  await act(async () => {
    setVal.call(textarea, '# 讲解\n\n[00:25] 关键提交点')
    textarea.dispatchEvent(new window.Event('input', { bubbles: true }))
  })
  await act(async () => {
    document.querySelector('.guide-editor').dispatchEvent(new window.Event('submit', { bubbles: true, cancelable: true }))
  })

  assert.equal(savedCalls.length, 1)
  assert.ok(savedCalls[0].includes('[00:25]'))
  const jumpBtn = document.querySelector('.guide article button.inline-jump')
  assert.ok(jumpBtn)
  await act(async () => { jumpBtn.click() })
  assert.deepEqual(seeks, [25])
  await act(async () => { root.unmount() })
})
