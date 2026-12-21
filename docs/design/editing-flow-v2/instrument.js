const glyphs={
  clock:'M3 11a9 9 0 1 1 2 7M3 5v6h6M12 7v5l4 2',
  proof:'M3 5h18v14H3zM12 3v18M15 8l2-1m-2 5 4-4m-4 8 4-4m-1 5 1-1',
  papers:'m2 9 10-5 10 5-10 5zM2 13l10 5 10-5M2 17l10 5 10-5',
  strip:'M3 5h18v14H3zM8 5v14m4-14v14m4-14v14m2.5-12v10',
  pick:'M2 5h8v14H2zM14 5h8v14h-8zM16 12l1.5 1.5 2.5-3',
  ring:'M17 8a5 5 0 1 1-10 0 5 5 0 1 1 10 0M13 15a5 5 0 1 1-10 0 5 5 0 1 1 10 0M21 15a5 5 0 1 1-10 0 5 5 0 1 1 10 0',
  rotate:'M4 4v6h6M4 10a9 9 0 1 1 1 7M9 10h7v5H9z',
  grip:'M9 6h.1M15 6h.1M9 12h.1M15 12h.1M9 18h.1M15 18h.1',
  minus:'M5 12h14',close:'M6 6l12 12M18 6 6 18',
  reset:'M4 4v6h6M4 10a8 8 0 1 1 1 6',
  recenter:'M4 12a8 8 0 1 1 16 0 8 8 0 1 1-16 0M12 2v4m0 12v4M2 12h4m12 0h4M11 12h2',
  Print:'M12 3a9 9 0 1 1 0 18 9 9 0 1 1 0-18M12 3v18M15 6v12m3-10v8',
  Color:'M12 3C9 7 5 11 5 15a7 7 0 0 0 14 0c0-4-4-8-7-12zM9 15a3 3 0 0 0 3 3',
  Finish:'M10 4q0 9 8 9-8 0-8 9 0-9-8-9 8 0 8-9zM19 2v6m-3-3h6'
}
const glyph=name=>`<svg viewBox="0 0 24 24" aria-hidden="true"><path d="${glyphs[name]}"/></svg>`
for (const el of all('[data-glyph]')) el.innerHTML=glyph(el.dataset.glyph)

const unit=$('unit'),desk=$('desk'),tape=$('tape')
const categories={Print:['density','contrast'],Color:['warmth','tint','color'],Finish:['glow','sharp','vignette']}
const dialLabels={density:'Density',color:'Intensity',sharp:'Sharpen'}
const setting=key=>settings.find(s=>s[1]===key)
const label=key=>dialLabels[key]||setting(key)[2]
const minimum=key=>setting(key)[4]??-100
const groupOf=key=>Object.keys(categories).find(g=>categories[g].includes(key))
const signed=n=>n<0?'−'+(-n):n>0?'+'+n:'0'
const bound=(n,min,max)=>Math.max(min,Math.min(max,n))
const positions={}
let layout, active='color', fine=false, folded=false, popup, drag, preview
const available=key=>roll.mode==='color'||groupOf(key)!=='Color'
const wide=()=>desk.clientWidth>=760 && desk.clientHeight>=450 && desk.clientWidth>desk.clientHeight*1.18
const scaleVisible=()=>layout!=='toolbar'||fine
function transitionTools(update){
  const before=unit.getBoundingClientRect()
  update()
  if(!unit.animate||matchMedia('(prefers-reduced-motion: reduce)').matches) return
  const after=unit.getBoundingClientRect()
  const dx=before.x+before.width/2-after.x-after.width/2
  const dy=before.y+before.height/2-after.y-after.height/2
  const scale=bound(before.width/after.width,.78,1.12)
  unit.animate([{transform:`translate(${dx}px,${dy}px) scale(${scale})`,opacity:.65},{transform:'none',opacity:1}],
    {duration:190,easing:'cubic-bezier(.18,.72,.24,1)'})
}

function edit(frames,selected=frames[0]){
  closePopup()
  queue=frames
  frame=selected
  selection=null
  page('editor')
  $('title').textContent=roll.title
  $('filename').textContent='FRAME '+frame.number
  $('filename').title=frame.file
  action('next').hidden=action('prev').hidden=frames.length<2
  action('ring').hidden=roll.mode==='bw'
  if (!available(active)) active='density'
  drawTools()
  renderPrint(false)
}

