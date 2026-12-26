// Injected only in the main frame on 127.0.0.1. No general-purpose shell or file access.
(() => {
  if (location.hostname !== '127.0.0.1' || window !== top) return
  const currentId = () => location.hash.match(/^#\/watch\/([a-f0-9]{16})/)?.[1] ?? ''
  let timeout, banner, drop, closed = false

  // Metadata can arrive after Cmd-W and cause a pending player to call play().
  document.addEventListener('play', event => {
    if (closed && event.target instanceof HTMLMediaElement) event.target.pause()
  }, true)

  function message(text, error = false, busy = false) {
    clearTimeout(timeout)
    if (!banner) {
      banner = document.createElement('div')
      banner.setAttribute('role', 'status')
      banner.style.cssText = 'position:fixed;bottom:32px;left:50%;transform:translateX(-50%);max-width:min(85%,620px);z-index:10000;padding:12px 19px;color:white;border-radius:13px;box-shadow:0 6px 24px #0002;font:500 14px/1.6 system-ui;overflow-wrap:anywhere'
      banner.onclick = () => banner.remove()
    }
    banner.style.background = error ? '#953328' : '#0b514a'
    banner.textContent = text
    document.body.append(banner)
    if (!busy) timeout = setTimeout(() => banner.remove(), error ? 7500 : 3500)
  }

  const invoke = (action, id = '', detail = '') =>
    window.__TAURI_INTERNALS__.invoke('desktop', { action, id, detail })
      .catch(err => { console.error(err); message(String(err), true) })

  const search = () => {
    const input = document.querySelector('[role=search] input, input[type=search]')
    if (input) { input.focus(); input.select() }
    else window.dispatchEvent(new KeyboardEvent('keydown', { key: 'k', metaKey: true }))
  }

  function receive(event) {
    if (typeof event.closed === 'boolean') {
      closed = event.closed
      if (closed) {
        document.querySelectorAll('video,audio').forEach(media => media.pause())
        window.dispatchEvent(new Event('vedio:close'))
      }
      return
    }
    drop?.remove()
    if (event.drag) {
      drop = document.createElement('div')
      drop.style.cssText = 'pointer-events:none;position:fixed;inset:14px;z-index:10000;display:grid;place-items:center;background:#063831e8;color:white;font:600 21px system-ui;outline:2px dashed #b8f7d5;outline-offset:-10px;border-radius:20px'
      drop.textContent = '松开以导入视频或课程包'
      document.body.append(drop)
    }
    if (event.removed && event.removed === currentId()) {
      location.replace('#/')
    }
    if (event.watch && /^[a-f0-9]{16}$/.test(event.watch)) {
      location.hash = '#/watch/' + event.watch
    }
    if (event.reload) window.dispatchEvent(new Event('vedio:reload'))
    if (event.message) message(event.message, event.error, event.busy)
  }

  Object.defineProperty(window, 'vedioDesktop', {
    value: Object.freeze({
      titlebar: 'overlay',
      reveal: (id = '') => invoke('reveal', id),
      revealCurrent: () => invoke('reveal', currentId()),
      trash: id => invoke('trash', id),
      choose: () => invoke('choose'),
      update: id => invoke('update', id),
      search,
      receive,
    }),
  })

  document.addEventListener('click', event => {
    const a = event.target.closest?.('a[href]')
    if (!a) return
    const link = a.getAttribute('href')
    if (!link) return
    const file = link.match(/^\/api\/videos\/([a-f0-9]{16})\/resources\/(\d+)$/)
    if (link.startsWith('cursor://file/')) {
      event.preventDefault()
      invoke('source', currentId(), link)
    } else if (file) {
      event.preventDefault()
      invoke('resource', file[1], file[2])
    }
  }, true)

  window.addEventListener('DOMContentLoaded', () => {
    const loaded = () => {
      if (!document.querySelector('a[href*="/watch/"],video,main [role=alert],main .empty:not(:has(.spin))')) return
      observer.disconnect()
      let sent = false
      const notify = () => {
        if (sent) return
        sent = true
        clearTimeout(fallback)
        invoke('ready')
      }
      const fallback = setTimeout(notify, 1500)
      requestAnimationFrame(() => requestAnimationFrame(notify))
    }
    const observer = new MutationObserver(loaded)
    observer.observe(document.getElementById('root'), { subtree: true, childList: true })
    loaded()
  }, { once: true })
})()
