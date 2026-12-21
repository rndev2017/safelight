const $ = id => document.getElementById(id)
const find = selector => document.querySelector(selector)
const all = selector => Array.from(document.querySelectorAll(selector))
const action = name => find('[data-action="'+name+'"]')
const icon = name => `<img src="../../media/safelight/review/${name}.svg" alt="">`
const tool = (name,label,glyph=name) => `<button class="icon" data-action="${name}" title="${label}" aria-label="${label}">${icon(glyph)}</button>`
const divider = '<i class="rule"></i>'
const spacer = '<span class="spacer"></span>'
const orientation = tool('left','Rotate left ([)')+tool('right','Rotate right (])')+divider+
  tool('flip','Flip horizontally (H)')+tool('vertical','Flip vertically (V)')
for (const bar of all('.orientation')) bar.innerHTML=orientation

let roll=rolls.color, frame, queue=[], screen, showingProof=false
let filter='all', marks=true, selection=null, guided=false, zoomed=false
let recent=null, toastTimer
const keepers = () => roll.frames.filter(f=>f.mark==='keep')
const remaining = () => roll.frames.filter(f=>!f.mark)
const visible = () => roll.frames.filter(f=>filter==='all'||f.mark===filter)
const nextIn = (list,f) => list.find(item=>item.number>f.number)||list[0]
function notice(message,button='') {
  clearTimeout(toastTimer)
  $('toast').replaceChildren(message)
  if (button) $('toast').insertAdjacentHTML('beforeend',button)
  $('toast').hidden=false
  toastTimer=setTimeout(()=>$('toast').hidden=true,button?4500:2000)
}
function page(name,hint='') {
  for (const item of all('.screen')) item.hidden=item.id!==name
  $('guide').hidden=name==='viewer'
  $('hint').textContent=hint
  $('feedback').hidden=name==='viewer' && (!guided||zoomed)
  $('toast').hidden=true
  if (name!==screen) window.scrollTo(0,0)
  screen=name
}
const dialog=$('dialog')
function modal(title,kind,content,submit='',accept=null) {
  $('dialogTitle').textContent=title
  dialog.dataset.kind=kind
  $('body').innerHTML=content
  $('body').scrollTop=0
  $('actions').hidden=!submit
  $('actions').innerHTML=(accept?'<button class="quiet" type="button" data-action="cancel">Cancel</button>':'')+
    '<button class="cta">'+submit+'</button>'
  $('actions').onsubmit=e=>{
    e.preventDefault()
    if (accept && accept()===false) return
    dialog.close()
  }
  if (!dialog.open) dialog.showModal()
}

