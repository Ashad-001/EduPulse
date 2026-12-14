export function scheduleDateOffset(day, delta) {
  const date = new Date(day + 'T00:00:00Z')
  date.setUTCDate(date.getUTCDate() + delta)
  return date.toISOString().slice(0, 10)
}

const minute = value => Number(value.slice(11, 13)) * 60 + Number(value.slice(14, 16))

export function scheduleSegments(rows, dates) {
  return dates.flatMap(date => {
    const segments = rows.flatMap(row => {
      const start = row.starts_at.slice(0, 10)
      const end = row.ends_at.slice(0, 10)
      if (date < start || date > end) return []
      const from = date === start ? minute(row.starts_at) : 0
      let to = date === end ? minute(row.ends_at) : 1440
      if (date === end && /[1-9]/.test(row.ends_at.slice(17).split(/[+Z-]/)[0])) to += 1
      return to > from ? [{ row, date, from, to }] : []
    }).sort((a, b) => a.from - b.from || a.to - b.to || a.row.id.localeCompare(b.row.id))

    let lanes = []
    let cluster = []
    const finish = () => {
      for (const segment of cluster) segment.laneCount = lanes.length
      lanes = []
      cluster = []
    }
    for (const segment of segments) {
      // Work in the same quarter-hour units as CSS Grid, including visual overlaps.
      const first = Math.floor(segment.from / 15)
      const last = Math.ceil(segment.to / 15)
      if (lanes.every(end => end <= first)) finish()
      let lane = lanes.findIndex(end => end <= first)
      if (lane < 0) lane = lanes.length
      lanes[lane] = last
      segment.lane = lane
      cluster.push(segment)
    }
    finish()
    return segments
  })
}
