const decisions = {
  new:    {label:'Unreviewed', next:['reject','keep']},
  keep:   {label:'Keeper', next:['reject','new']},
  reject: {label:'Rejected', next:['new','keep']}
}

function canMark(frame, status) {
  return decisions[frame.status].next.includes(status)
}

// Keep the photograph clear. The selected action carries the same mark as the sheet.
function displayDecision(status) {
  for (const action of ['reject','keep']) {
    const button = document.getElementById(action)
    const selected = status === action
    if (button.getAttribute('aria-pressed') === String(selected)) continue
    const keep = action === 'keep'
    const name = keep ? 'Keep' : 'Reject'
    const key = keep ? 'K' : 'X'
    button.disabled = selected
    button.setAttribute('aria-pressed', selected)
    button.setAttribute('aria-keyshortcuts', key)
    button.title = selected ? (keep ? 'Kept' : 'Rejected') : name+' ('+key+')'
    if (selected) {
      const mark = document.createElement('canvas')
      mark.width = keep ? 54 : 42
      mark.height = 42
      mark.setAttribute('aria-hidden','true')
      drawGrease(mark, action, 1)
      button.replaceChildren(mark, keep ? 'Kept' : 'Rejected')
    } else {
      const shortcut = document.createElement('kbd')
      shortcut.textContent = key
      shortcut.setAttribute('aria-hidden','true')
      button.replaceChildren(name, shortcut)
    }
  }
}
