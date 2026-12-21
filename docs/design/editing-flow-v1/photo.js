// Profiles approximate the paper changes on the sample positives in this preview.
const digital = ['Digital (Adobe RGB)', 1, 1, 0]
const profiles = {
  color: [
    digital,
    ['Digital (Frontier)', 1.10, 1.12, 0],
    ['Digital (Nikon Scan)', 1.16, 1.02, -4],
    ['Digital (Pakon)', .96, 1.08, 7],
    ['Fujicolor Crystal Archive', 1.04, 1.1, -7],
    ['Fujicolor Crystal Archive HD', 1.13, 1.2, -6],
    ['Kodak Ektacolor Edge', 1.06, 1.07, 6],
    ['Kodak Endura Premier', 1.12, 1.15, 3],
    ['Kodak Portra Endura', .92, .93, 8],
    ['Kodak Supra Endura', 1.1, 1.18, 4],
    ['Kodak Ultra Endura', 1.16, 1.28, 4],
    ['Kodak Vision 2383', 1.2, .95, 10],
    ['Kodak Vision 2393', 1.3, 1.06, 9]
  ],
  bw: [
    digital,
    ['Foma Fomabrom Variant', 1.07], ['Foma Fomatone MG Classic', .91],
    ['Ilford Multigrade FB Classic', 1.14], ['Ilford Multigrade RC', 1.04],
    ['Kodak Polycontrast IV RC', .96], ['Kodak Polymax II RC', 1.09]
  ]
}
const original = {paper:0,density:0,contrast:0,warmth:0,tint:0,color:0,glow:0,sharp:25,vignette:0,q:0,mirror:false}
function makeRoll(title,film,mode,crops) {
  const frames = crops.map((crop,i)=>({
    mode, crop, number:String(i+1).padStart(2,'0'), file:'IMG_'+(1046+i)+'.CR3',
    mark:i===1?'reject':'keep', note:'', versions:[{name:'Original proof',values:original}]
  }))
  frames[2].versions.push(
    {name:'Print density',values:{...original,density:-26}},
    {name:'Contrast',values:{...original,density:-26,contrast:25}}
  )
  return {title,film,mode,frames,camera:'Leica M6',lens:'',date:'2026-08-03',notes:'',undo:[]}
}
const rolls = {
  color:makeRoll('Point Lobos','Kodak Ektar 100','color',[
    [3,3,762,505],[771,3,762,505],[3,515,762,506],[771,515,762,506]
  ]),
  bw:makeRoll('Seattle HP5','Ilford HP5 Plus','bw',[
    [182,136,2432,1614],[795,810,650,900],[1460,940,1050,704],[430,683,1410,935]
  ])
}
const current = frame => frame.versions.at(-1).values
function proof(frame) {
  const {q,mirror} = current(frame)
  return {...original,q,mirror}
}

let filterId = 0
function effect(frame,v) {
  const [,grade,saturation=1,warm=0] = profiles[frame.mode][v.paper]
  const chroma = frame.mode==='bw' ? 0 : saturation*(1+v.color/100)
  const contrast = grade*2**(v.contrast/115)
  const exposure = 2**(-v.density/100)
  const k = contrast*exposure, offset = .45*(1-contrast)*exposure
  const w = (v.warmth+warm)/250, t = v.tint/250
  const detail = (v.sharp-25)/65
  const glow = v.glow/220
  return `<feColorMatrix type="saturate" values="${chroma}"/>
    <feColorMatrix type="matrix" values="${k*(1+w*.5)} 0 0 0 ${offset}
      0 ${k*(1-t)} 0 0 ${offset} 0 0 ${k*(1-w)} 0 ${offset} 0 0 0 1 0" result="print"/>
    ${detail ? `<feGaussianBlur stdDeviation="1" edgeMode="duplicate" result="soft"/>
    <feComposite in="print" in2="soft" operator="arithmetic" k2="${1+detail}" k3="${-detail}" result="edges"/>` : ''}
    ${glow ? `<feGaussianBlur stdDeviation="5" edgeMode="duplicate" result="blur"/>
    <feComponentTransfer><feFuncA type="linear" slope="${glow}"/></feComponentTransfer>
    <feBlend in2="${detail?'edges':'print'}" mode="screen"/>` : ''}`
}

function showPhoto(target,frame,values=proof(frame),marks=false) {
  const color = frame.mode==='color'
  const source = color ? 'editing-flow-v1/point-lobos.webp' : '../media/0680.webp'
  const [x,y,width,height] = frame.crop, aspect = width/height
  const odd = values.q%2
  const id = 'print'+ ++filterId
  const ink = values.vignette>0 ? '0,0,0' : '255,255,255'
  const shade = Math.abs(values.vignette)/170
  const transform = `translate(-50%,-50%) rotate(${90*values.q}deg) scaleX(${values.mirror?-1:1})`
  target.innerHTML = `<span class="image" style="--ratio:${odd?1/aspect:aspect}">
    <svg width="0" height="0" aria-hidden="true" style="position:absolute">
      <filter id="${id}" color-interpolation-filters="sRGB">${effect(frame,values)}</filter>
    </svg>
    <span class="crop" style="width:${odd?100*aspect:100}%;height:${odd?100/aspect:100}%;transform:${transform};filter:url(#${id})">
      <img src="${source}" alt="" draggable="false" style="width:${100*(color?1536:3436)/width}%;left:${-100*x/width}%;top:${-100*y/height}%">
    </span>
    <span class="shade" style="background:radial-gradient(ellipse farthest-corner,transparent 30%,rgba(${ink},${shade}))"></span>
  </span>`
  if (marks && frame.mark) {
    const canvas=document.createElement('canvas')
    canvas.width=600
    canvas.height=Math.round(600/(odd?1/aspect:aspect))
    drawGrease(canvas,frame.mark,Number(frame.number)-1)
    target.firstChild.append(canvas)
  }
}