const settings=[
  ['tone','density','Print density','Move right to darken the print.'],
  ['tone','contrast','Contrast','Move right for more contrast.'],
  ['tone','warmth','Warmth','Move left for cooler colors or right for warmer colors.'],
  ['tone','tint','Tint','Move left toward green or right toward magenta.'],
  ['look','color','Color intensity','Move right for stronger colors.'],
  ['look','glow','Glow','Soften the light around bright areas.',0],
  ['finish','sharp','Sharpen','Make fine edges clearer.',0],
  ['finish','vignette','Vignette','Move left to lighten the edges or right to darken them.']
]
function record(f,name,values,restore=false) {
  if (!restore && Object.keys(original).every(key=>values[key]===current(f)[key])) return false
  f.versions.push({name,values})
  return true
}
function change(name,patch) {
  if (record(frame,name,{...current(frame),...patch})) renderPrint(false)
}
function edit(frames,active=frames[0]) {
  queue=frames
  frame=active
  selection=null
  page('editor')
  $('filename').textContent=`FRAME ${frame.number}   /   ${frame.file}`
  $('paper').replaceChildren(...profiles[roll.mode].map(([name],i)=>new Option(name,i)))
  $('paper').value=current(frame).paper
  $('paper').onchange=()=>change('Paper · '+$('paper').selectedOptions[0].text,{paper:Number($('paper').value)})
  const bw=roll.mode==='bw'
  action('ring').hidden=bw
  for (const node of all('.sliders')) node.replaceChildren()
  for (const [group,key,label,hint,min=-100] of settings) {
    if (bw && ['warmth','tint','color'].includes(key)) continue
    const row=document.createElement('label')
    row.title=hint
    row.innerHTML=`${label}<output for="${key}">${current(frame)[key]}</output>
      <input type="range" id="${key}" aria-label="${label}" min="${min}" max="100" value="${current(frame)[key]}">`
    $(group).append(row)
    const input=$(key)
    input.oninput=()=>row.querySelector('output').value=input.value
    input.onchange=()=>change(label,{[key]:input.valueAsNumber})
  }
  $('controls').scrollTop=0
  renderPrint(false)
}
function renderPrint(asProof) {
  showingProof=asProof
  showPhoto($('photo'),frame,asProof?proof(frame):current(frame))
  $('photo').setAttribute('aria-label',`Frame ${frame.number}, ${asProof?'proof':'current print'}`)
  action('proof').textContent=asProof?'Show edit':'Show proof'
  const version=frame.versions.length-1
  const scope=queue.length===1?'One frame':queue.length+' keepers'
  $('hint').textContent=asProof?'Proof with the current orientation. Press Space to return to the print.':
    version ? `V${version} · ${frame.versions[version].name}. Press Space for the proof. Scroll down the panel for Finish and JPEG export.` :
    scope+'. Choose Test strip to compare brightness and contrast, or move a slider.'
}
function orient(name) {
  const labels={left:'Rotate left',right:'Rotate right',flip:'Flip horizontal',vertical:'Flip vertical'}
  const targets=selection || [frame]
  for (const f of targets) {
    let {q,mirror}=current(f)
    if (name==='flip'||name==='vertical') {
      q=((name==='flip'?0:2)-q+4)%4
      mirror=!mirror
    } else q=(q+(name==='right'?1:3))%4
    record(f,labels[name],{...current(f),q,mirror})
  }
  if (screen==='editor') renderPrint(false)
  else if (screen==='sheet') sheet()
  else viewer()
}