function renderPrint(asProof){
  showingProof=asProof
  showPhoto($('photo'),frame,asProof?proof(frame):current(frame))
  $('photo').setAttribute('aria-label',`Frame ${frame.number}, ${asProof?'proof':'current print'}`)
  $('flag').hidden=!asProof
  action('proof').setAttribute('aria-pressed',asProof)
  action('proof').setAttribute('aria-label',asProof?'Show print (Space)':'Show proof (Space)')
  $('stock').textContent=profiles[roll.mode][current(frame).paper][0]
  place()
  syncValues(current(frame))
}

function chooseLayout(name){
  closePopup()
  layout=name
  folded=fine=false
  $('editor').dataset.mode=name
  for(const b of all('[data-layout]')) b.setAttribute('aria-pressed',b.dataset.layout===name)
  if(screen==='editor') drawTools()
}
function chooseSetting(key){
  closePopup()
  const opening=layout==='toolbar'&&!fine
  active=key
  fine=true
  folded=false
  if(opening) transitionTools(drawTools)
  else drawTools()
  if(showingProof) renderPrint(false)
  tape.focus({preventScroll:true})
}
function drawTools(){
  const group=groupOf(active)
  $('groups').innerHTML=Object.keys(categories).filter(g=>available(categories[g][0])).map(g=>
    `<button data-group="${g}" aria-pressed="${layout==='bench'&&group===g}">${glyph(g)}${g}</button>`).join('')
  $('choices').innerHTML=categories[group].map(k=>
    `<button data-key="${k}" aria-pressed="${k===active}">${k==='density'?'Print Density':k==='color'&&layout==='enlarger'?'Color Intensity':label(k)}</button>`).join('')
  $('dials').innerHTML=settings.filter(([,k])=>available(k)).map(([,k,title])=>
    `<button data-key="${k}" aria-pressed="${k===active}" aria-label="${title}">
      <span class="knob"><i></i></span><span>${label(k)}<output></output></span></button>`).join('')
  const ticks=[]
  for(let n=minimum(active);n<=100;n+=2){
    ticks.push(`<span style="left:${n*5}px" class="${n%10?'':'major'}">${n%10?'':signed(n)}</span>`)
  }
  $('ticks').innerHTML=ticks.join('')
  tape.dataset.setting=active
  tape.setAttribute('aria-label',setting(active)[2])
  tape.setAttribute('aria-valuemin',minimum(active))
  $('help').textContent=setting(active)[3]
  $('precision').hidden=!scaleVisible()
  $('return').hidden=layout!=='toolbar'
  $('tools').hidden=layout==='toolbar'&&fine
  syncValues(current(frame))
  place()
}
function syncValues(values){
  const n=values[active]
  $('ticks').style.transform=`translateX(${-n*5}px)`
  tape.setAttribute('aria-valuenow',n)
  $('zero').innerHTML=signed(n)+glyph('reset')
  $('zero').setAttribute('aria-label','Reset '+setting(active)[2].toLowerCase()+' to '+original[active])
  for(const b of all('#dials button')){
    const k=b.dataset.key,v=values[k]
    b.style.setProperty('--angle',(270*(v-minimum(k))/(100-minimum(k))-135)+'deg')
    b.querySelector('output').value=signed(v)
  }
}
function unfold(){
  folded=false
  place()
}
function place(){
  if(screen!=='editor') return
  unit.classList.toggle('folded',folded)
  $('mini').hidden=!folded
  const w=desk.clientWidth,h=desk.clientHeight
  const panel=layout==='enlarger', dock=layout==='bench'
  const compact=panel&&!wide()
  unit.classList.toggle('compact',compact)
  const uw=unit.offsetWidth,uh=unit.offsetHeight
  const pos=positions[layout]
  const x=pos?pos.x*w-uw/2:panel&&!compact?w-uw-24:(w-uw)/2
  const y=pos?pos.y*h-uh/2:panel&&!compact?(h-uh)/2:h-uh-(dock?0:15)
  unit.style.left=bound(x,6,w-uw-6)+'px'
  unit.style.top=bound(y,6,h-uh-6)+'px'
  const side=panel&&!compact&&!pos&&!folded
  const bottom=!side&&(!pos||dock||folded)
  $('easel').style.right=side?uw+24+'px':'0'
  const reserve=folded?56:layout==='toolbar'?Math.max(122,uh+16):uh+(dock?0:16)
  $('easel').style.bottom=bottom?Math.min(reserve,Math.max(h-130,0))+'px':'0'
  if(popup) positionPopup()
}
function move(x,y){
  positions[layout]={x:x/desk.clientWidth,y:y/desk.clientHeight}
  place()
}
function fold(){
  closePopup()
  folded=true
  place()
  $('mini').focus({preventScroll:true})
}
$('mini').onclick=()=>transitionTools(unfold)
$('fold').onclick=()=>transitionTools(fold)
$('recenter').onclick=()=>{delete positions[layout];unfold()}
$('return').onclick=()=>{fine=false;transitionTools(drawTools);find(`[data-group="${groupOf(active)}"]`).focus()}
$('zero').onclick=()=>change(setting(active)[2],{[active]:original[active]})
$('editor').addEventListener('click',e=>{
  const b=e.target.closest('button')
  if(!b) return
  const {key,group,layout:name}=b.dataset
  if(name) chooseLayout(name)
  if(key) chooseSetting(key)
  if(group) chooseSetting(group===groupOf(active)?active:categories[group][0])
})
new ResizeObserver(place).observe(desk)

