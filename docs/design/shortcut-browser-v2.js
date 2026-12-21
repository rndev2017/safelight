(() => {
  const sheet = !!$('grid')
  const glyph = name => '<svg aria-hidden="true"><use href="#i-'+name+'"/></svg>'
  const browser = document.createElement('dialog')
  browser.id = 'shortcuts'
  browser.className = 'safelight-dialog'
  browser.setAttribute('aria-labelledby', 'shortcutTitle')
  browser.innerHTML = `
    <div class="heading">
      <h2 id="shortcutTitle">Keyboard Shortcuts</h2>
      <button class="icon" id="dismissKeys" aria-label="Close">${glyph('x')}</button>
    </div>
    <div class="search">
      <svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="10" cy="10" r="7"/><path d="m15 15 6 6"/></svg>
      <input id="query" autocomplete="off" spellcheck="false" placeholder="Search shortcuts" aria-label="Search shortcuts">
      <button class="icon" id="resetQuery" aria-label="Clear search" hidden>${glyph('x')}</button>
    </div>
    <div class="browser">
      <nav aria-label="Shortcut categories"></nav>
      <div class="results" role="region" tabindex="0" aria-label="Shortcuts" aria-live="polite"></div>
    </div>`
  document.body.append(browser)
  const search = $('query')
  const nav = browser.querySelector('nav')
  const results = browser.querySelector('.results')
  const groups = [
    ['Review', 'check', [
      ['Keep frame', 'K'], ['Reject frame', 'X'], ['Add or edit rejection note', 'N'], ['Undo decision', 'Z']
    ]],
    ['Navigation', 'grid', [
      [sheet ? 'Exit selection or loupe' : 'Return to contact sheet', 'Esc'],
      ['Previous frame', '←'], ['Next frame', '→'],
      ...(sheet ? [['Previous row', '↑'], ['Next row', '↓']] : []),
      ['Toggle loupe', 'Space']
    ]],
    ['Orientation', 'flip', [
      ['Rotate left', '['], ['Rotate right', ']'], ['Flip horizontally', 'H'], ['Flip vertically', 'V']
    ]],
    ['General', 'more', [
      ...(sheet ? [['Select all visible frames', '⌘', 'A']] : []),
      ['New feedback', '⌥', '⌘', 'F'], ['Show keyboard shortcuts', '?']
    ]]
  ]
  const aliases = {'←':'left', '→':'right', '↑':'up', '↓':'down', '⌘':'command cmd', '⌥':'option alt', Esc:'escape', '[':'bracket', ']':'bracket'}
  let active = 'All shortcuts'

  function keycaps(keys) {
    const span = document.createElement('span')
    span.className = 'keys'
    for (const key of keys) {
      const cap = document.createElement('kbd')
      cap.textContent = key
      if ('←→↑↓'.includes(key)) cap.className = 'arrow'
      span.append(cap)
    }
    return span
  }

  function render() {
    const query = search.value.trim().toLowerCase()
    const byKey = query.length === 1 && groups.some(([,,rows]) =>
      rows.some(([, ...keys]) => keys.some(k => k.toLowerCase() === query)))
    $('resetQuery').hidden = !search.value
    results.replaceChildren()
    for (const button of nav.children) button.setAttribute('aria-pressed', button.textContent === active)
    for (const [name,,commands] of groups) {
      if (active !== 'All shortcuts' && name !== active) continue
      const section = document.createElement('section')
      const heading = document.createElement('h3')
      heading.textContent = name
      section.append(heading)
      for (const [label,...keys] of commands) {
        const terms = [name, label, ...keys, keys.join(''), ...keys.map(k => aliases[k])].join(' ').toLowerCase()
        if (byKey ? !keys.some(k => k.toLowerCase() === query) : !query.split(/\s+/).every(q => terms.includes(q))) continue
        const row = document.createElement('div')
        row.className = 'command'
        row.append(label, keycaps(keys))
        section.append(row)
      }
      if (section.childElementCount > 1) results.append(section)
    }
    if (!results.childElementCount) {
      results.innerHTML = '<div class="empty"><p>No matching shortcuts</p><button class="outline">Clear Search</button></div>'
      results.querySelector('button').onclick = clearSearch
    }
    results.scrollTop = 0
  }

  function clearSearch() {
    search.value = ''
    render()
    search.focus()
  }
  for (const [label,icon] of [['All shortcuts','keys'], ...groups]) {
    const button = document.createElement('button')
    button.innerHTML = glyph(icon) + label
    button.onclick = () => {
      active = label
      search.value = ''
      render()
    }
    nav.append(button)
  }
  search.oninput = () => {
    active = 'All shortcuts'
    render()
  }
  $('resetQuery').onclick = clearSearch
  $('dismissKeys').onclick = () => browser.close()
  browser.oncancel = event => {
    if (search.value) {
      event.preventDefault()
      clearSearch()
    }
  }
  browser.onclick = event => {
    if (event.target !== browser) return
    const box = browser.getBoundingClientRect()
    if (event.clientX < box.left || event.clientX > box.right || event.clientY < box.top || event.clientY > box.bottom) browser.close()
  }
  $('keys').onclick = () => {
    if (sheet) menu(false)
    else setMenu(false)
    $('notice').hidden = true
    hideTip()
    active = 'All shortcuts'
    browser.showModal()
    clearSearch()
  }

  const tip = document.createElement('div')
  tip.id = 'tip'
  tip.setAttribute('role', 'tooltip')
  tip.hidden = true
  document.body.append(tip)
  const tips = {
    more:'More options', prev:'Previous frame  ←', next:'Next frame  →',
    close:'Return to contact sheet  Esc', sheetButton:'Return to contact sheet  Esc',
    exitZoom:'Close loupe  Esc',
    lastNote:'Rejection note  N', editNote:'Rejection note  N', all:'Select all visible frames  ⌘A'
  }
  let timer, source
  function hideTip() {
    clearTimeout(timer)
    if (source) source.removeAttribute('aria-describedby')
    source = null
    tip.hidden = true
  }
  function showTip(button) {
    if (!button?.isConnected || button.disabled || !button.offsetWidth || document.querySelector('dialog[open]')) return
    const action = button.dataset.action
    let hint = button.dataset.tip || tips[button.id]
    if (button.id === 'all' && selected.size === visible().length) hint = 'Deselect all'
    if (action && action !== 'open') hint = button.getAttribute('aria-label').replace(/ \((.)\)$/, '  $1')
    if (!hint) return
    source = button
    const [label,binding] = hint.split('  ')
    const text = document.createElement('span')
    text.textContent = label
    if (button.dataset.note) {
      const excerpt = document.createElement('span')
      excerpt.className = 'excerpt'
      excerpt.textContent = button.dataset.note
      text.append(excerpt)
    }
    tip.replaceChildren(text)
    if (binding) tip.append(keycaps(binding.match(/[⌥⌘⇧⌃]|[^⌥⌘⇧⌃]+/gu)))
    button.setAttribute('aria-describedby','tip')
    tip.hidden = false
    const r = button.getBoundingClientRect()
    const x = r.left + (r.width - tip.offsetWidth)/2
    tip.style.left = Math.max(10,Math.min(innerWidth-tip.offsetWidth-10,x))+'px'
    tip.style.top = (r.top > tip.offsetHeight+16 ? r.top-tip.offsetHeight-8 : r.bottom+8)+'px'
  }
  function queue(event) {
    const button = event.target.closest('button')
    if (!button || button.contains(event.relatedTarget)) return
    hideTip()
    if (event.type === 'focusin' && !button.matches(':focus-visible')) return
    timer = setTimeout(() => showTip(button), 420)
  }
  document.addEventListener('pointerover',queue)
  document.addEventListener('focusin',queue)
  document.addEventListener('pointerout',event => {
    if (!event.target.closest('button')?.contains(event.relatedTarget)) hideTip()
  })
  for (const event of ['focusout','pointerdown','keydown','scroll','resize','blur']) window.addEventListener(event,hideTip,true)
  function example() {
    if (location.hash !== '#shortcuts') browser.close()
    if (location.hash !== '#note' && $('dialog').open) $('dialog').close()
    if (!['#tooltip','#esc'].includes(location.hash)) return
    requestAnimationFrame(() => {
      const button = sheet ? document.querySelector('.tile [data-action="reject"]')
        : location.hash === '#esc' ? $('sheetButton') : $('left')
      hideTip()
      showTip(button)
    })
  }
  window.addEventListener('load',example)
  window.addEventListener('hashchange',example)
})()