// Keep intermediate picks out of the frame history until the last round.
function compare(kind,base=current(frame),round=0) {
  const name=action(kind).textContent
  const rounds=roll.mode==='bw'?4:6
  const options=[]
  const clamp=n=>Math.max(-100,Math.min(100,n))
  let hint
  if (kind==='pick') {
    const axis=round%(rounds/2)
    const key=['density','contrast','warmth'][axis]
    const delta=round<rounds/2?30:15
    const labels=[['Lighter','Current','Darker'],['Softer','Current','Harder'],['Cooler','Current','Warmer']][axis]
    hint=`Choose a print   ·   ${round+1} of ${rounds}`
    labels.forEach((label,i)=>options.push([label,{...base,[key]:clamp(base[key]+(i-1)*delta)}]))
  } else {
    const strip=kind==='strip'
    const [a,b]=strip?['density','contrast']:['warmth','tint']
    hint=strip?'Density across   /   Contrast down from hard to soft':'Warmth across   /   Tint down from magenta to green'
    const sign=n=>n<0?String(n):'+'+n
    for (const y of [30,0,-30]) for (const x of [-30,0,30]) {
      const label=x||y?sign(x)+'   /   '+sign(y):'Current'
      options.push([label,{...base,[a]:clamp(base[a]+x),[b]:clamp(base[b]+y)}])
    }
  }
  modal(name,'choices',`<div class="mono" aria-live="polite">${hint}</div><div class="choices"></div>`)
  for (const [label,values] of options) {
    const button=document.createElement('button')
    button.innerHTML='<span class="photo"></span>'+label
    showPhoto(button.firstChild,frame,values)
    button.onclick=()=>{
      if (kind==='pick' && round+1<rounds) return compare(kind,values,round+1)
      dialog.close()
      if (record(frame,name,values)) edit(queue,frame)
    }
    find('.choices').append(button)
  }
  if (round) find('.choices button:nth-child(2)').focus({preventScroll:true})
}
function historyDialog() {
  const versions=frame.versions
  modal('Compare Prints','history','<div class="pair"></div>')
  for (const side of ['Left','Right']) {
    const col=document.createElement('div')
    col.className='version'
    col.innerHTML=`<select aria-label="${side} version"></select><div class="photo"></div>
      <button class="edge">Restore this version</button>`
    const select=col.querySelector('select')
    versions.forEach((v,i)=>select.add(new Option('V'+i+'   '+v.name,i)))
    select.selectedIndex=side==='Left'?0:versions.length-1
    select.onchange=()=>showPhoto(col.querySelector('.photo'),frame,versions[select.selectedIndex].values)
    select.onchange()
    col.querySelector('button').onclick=()=>{
      const i=select.selectedIndex
      record(frame,'Restored V'+i,versions[i].values,true)
      dialog.close()
      edit(queue,frame)
    }
    find('#body .pair').append(col)
  }
}
function jpeg() {
  const file='Safelight-'+frame.number+'.jpg'
  modal('Save','save',`<div class="photo sample"></div>
    <label>Save As<input id="saveName" form="actions" value="${file}" required></label>
    <p>Pictures · JPEG</p>
    <p>This preview simulates the save. The Mac app saves the current print at full size without review marks.</p>`,
    'Save',()=>{
      const name=$('saveName').value.trim()
      if (!name) return false
      notice('Simulated save · '+(/\.jpg$/i.test(name)?name:name+'.jpg'))
    })
  showPhoto(find('.sample'),frame,current(frame))
  $('saveName').focus()
  $('saveName').select()
}

function archive() {
  page('archive','Choose a sample roll. The black-and-white roll hides the color controls.')
  $('rolls').replaceChildren()
  for (const r of Object.values(rolls)) {
    const card=document.createElement('button')
    card.innerHTML='<span class="photo"></span><span class="name"></span><span class="mono"></span><span></span>'
    showPhoto(card.firstChild,r.frames[0])
    card.children[1].textContent=r.title
    card.children[2].textContent=r.film+'   /   '+r.camera
    card.children[3].textContent=`${r.frames.length} frames · ${r.frames.filter(f=>f.mark==='keep').length} keepers · ${r.frames.filter(f=>!f.mark).length} unreviewed`
    card.onclick=()=>{
      roll=r
      frame=r.frames[0]
      filter='all'
      recent=selection=null
      marks=true
      startReview()
    }
    $('rolls').append(card)
  }
}
function rollInfo() {
  find('#roll [data-kind='+roll.mode+']').click()
  const fields=all('#metadata input')
  const keys=['title','date','film','camera','lens','notes']
  fields.forEach((input,i)=>input.value=roll[keys[i]])
  $('metadata').onsubmit=e=>{
    e.preventDefault()
    fields.forEach((input,i)=>roll[keys[i]]=input.value.trim()||(!i?roll.title:''))
    $('roll').close()
    sheet()
  }
  $('roll').showModal()
}

