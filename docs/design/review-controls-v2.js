(() => {
  const popup = $('menu')
  const trigger = $('more')
  const items = () => Array.from(popup.querySelectorAll('button:not([hidden])'))
  function placeMenu() {
    const box = trigger.getBoundingClientRect()
    popup.style.position = 'fixed'
    popup.style.top = box.bottom + 6 + 'px'
    popup.style.right = Math.max(12, innerWidth - box.right) + 'px'
  }
  trigger.addEventListener('click', placeMenu)
  window.addEventListener('resize', placeMenu)
  document.addEventListener('keydown', e => {
    if (popup.hidden || !['ArrowDown','ArrowUp','Home','End','Tab'].includes(e.key)) return
    e.preventDefault()
    e.stopImmediatePropagation()
    const options = items()
    const index = options.indexOf(document.activeElement)
    const up = e.key === 'ArrowUp' || e.shiftKey
    const next = e.key === 'Home' ? 0 : e.key === 'End' ? options.length - 1 :
      index < 0 ? (up ? options.length - 1 : 0) : (index + (up ? -1 : 1) + options.length) % options.length
    options[next].focus()
  }, true)

  const report = document.createElement('dialog')
  report.id = 'report'
  report.className = 'safelight-dialog'
  report.setAttribute('aria-labelledby','reportTitle')
  report.innerHTML = `
    <form method="dialog">
      <div class="report-heading">
        <h2 id="reportTitle">Feedback</h2>
        <button id="undoStroke" type="button" class="quiet" disabled>Undo Mark</button>
      </div>
      <p>Draw on the screenshot to point out the problem.</p>
      <div class="capture"><div class="snapshot">
        <iframe tabindex="-1" title="Captured window" aria-hidden="true"></iframe>
        <canvas aria-label="Draw a mark on the screenshot"></canvas>
      </div></div>
      <textarea id="comment" aria-label="Feedback" placeholder="What went wrong?"></textarea>
      <div class="actions">
        <span>Reports saved locally</span>
        <button type="button" id="discard" class="quiet">Cancel</button>
        <button id="saveReport" class="primary" value="save" disabled>Save</button>
      </div>
    </form>`
  document.body.append(report)
  const shot = report.querySelector('iframe')
  const canvas = report.querySelector('canvas')
  const ctx = canvas.getContext('2d')
  const strokes = []
  const undo = $('undoStroke')
  const note = $('comment')
  const save = $('saveReport')
  function sync() {
    undo.disabled = !strokes.length
    save.disabled = undo.disabled && !note.value.trim()
  }
  function fitShot() {
    if (!report.open) return
    const host = report.querySelector('.capture')
    const scale = Math.min(host.clientWidth / shot.width, host.clientHeight / shot.height)
    shot.style.transform = 'scale(' + scale + ')'
    shot.parentElement.style.width = shot.width * scale + 'px'
    shot.parentElement.style.height = shot.height * scale + 'px'
  }
  // Copy the visible sample and its canvas marks without running the app inside the preview.
  function capture() {
    shot.width = innerWidth
    shot.height = innerHeight
    canvas.width = innerWidth * 2
    canvas.height = innerHeight * 2
    fitShot()
    const dest = shot.contentDocument
    dest.head.replaceChildren(...Array.from(document.querySelectorAll('head style, head link[rel=stylesheet]'), n => n.cloneNode(true)))
    dest.body.className = document.body.className
    dest.body.replaceChildren(...Array.from(document.body.children)
      .filter(n => !n.matches('dialog,iframe,script,#tip')).map(n => n.cloneNode(true)))
    const marks = document.querySelectorAll('body > :not(dialog) canvas')
    dest.querySelectorAll('canvas').forEach((copy,i) => copy.getContext('2d').drawImage(marks[i],0,0))
    const sheet = $('sheet')
    if (sheet && sheet.scrollTop) dest.getElementById('sheet').scrollTop = sheet.scrollTop
  }
  function redraw() {
    ctx.clearRect(0,0,canvas.width,canvas.height)
    ctx.lineWidth = Math.max(5,canvas.width / canvas.clientWidth * 3)
    ctx.strokeStyle = '#ff593c'
    ctx.lineJoin = ctx.lineCap = 'round'
    for (const stroke of strokes) {
      ctx.beginPath()
      const [x,y] = stroke[0]
      ctx.moveTo(x+.01,y)
      for (const point of stroke) ctx.lineTo(...point)
      ctx.stroke()
    }
    sync()
  }
  function point(e) {
    const b = canvas.getBoundingClientRect()
    return [(e.clientX-b.left)*canvas.width/b.width,(e.clientY-b.top)*canvas.height/b.height]
  }
  canvas.onpointerdown = e => {
    if (!e.isPrimary || e.button !== 0) return
    canvas.setPointerCapture(e.pointerId)
    strokes.push([point(e)])
    redraw()
  }
  canvas.onpointermove = e => {
    if (!canvas.hasPointerCapture(e.pointerId) || !strokes.length) return
    strokes.at(-1).push(point(e))
    redraw()
  }
  undo.onclick = () => { strokes.pop(); redraw() }
  note.oninput = sync
  $('discard').onclick = () => report.close('cancel')
  report.onclose = () => {
    if (report.returnValue === 'save') notify('Saved feedback')
    shot.contentDocument.body.replaceChildren()
    strokes.length = 0
    note.value = ''
  }
  $('feedback').onclick = () => {
    if (report.open || $('dialog').open) return
    report.returnValue = ''
    report.showModal()
    capture()
    sync()
    note.focus()
  }
  window.addEventListener('resize', fitShot)

  const examples = { '#menu':'more', '#shortcuts':'keys', '#feedback':'feedback' }
  function openExample() {
    const id = examples[location.hash]
    if (!id || (parent !== window && window.name !== 'study')) return
    if (report.open) report.close('cancel')
    if ($('dialog').open) $('dialog').close()
    if (!popup.hidden) trigger.click()
    requestAnimationFrame(() => $(id).click())
  }
  window.addEventListener('load', openExample)
  window.addEventListener('hashchange', openExample)
})()
