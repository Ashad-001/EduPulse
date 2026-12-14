// Scroll ranges from Figma Public / Motion & responsive handoff (23:1145).
export function poseAt(progress) {
  const p = Math.max(0, Math.min(1, progress))
  const ranges = [[.04, .21], [.29, .46], [.54, .71], [.79, .96]]
  for (let i = 0; i < ranges.length; i++) {
    const [start, end] = ranges[i]
    if (p <= start) return { from: i, to: i, mix: 0 }
    if (p < end) return { from: i, to: i + 1, mix: (p - start) / (end - start) }
  }
  return { from: 4, to: 4, mix: 0 }
}

const NUMBER = /-?\d*\.?\d+(?:e[-+]?\d+)?/gi

// Only bundled, trusted Figma SVGs are parsed; no uploaded or remote markup.
export function parseArtwork(svg) {
  const paths = [...svg.matchAll(/<path\b[^>]*\bd="([^"]+)"[^>]*>/g)].map(([, d]) => ({
    d, template: d.replace(NUMBER, '#'), numbers: d.match(NUMBER).map(Number),
  }))
  if (!paths.length) throw new Error('Evidence Thread asset has no paths')
  return paths
}

export function interpolatePath(from, to, mix) {
  if (mix === 0) return from.d
  if (mix === 1) return to.d
  // Figma may optimize equivalent paths into different command sequences.
  // Sample once in the browser, rather than interpolating incompatible tokens.
  return from.samples.map((point, i) => {
    const x = point.x + (to.samples[i].x - point.x) * mix
    const y = point.y + (to.samples[i].y - point.y) * mix
    return `${i ? 'L' : 'M'}${x.toFixed(2)} ${y.toFixed(2)}`
  }).join(' ') + (from.d.endsWith('Z') ? 'Z' : '')
}