const labels={all:'All','':'Unreviewed',keep:'Keepers',reject:'Rejected'}
function sheet() {
  const list=visible(), kept=keepers(), left=remaining()
  if (list.length && !list.includes(frame)) frame=list[0]
  if (!list.length) selection=null
  page('sheet',selection?'Select frames to rotate, flip or clear their marks.':
    !list.length?'Choose All to see the full roll.':
    !kept.length?'Use the arrow below any thumbnail to edit one frame.':
    'Choose Edit Keepers, or use the arrow below any thumbnail to edit one frame.')
  $('rollName').textContent=roll.title
  action('keepers').hidden=!kept.length || !!selection
  action('review').hidden=!left.length || !!selection
  action('keepers').classList.toggle('primary',!left.length)
  action('keepers').innerHTML='Edit Keepers'+(left.length?'':icon('arrow-dark'))
  action('review').className='primary'
  action('review').innerHTML=(left.length===roll.frames.length?'Start':'Continue')+' Guided Review'+icon('arrow-dark')
  if (selection) {
    const count=[...selection].filter(f=>f.mark).length
    $('filters').innerHTML=`<button data-action="all">${selection.size===list.length?'Deselect All':'Select All'}</button>
      <span class="mono">${selection.size?selection.size+' selected':'Select frames'}</span>${spacer}
      ${count?'<button data-action="clear">'+icon('erase')+(count===1?'Clear Mark':'Clear Marks')+'</button>'+divider:''}
      <div class="row orientation">${orientation}</div>${divider}<button class="edge" data-action="done">Done</button>`
    for (const b of all('#filters .orientation button')) b.disabled=!selection.size
  } else {
    $('filters').innerHTML=Object.entries(labels).map(([key,label])=>{
      const n=roll.frames.filter(f=>key==='all'||key===f.mark).length
      return `<button data-filter="${key}" aria-pressed="${filter===key}">${label}<span>${n}</span></button>`
    }).join('')+spacer+(list.some(f=>f.mark)?
      `<button data-action="marks">${icon('eye')}${marks?'Hide':'Show'} Marks</button>${divider}`:'')+
      (list.length?'<button data-action="select">Select</button>':'')
  }
  $('grid').replaceChildren()
  if (!list.length) {
    const message={'':'Every frame has a mark.',keep:'No keepers yet.',reject:'No rejected frames.'}[filter]
    $('grid').innerHTML=`<div id="empty"><h2>${message}</h2><button class="edge" data-filter="all">Show All Frames</button></div>`
  }
  for (const f of list) {
    const tile=document.createElement('article')
    tile.className='tile'+(selection?' selecting':'')
    tile.dataset.number=f.number
    const label='Frame '+f.number
    tile.innerHTML=`<button class="photo" data-action="open" title="${f.file}" aria-label="${label}"></button>
      <div class="row caption"><span class="index">${f.number}</span></div>`
    const photo=tile.querySelector('.photo')
    showPhoto(photo,f,proof(f),marks)
    if (selection) photo.setAttribute('aria-pressed',selection.has(f))
    else {
      const caption=tile.querySelector('.caption')
      if (f.mark==='reject') {
        caption.insertAdjacentHTML('beforeend',tool('note',f.note?'Edit note':'Add note'))
        if (f.note) {
          caption.lastChild.classList.add('written')
          caption.lastChild.title=f.note
        }
      }
      const change=f.mark==='reject'?tool('keep','Keep (K)','check'):tool('reject','Reject (X)','x')
      caption.insertAdjacentHTML('beforeend',spacer+change+(f.mark?tool('clear','Clear Mark','erase'):tool('keep','Keep (K)','check'))+
        tool('edit','Edit Frame '+f.number,'arrow'))
    }
    $('grid').append(tile)
  }
}
function focusThumb() {
  find(`[data-number="${frame.number}"] .photo`)?.focus()
}
function viewer() {
  page('viewer')
  $('viewer').classList.toggle('guided',guided)
  const list=guided?roll.frames:visible()
  const name=`Frame ${frame.number} of ${roll.frames.length}`
  $('counter').textContent=guided?roll.title:name
  const back=find('#viewer header button')
  back.innerHTML=guided?icon('back')+'All rolls':icon('back')+'Contact Sheet'
  back.dataset.action=guided?'archive':'sheet'
  const bar=find('#viewer header .orientation')
  bar.innerHTML=guided?'<button data-action="sheet">'+icon('grid')+'Contact Sheet</button>':orientation
  find('#viewer header').hidden=find('#viewer footer').hidden=zoomed
  $('markActions').hidden=zoomed||!frame.mark
  const note=find('#markActions button')
  note.hidden=frame.mark!=='reject'
  note.textContent=frame.note?'Edit Note…':'Add Note…'
  $('loupe').setAttribute('aria-label',guided?'Enlarge proof':'Return to contact sheet')
  showPhoto($('loupe'),frame)
  for (const key of ['prev','next']) {
    find('#viewer [data-action='+key+']').disabled=list.length===1||(!guided&&frame===(key==='prev'?list[0]:list.at(-1)))
  }
  action('skip').hidden=action('undo').hidden=$('counts').hidden=!guided
  action('undo').disabled=!roll.undo.length
  $('counts').innerHTML=`${name}<small>${keepers().length} kept · ${roll.frames.filter(f=>f.mark==='reject').length} rejected · ${remaining().length} left</small>`
  displayDecision(frame.mark)
}
function startReview() {
  filter='all'
  selection=null
  zoomed=false
  const left=remaining()
  if (!left.length) return sheet()
  if (!left.includes(frame)) frame=nextIn(left,frame)
  guided=true
  viewer()
}
function openFrame() {
  if (selection) {
    if (selection.has(frame)) selection.delete(frame)
    else selection.add(frame)
    sheet()
    focusThumb()
  } else {
    guided=zoomed=false
    viewer()
  }
}
function browse(n) {
  recent=null
  if (screen==='editor') {
    edit(queue,queue[(queue.indexOf(frame)+n+queue.length)%queue.length])
    return
  }
  const wrap=screen==='viewer'&&guided
  const list=wrap?roll.frames:visible()
  const i=list.indexOf(frame)+n
  if (!wrap && !list[i]) return
  frame=list[(i+list.length)%list.length]
  if (screen==='sheet') focusThumb()
  else viewer()
}
function decide(mark) {
  if (selection && mark) return
  const changes=[...(selection||[frame])].filter(f=>f.mark!==mark).map(f=>[f,f.mark])
  if (!changes.length) return
  roll.undo.push({changes,filter})
  frame=changes[0][0]
  for (const [f] of changes) f.mark=mark
  selection=null
  recent=mark==='reject'?frame:null
  if (screen==='viewer' && guided && mark) startReview()
  else {
    const list=visible()
    if (list.length && (!list.includes(frame)||!changes[0][1])) {
      frame=list.find(f=>f.number>frame.number)||list.at(-1)
    }
    if (screen==='viewer' && list.length) viewer()
    else sheet()
  }
  if (recent) notice('Frame '+recent.number+' rejected','<button data-action="recentNote">'+(recent.note?'Edit':'Add')+' Note…</button>')
}
function undo() {
  if (!roll.undo.length || selection) return
  const decision=roll.undo.pop()
  for (const [f,old] of decision.changes) f.mark=old
  frame=decision.changes[0][0]
  filter=decision.filter
  recent=null
  if (screen==='viewer') viewer()
  else sheet()
}
function noteDialog(f) {
  if (f?.mark!=='reject') return
  modal('Rejection Note','note',`<label>Why did you reject frame ${f.number}?<textarea id="reason"></textarea></label>`,'Save',()=>{
    f.note=$('reason').value.trim()
    if (screen==='sheet') sheet()
    else viewer()
  })
  $('reason').value=f.note
  $('reason').focus()
}

