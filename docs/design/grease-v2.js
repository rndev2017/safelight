// Stable pencil pressure and grain keep each mark recognizable across filters.
(() => {
  const grain = document.createElement('canvas')
  grain.width = grain.height = 256
  const texture = grain.getContext('2d')
  const paper = texture.createImageData(256, 256)
  let seed = 1827
  const random = () => ((seed = Math.imul(seed, 1664525) + 1013904223 >>> 0) / 4294967296)
  for (let i = 3; i < paper.data.length; i += 4) paper.data[i] = random() ** 6 * 245
  texture.putImageData(paper, 0, 0)
  window.drawGrease = (canvas, status, index) => {
    const {width:w, height:h} = canvas
    const ctx = canvas.getContext('2d')
    ctx.clearRect(0, 0, w, h)
    if (!w || !h || !['keep','reject'].includes(status)) return
    seed = Math.imul(index + 17, 18790367)
    const unit = Math.max(.45, Math.min(1.65, Math.sqrt(w * h) / 490))
    const drift = n => (random() - .5) * unit * n
    ctx.save()
    ctx.lineCap = 'round'
    ctx.lineJoin = 'round'
    function stroke(x, y, ex, ey, weight) {
      const len = Math.hypot(ex - x, ey - y)
      const a = (ex - x) / len, b = (ey - y) / len
      const arc = drift(status === 'keep' ? 12 : 42)
      const tilt = random() * 6, speed = random() * 8 + 4
      weight *= .88 + random() * .24
      const bend = drift(3)
      const points = []
      for (let i = 0; i <= 55; i++) {
        const t = i / 55
        const wave = Math.sin(t * Math.PI) * arc + Math.sin(t * speed + tilt) * unit * 1.6 + Math.sin(t * Math.PI * 2) * bend + drift(1.2)
        const pressure = (.83 + .21 * Math.sin(t * 9 + tilt) + .17 * random()) * Math.min(1, .6 + 9 * t, .18 + 7 * (1-t))
        points.push([x + a * t * len - b * wave, y + b * t * len + a * wave, pressure])
      }
      // Individual flecks follow the nib. Some catch the paper and leave a dry streak.
      for (let i = 0; i < 48; i++) {
        const offset = drift(weight), drag = drift(3)
        ctx.strokeStyle = ['#ff583c','#f7422b','#ff6349','#ff482d'][i % 4]
        ctx.lineWidth = unit * (.6 + random() * 1.6)
        ctx.globalAlpha = .16 + random() * .5
        const start = Math.floor(random() * 3), end = 55 - Math.floor(random() * 4)
        ctx.beginPath()
        for (let j = start; j <= end; j++) {
          const [px,py,p] = points[j]
          const d = offset * p + drag * (j / 55 - .5) + drift(.7)
          const skip = random() < .035 + .12 * Math.abs(offset / (unit * weight))
          ctx[skip ? 'moveTo' : 'lineTo'](px - b * d, py + a * d)
        }
        ctx.stroke()
      }
    }
    if (status === 'reject') {
      const x = () => w * (.025 + random() * .085)
      const y = () => h * (.03 + random() * .06)
      stroke(x(), y(), w - x(), h - y(), 12)
      stroke(w - x(), y(), x(), h - y(), 11)
    } else {
      const d = () => unit * (8 + random() * 11)
      const tip = () => unit * (3 + random() * 6)
      stroke(tip(), d(), w - tip(), d(), 9)
      stroke(w - d(), tip(), w - d(), h - tip(), 8)
      stroke(w - tip(), h - d(), tip(), h - d(), 9)
      stroke(d(), h - tip(), d(), tip(), 8)
    }
    ctx.globalCompositeOperation = 'destination-out'
    ctx.globalAlpha = 1
    ctx.fillStyle = ctx.createPattern(grain, 'repeat')
    ctx.fillRect(0, 0, w, h)
    ctx.restore()
  }
})()