const triggers={turn:'transform',picker:'paper',extra:'options'}
function positionPopup(){
  if(popup==='extra') return
  const anchor=$(triggers[popup]).getBoundingClientRect()
  const box=desk.getBoundingClientRect()
  const p=$(popup), top=anchor.top-box.top, below=box.bottom-anchor.bottom
  const above=top>below
  p.style.maxHeight=Math.max(100,Math.max(top,below)-20)+'px'
  p.style.top=(above?top-p.offsetHeight-8:anchor.bottom-box.top+8)+'px'
  p.style.left=bound(anchor.left-box.left+anchor.width/2-p.offsetWidth/2,6,box.width-p.offsetWidth-6)+'px'
}
function clearPreview(){
  if(preview==null) return
  preview=null
  renderPrint(showingProof)
}
function closePopup(focus=false){
  if(!popup) return
  const anchor=$(triggers[popup])
  $(popup).hidden=true
  anchor.setAttribute('aria-expanded',false)
  popup=null
  clearPreview()
  if(focus) anchor.focus({preventScroll:true})
}
function openPopup(name){
  const wasOpen=popup===name
  closePopup()
  if(wasOpen) return
  popup=name
  if(name==='picker'){
    if(showingProof) renderPrint(false)
    const stocks=$('stocks')
    stocks.replaceChildren()
    const list=profiles[roll.mode], chosen=current(frame).paper
    const papers=roll.mode==='bw'?1:4
    for(const [i,[title]] of list.entries()){
      if(i===0||i===papers||i===11){
        const heading=document.createElement('div')
        heading.className='mono'
        heading.textContent=i===0?'Digital':i===11?'Film':'Photographic paper'
        stocks.append(heading)
      }
      const b=document.createElement('button')
      b.innerHTML=`<span class="photo"></span>${title}${i===chosen?spacer+icon('check'):''}`
      const values={...current(frame),paper:i}
      b.setAttribute('aria-pressed',i===chosen)
      showPhoto(b.firstChild,frame,values)
      b.onpointerenter=b.onfocus=()=>{
        preview=i
        showPhoto($('photo'),frame,values)
      }
      b.onclick=()=>{
        closePopup(true)
        record(frame,'Paper · '+title,values)
        renderPrint(false)
      }
      stocks.append(b)
    }
    stocks.onpointerleave=clearPreview
  }
  $(name).hidden=false
  $(triggers[name]).setAttribute('aria-expanded',true)
  positionPopup()
  const initial=name==='picker'?find('#stocks [aria-pressed=true]'):$(name).querySelector('button')
  initial.focus({preventScroll:true})
  if(name==='picker') $('stocks').scrollTop=initial.offsetTop-$('stocks').offsetTop-$('stocks').clientHeight/2+initial.offsetHeight/2
}
for(const [key,id] of Object.entries(triggers)) $(id).onclick=()=>openPopup(key)
find('#picker button').onclick=()=>closePopup(true)
document.addEventListener('click',e=>{
  $('tip').hidden=true
  if(!popup || $(triggers[popup]).contains(e.target)) return
  if(e.target.closest('[data-action]')||!$(popup).contains(e.target)) closePopup()
},true)