function printSheet() {
  modal('Print Sheet','print',`<div class="sheet-preview"></div>
    <label>Frames</label>
    <div class="pair switches"><button class="edge">All ${roll.frames.length}</button><button class="edge">Keepers ${keepers().length}</button></div>
    <button class="toggle" role="switch" aria-checked="true"><i></i>Grease marks</button>
    <p>The sheet shows proofs. Use Save full-size JPEG in the Darkroom for one edited print.</p>`,'Print…',()=>notice('Print preview only. No job sent.'))
  const [every,kept]=all('.switches button')
  const toggle=find('#body .toggle')
  function refresh(onlyKept) {
    every.setAttribute('aria-pressed',!onlyKept)
    kept.setAttribute('aria-pressed',onlyKept)
    toggle.hidden=onlyKept
    const paper=find('.sheet-preview')
    paper.replaceChildren()
    for (const f of (onlyKept?keepers():roll.frames)) {
      const cell=document.createElement('div')
      cell.innerHTML='<div class="photo"></div><span class="index">'+f.number+'</span>'
      showPhoto(cell.firstChild,f,proof(f),!onlyKept && toggle.getAttribute('aria-checked')==='true')
      paper.append(cell)
    }
  }
  kept.disabled=!keepers().length
  every.onclick=()=>refresh(false)
  kept.onclick=()=>refresh(true)
  toggle.onclick=()=>{
    toggle.setAttribute('aria-checked',toggle.getAttribute('aria-checked')!=='true')
    refresh(false)
  }
  refresh(false)
}

