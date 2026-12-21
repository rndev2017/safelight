// Only the HTML study draws a title bar. Qt supplies the desktop window frame.
;(() => {
const $=id=>document.getElementById(id), all=q=>[...document.querySelectorAll(q)]
for(const panel of all('[data-window]')){
  const bar=document.createElement('div')
  bar.className='mac-title'
  bar.innerHTML='<button type="button" class="mac-close" aria-label="Close"></button><span></span>'
  const title=bar.querySelector('span')
  title.id=panel.id+'Title'
  title.textContent=panel.dataset.window
  panel.setAttribute('aria-labelledby',title.id)
  bar.querySelector('button').onclick=()=>panel.matches('dialog')?panel.close('cancel'):panel.reset()
  panel.prepend(bar)
}
const roll=$('roll')
roll.querySelector('.mac-body').insertAdjacentHTML('beforeend',`
      <div class="films" role="group" aria-label="Film type">
        <button type="button" aria-pressed="true" data-kind="color"><i class="chip"></i>Color</button>
        <button type="button" aria-pressed="false" data-kind="bw"><i class="chip bw"></i>B&amp;W</button>
      </div>
      <div class="fields">
        <label>Title<input value="Point Lobos"></label>
        <label>Date shot<input type="date" value="2026-08-03"></label>
        <div class="combo full"><label for="film">Film stock</label><input id="film" value="Kodak Ektar 100" placeholder="Search or enter a film stock"></div>
        <div class="combo"><label for="camera">Camera</label><input id="camera" value="Leica M6" placeholder="Search or enter a camera"></div>
        <div class="combo"><label for="lens">Lens</label><input id="lens" placeholder="Search or enter a lens"></div>
        <label class="full">Notes<input placeholder="Optional"></label>
      </div>
      <button type="button" class="toggle" role="switch" aria-checked="true" id="edge"><i></i>Detect frame edges automatically</button>
`)
let kind='color',stocks={color:'Kodak Ektar 100',bw:''}
const films=all('[data-kind]')
function choose(kindName){
  stocks[kind]=$('film').value
  kind=kindName
  $('film').value=stocks[kind]
  films.forEach(b=>b.setAttribute('aria-pressed',b.dataset.kind===kind))
}
for(const b of films){
  b.onclick=()=>choose(b.dataset.kind)
  b.onkeydown=e=>{
    if(!['ArrowLeft','ArrowRight'].includes(e.key))return
    const next=films[e.key==='ArrowLeft'?0:1]
    next.focus()
    next.click()
  }
}
$('edge').onclick=()=>$('edge').setAttribute('aria-checked',$('edge').getAttribute('aria-checked')!=='true')
$('roll').onreset=()=>{
  choose('color')
  stocks={color:'Kodak Ektar 100',bw:''}
  $('edge').setAttribute('aria-checked',true)
}
for(const key of ['film','camera','lens']){
  const field=$(key),list=document.createElement('div')
  list.className='options'
  list.hidden=true
  list.id=key+'List'
  list.setAttribute('role','listbox')
  field.after(list)
  field.setAttribute('role','combobox')
  field.setAttribute('aria-controls',list.id)
  field.setAttribute('aria-expanded',false)
  field.setAttribute('aria-autocomplete','list')
  let index=-1
  function close(){
    list.hidden=true
    field.setAttribute('aria-expanded',false)
    field.removeAttribute('aria-activedescendant')
  }
  function show(query=''){
    close()
    index=-1
    list.replaceChildren()
    const names=gear[key].filter(([name,type])=>(key!=='film'||type===kind)&&name.toLowerCase().includes(query.toLowerCase())).map(row=>row[0]).sort()
    for(const name of names){
      const row=document.createElement('div')
      row.id=key+'-'+list.childElementCount
      row.setAttribute('role','option')
      row.textContent=row.title=name
      row.onmousedown=e=>e.preventDefault()
      row.onclick=()=>{field.value=name;close()}
      list.append(row)
    }
    if(!names.length)return
    list.hidden=false
    list.scrollTop=0
    list.style.top='100%'
    list.style.bottom='auto'
    const bounds=field.closest('.mac-body').getBoundingClientRect(), box=field.getBoundingClientRect()
    const up=box.top-bounds.top, down=bounds.bottom-box.bottom
    const above=down<170 && up>down
    list.style.maxHeight=Math.min(240,Math.max(70,(above?up:down)-6))+'px'
    if(above){
      list.style.top='auto'
      list.style.bottom='42px'
    }
    field.setAttribute('aria-expanded',true)
  }
  field.onfocus=()=>{field.select();show()}
  field.onclick=()=>{if(list.hidden)show()}
  field.onblur=close
  field.oninput=()=>show(field.value)
  field.onkeydown=e=>{
    if(e.key==='Escape'&&!list.hidden){e.preventDefault();close();return}
    if(e.key==='Enter'&&!list.hidden){
      e.preventDefault()
      if(index>=0)list.children[index].click()
      close()
      return
    }
    if(!['ArrowUp','ArrowDown'].includes(e.key))return
    e.preventDefault()
    if(list.hidden)show()
    if(!list.childElementCount)return
    index=Math.max(0,Math.min(list.childElementCount-1,index+(e.key==='ArrowUp'?-1:1)))
    Array.from(list.children).forEach((row,i)=>row.setAttribute('aria-selected',i===index))
    field.setAttribute('aria-activedescendant',list.children[index].id)
    list.children[index].scrollIntoView({block:'nearest'})
  }
}
})()