function beginDrag(e){
  if(e.button!==0||drag) return
  const target=e.target.closest('#grip,#mini,#tape,#dials button')
  if(!target) return
  unit.getAnimations().forEach(animation=>animation.finish())
  closePopup()
  $('tip').hidden=true
  const moving=target.id==='grip'||target.id==='mini'
  const key=target.dataset.key||active
  const box=unit.getBoundingClientRect()
  drag={target,moving,key,x:e.clientX,y:e.clientY,value:current(frame)[key],
    left:box.left-desk.offsetLeft+box.width/2,top:box.top-desk.offsetTop+box.height/2}
  target.setPointerCapture(e.pointerId)
  if(!moving&&showingProof) renderPrint(false)
}
function trackDrag(e){
  if(!drag) return
  const {target,moving,x,y,key,value,left,top}=drag
  const dx=e.clientX-x,dy=e.clientY-y
  if(!drag.moved&&Math.hypot(dx,dy)<3) return
  drag.moved=true
  if(moving) return move(left+dx,top+dy)
  const delta=target===tape?-dx/5:(dx-dy)/1.5
  drag.next=bound(value+Math.round(delta),minimum(key),100)
  const values={...current(frame),[key]:drag.next}
  syncValues(values)
  showPhoto($('photo'),frame,values)
}
function endDrag(e){
  if(!drag) return
  const {target,key,moved,next}=drag
  drag=null
  if(e.type==='pointercancel') return renderPrint(showingProof)
  if(moved){
    if(next!=null){
      change(setting(key)[2],{[key]:next})
      if(key!==active) chooseSetting(key)
    }
    target.addEventListener('click',preventClick,{capture:true,once:true})
    setTimeout(()=>target.removeEventListener('click',preventClick,true),0)
  } else if(target===tape){
    const rect=tape.getBoundingClientRect()
    stepScale(Math.round((e.clientX-rect.left-rect.width/2)/5))
  }
}
function preventClick(e){e.stopImmediatePropagation()}
function stepScale(by){
  change(setting(active)[2],{[active]:bound(current(frame)[active]+by,minimum(active),100)})
}
unit.addEventListener('pointerdown',beginDrag)
unit.addEventListener('pointermove',trackDrag)
unit.addEventListener('pointerup',endDrag)
unit.addEventListener('pointercancel',endDrag)
document.addEventListener('keydown',e=>{
  if(screen!=='editor'||find('dialog[open]')) return
  const key=e.key
  if(drag) return e.preventDefault()
  if(popup){
    const items=Array.from($(popup).querySelectorAll('button'))
    const index=items.indexOf(document.activeElement)
    if(key==='Escape') closePopup(true)
    else if(['Tab','ArrowDown','ArrowUp'].includes(key)){
      items[(index+(key==='ArrowUp'||e.shiftKey?-1:1)+items.length)%items.length].focus()
    } else if(key===' ') document.activeElement.click()
    else if(key==='Enter') return
    e.preventDefault()
    return
  }
  const dx=Number(key==='ArrowRight')-Number(key==='ArrowLeft')
  const dy=Number(key==='ArrowDown')-Number(key==='ArrowUp')
  if(key==='Escape'){
    if(layout==='toolbar'&&fine&&!folded) $('return').click()
    else if(folded) unfold()
    else fold()
  } else if((dx||dy)&&e.target===$('grip')){
    move(unit.offsetLeft+unit.offsetWidth/2+dx*16,unit.offsetTop+unit.offsetHeight/2+dy*16)
  } else if((dx||dy)&&e.target===tape){
    stepScale((dx-dy)*(e.shiftKey?10:1))
  } else if(dx&&queue.length>1) browse(dx)
  else return
  e.preventDefault()
},true)

function tip(e){
  const b=e.target.closest('button[aria-label]')
  if(!b||drag||b.closest('#dials')||b===action('sheet')||b.closest('#picker')) return
  const t=$('tip'),r=b.getBoundingClientRect()
  t.textContent=b.getAttribute('aria-label')
  t.hidden=false
  t.style.top=(r.top>55?r.top-t.offsetHeight-6:r.bottom+6)+'px'
  t.style.left=bound(r.left+r.width/2-t.offsetWidth/2,6,innerWidth-t.offsetWidth-6)+'px'
}
$('editor').addEventListener('pointerover',e=>{if(e.pointerType==='mouse')tip(e)})
$('editor').addEventListener('focusin',e=>{if(e.target.matches(':focus-visible'))tip(e)})
for(const event of ['pointerout','focusout']) $('editor').addEventListener(event,()=>$('tip').hidden=true)

function loadStudy(){
  const hash=location.hash.slice(1)
  chooseLayout(['bench','enlarger'].includes(hash)?hash:'toolbar')
  start()
}
// The first keeper opens on a print with two edits and a protected proof.
const firstKeeper=rolls.color.frames[0]
record(firstKeeper,'Paper · Kodak Supra Endura',{...original,paper:9})
record(firstKeeper,'Color intensity',{...current(firstKeeper),color:-14})
window.addEventListener('hashchange',loadStudy)
loadStudy()
