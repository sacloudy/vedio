// Compiled ONLY with `--features smoke` and run only inside a disposable `.smoke-library`.
(async () => {
  const check = (ok, text) => { if (!ok) throw new Error(text) }
  const waitFor = async (predicate, label) => {
    for (let i = 0; i < 150; ++i) {
      const value = predicate()
      if (value) return value
      await new Promise(resolve => setTimeout(resolve, 75))
    }
    throw new Error('timeout: ' + label)
  }
  const wait = selector => waitFor(() => document.querySelector(selector), selector)
  const setText = (input, value) => {
    Object.getOwnPropertyDescriptor(Object.getPrototypeOf(input), 'value').set.call(input, value)
    input.dispatchEvent(new Event('input', { bubbles: true }))
  }
  const report = data =>
    window.__TAURI_INTERNALS__.invoke('desktop', { action: 'probe', id: '', detail: JSON.stringify(data) })

  try {
    check(!!document.querySelector('.import'), 'missing native bridge')
    check(typeof window.vedioDesktop?.update === 'function', 'missing update bridge')
    check(document.documentElement.scrollWidth <= innerWidth, 'catalog horizontal overflow')

    const videos = await (await fetch('/api/videos')).json()
    check(Array.isArray(videos) && videos.length > 0, 'empty smoke library')
    const sample = videos.find(v => v.available) || videos[0]
    const before = await (await fetch('/api/videos/' + sample.id)).json()
    const usedSeconds = new Set((before.anchors || []).map(a => Math.round(a.time)))
    let anchorSec = 2
    const maxSec = Math.max(2, Math.floor((before.duration || 10) - 1))
    while (usedSeconds.has(anchorSec) && anchorSec < maxSec) anchorSec++
    const anchorTime = '00:' + String(anchorSec).padStart(2, '0')

    // Exercise unified backend search
    window.vedioDesktop.search()
    const searchInput = await wait('[role=search] input')
    check(document.activeElement === searchInput, 'search focus failed')
    setText(searchInput, sample.title.slice(0, Math.min(4, sample.title.length)))
    searchInput.form.requestSubmit()
    const hit = await wait('.hit')
    hit.click()

    // Exercise player, inline anchor creation, and inline guide editing
    const video = await wait('video')
    video.muted = true
    video.defaultMuted = true
    await video.play().catch(() => {})

    const addAnchorBtn = await wait('.add-anchor-btn')
    addAnchorBtn.click()
    const anchorTimeInput = await wait('.anchor-form input[name="time"]')
    const anchorTitle = await wait('.anchor-form input[name="title"]')
    setText(anchorTimeInput, anchorTime)
    setText(anchorTitle, '冒烟测试锚点')
    anchorTitle.form.requestSubmit()
    await waitFor(
      () => !document.querySelector('.anchor-form') &&
        document.querySelector('.inspector-list')?.textContent?.includes('冒烟测试锚点'),
      'anchor saved and form closed',
    )

    const editGuideBtn = await wait('.guide-edit-btn')
    editGuideBtn.click()
    const guideArea = await wait('.guide-editor textarea')
    setText(guideArea, '# 冒烟讲解\n\n[00:01] 跳转到起点附近。')
    guideArea.form.requestSubmit()
    await waitFor(
      () => !document.querySelector('.guide-editor') &&
        document.querySelector('.guide article')?.textContent?.includes('冒烟讲解'),
      'guide saved and editor closed',
    )

    const detail = await (await fetch('/api/videos/' + sample.id)).json()
    check(detail.anchors.some(a => a.title === '冒烟测试锚点'), 'anchor not persisted')
    const guideDoc = await (await fetch('/api/videos/' + sample.id + '/guide')).json()
    check(guideDoc.exists && guideDoc.content.includes('冒烟讲解'), 'guide not persisted')

    await report({
      ok: true,
      videoId: sample.id,
      anchors: detail.anchors.length,
      guideLength: guideDoc.content.length,
      viewport: [innerWidth, innerHeight],
      overflow: document.documentElement.scrollWidth - innerWidth,
    })

    location.hash = '#/'
    await wait('.import')
    await new Promise(resolve => setTimeout(resolve, 400))
    await report({
      ok: !video.hasAttribute('src') && video.paused && !document.querySelector('video'),
      returned: true,
    })
  } catch (e) {
    await report({ ok: false, error: String(e), url: location.hash, text: document.body.innerText.slice(0, 140) })
  }
})()