function walkthrough() {
  const steps=[
    ['Contact sheet','Choose Edit Keepers or use the arrow under one frame.',sheet],
    ['Print','Choose a paper. Compare brightness and contrast with Test strip.',()=>compare('strip')],
    ['Look and Finish','Adjust the print. Each slider release saves one change.',()=>{
      $('controls').scrollTop=$('controls').scrollHeight
      $('lookHeading').scrollIntoView({block:'nearest'})
    }],
    ['History & compare','Compare two versions. Restore either one as a new version.',historyDialog],
    ['Save full-size JPEG','Preview the export of this frame without review marks.',jpeg]
  ]
  modal('Editing Flow','guide',`<p>Try a step with the sample roll. The preview simulates print effects and saves no files.</p>
    <p>Choose All rolls for color or black and white. Reload to reset the samples.</p>
    <div id="steps"></div>`,'Close')
  steps.forEach(([title,text,go],i)=>{
    const b=document.createElement('button')
    b.className='step'
    b.innerHTML=`<span class="mono">0${i+1}</span><span class="spacer"><b>${title}</b><small>${text}</small></span>${icon('next')}`
    b.onclick=()=>{
      dialog.close()
      if (i && screen!=='editor') edit([frame])
      go()
    }
    $('steps').append(b)
  })
}
function keys() {
  const rows=[['Keep','K'],['Reject','X'],['Undo','Z'],['Rejection note','N'],['Rotate left','['],['Rotate right',']'],
    ['Flip horizontal','H'],['Flip vertical','V'],['Loupe','Space'],['Show proof in the Darkroom','Space']]
  modal('Keyboard Shortcuts','keys',rows.map(([label,key])=>`<div class="summary">${label}<span class="mono">${key}</span></div>`).join(''),'Close')
}
function feedback() {
  modal('Feedback','feedback','<label>What went wrong?<textarea id="feedbackNote"></textarea></label><p>This preview does not send or save a report.</p>','Save',()=>notice('Preview only. No report saved.'))
  $('feedbackNote').focus()
}
function menu(open) {
  $('menu').hidden=!open
  action('more').setAttribute('aria-expanded',open)
  if (open) find('#menu button').focus()
}
function filterBy(value) {
  filter=value
  recent=selection=null
  sheet()
}
const actions={
  archive,sheet,info:rollInfo, print:printSheet, guide:walkthrough, feedback, keys,
  prev:()=>browse(-1), next:()=>browse(1), proof:()=>renderPrint(!showingProof),
  history:historyDialog, jpeg, cancel:()=>find('dialog[open]').close(),
  more:()=>menu($('menu').hidden), marks:()=>{marks=!marks;sheet()},
  select:()=>{selection=new Set();sheet()}, done:()=>{selection=null;sheet()},
  all:()=>{selection=new Set(selection?.size===visible().length?[]:visible());sheet()},
  open:openFrame,edit:()=>edit([frame]),keepers:()=>edit(keepers()),
  review:startReview, skip:()=>{
    const other=remaining().filter(f=>f!==frame)
    if (!other.length) return sheet()
    frame=nextIn(other,frame)
    viewer()
  },
  zoom:()=>{if (guided) {zoomed=!zoomed;viewer()} else sheet()},
  note:()=>noteDialog(frame),recentNote:()=>noteDialog(recent),
  keep:()=>decide('keep'),reject:()=>decide('reject'),clear:()=>decide(''),undo
}
function run(name) {
  if (['left','right','flip','vertical'].includes(name)) orient(name)
  else if (['strip','ring','pick'].includes(name)) compare(name)
  else actions[name]()
}
document.addEventListener('click',e=>{
  const b=e.target.closest('button')
  if (!e.target.closest('[data-action=more]')) menu(false)
  if (!b || b.disabled) return
  if (b.hasAttribute('data-filter')) return filterBy(b.dataset.filter)
  if (!b.dataset.action) return
  const tile=b.closest('.tile')
  if (tile) frame=roll.frames[Number(tile.dataset.number)-1]
  run(b.dataset.action)
})
$('grid').onfocusin=e=>{
  const tile=e.target.closest('.tile')
  if (tile) frame=roll.frames[Number(tile.dataset.number)-1]
}
document.addEventListener('keydown',e=>{
  if (find('dialog[open]')||e.target.matches('input:not([type=range]),textarea,select')) return
  if (!$('menu').hidden) {
    const items=all('#menu button')
    if (e.key==='Escape') {menu(false);action('more').focus()}
    else if (['ArrowDown','ArrowUp','Tab'].includes(e.key)) {
      e.preventDefault()
      const offset=e.shiftKey||e.key==='ArrowUp'?-1:1
      items[(items.indexOf(document.activeElement)+offset+items.length)%items.length].focus()
    }
    return
  }
  const key=e.key.toLowerCase()
  if ((e.metaKey||e.ctrlKey)&&key==='a'&&screen==='sheet'&&visible().length) {
    e.preventDefault()
    selection=new Set(visible())
    return sheet()
  }
  if (e.metaKey||e.ctrlKey||e.altKey||screen==='archive') return
  const rotate={'[':'left',']':'right',h:'flip',v:'vertical'}
  const shortcuts={k:'keep',x:'reject',z:'undo',n:recent?'recentNote':'note',arrowleft:'prev',arrowright:'next','?':'keys'}
  if (key==='escape') {
    if (zoomed && screen==='viewer') actions.zoom()
    else if (screen==='viewer'||selection) actions.done()
    else $('toast').hidden=true
    return
  }
  if (screen==='sheet'&&!visible().length&&!['z','n','?'].includes(key)) return
  let name=rotate[key] || (screen!=='editor' && shortcuts[key])
  if (key===' ') {
    if (screen!=='editor' && e.target.matches('button:not(.photo)')) return
    name=screen==='editor'?'proof':screen==='viewer'?'zoom':'open'
  }
  if (!name || e.repeat && !key.startsWith('arrow')) return
  e.preventDefault()
  run(name)
})

function start() {
  const route=location.hash.slice(1)
  if (dialog.open) dialog.close()
  if ($('roll').open) $('roll').close()
  roll=route==='bw'?rolls.bw:rolls.color
  frame=roll.frames[0]
  filter='all'
  selection=recent=null
  marks=true
  if (route==='sheet') return sheet()
  if (route==='archive') return archive()
  if (route==='review') {
    roll.frames[3].mark=''
    return startReview()
  }
  if (route==='single') return edit([roll.frames[1]])
  edit(keepers().length?keepers():[frame])
  if (route==='compare') {
    edit([roll.frames[2]])
    historyDialog()
  } else if (route==='finish') $('controls').scrollTop=$('controls').scrollHeight
  else if (['strip','pick','ring','guide','jpeg'].includes(route)) run(route)
}
window.addEventListener('hashchange',start)
start()
