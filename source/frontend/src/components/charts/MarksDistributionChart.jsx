import { useMemo } from 'react'
import { useNavigate } from 'react-router-dom'
import clsx from 'clsx'
import {
  ResponsiveContainer,
  BarChart,
  Bar,
  CartesianGrid,
  XAxis,
  YAxis,
  Tooltip,
  ReferenceLine,
  Legend,
  LabelList
} from 'recharts'

import useThemeContext from '../../context/ThemeContext'

const MarksDistributionChart = ({ data, className }) => {
  const { theme } = useThemeContext()
  const isLight = theme === 'light'
  const navigate = useNavigate()

  const axisColor = isLight ? 'rgba(15,23,42,0.8)' : 'rgba(248,250,252,0.8)'
  const gridColor = isLight ? 'rgba(15,23,42,0.12)' : 'rgba(255,255,255,0.08)'
  const tooltipStyle = isLight
    ? {
        backgroundColor: '#fff7ed',
        borderRadius: '1rem',
        border: '1px solid rgba(124,45,18,0.18)',
        color: '#7c2d12'
      }
    : {
        backgroundColor: '#0f172a',
        borderRadius: '1rem',
        border: '1px solid rgba(255,255,255,0.1)',
        color: '#f8fafc'
      }

  const stats = useMemo(() => {
    if (!data?.length) {
      return { average: 0, highest: null, lowest: null }
    }
    const total = data.reduce((sum, item) => sum + item.score, 0)
    const average = total / data.length
    const highest = data.reduce((max, item) => (item.score > max.score ? item : max), data[0])
    const lowest = data.reduce((min, item) => (item.score < min.score ? item : min), data[0])
    const roundScore = (entry) => ({
      label: entry.label,
      score: Math.round(entry.score)
    })
    return {
      average: Math.round(average),
      highest: roundScore(highest),
      lowest: roundScore(lowest)
    }
  }, [data])

  const handleNavigate = () => {
    navigate('/dashboard/marks-insights')
  }

  const interactiveClasses =
    'rounded-3xl p-6 focus:outline-none focus:ring-2 focus:ring-primary-400/50 transition-transform hover:-translate-y-0.5 cursor-pointer'
  const themeClasses = className
    ? className
    : 'glass-card hover:-translate-y-0.5 hover:shadow-xl'

  return (
    <div
      className={clsx(interactiveClasses, themeClasses)}
      role="button"
      tabIndex={0}
      onClick={handleNavigate}
      onKeyDown={(event) => {
        if (event.key === 'Enter' || event.key === ' ') {
          event.preventDefault()
          handleNavigate()
        }
      }}
    >
      <div className="flex items-center justify-between gap-4 mb-4">
        <h3 className={`text-lg font-semibold ${isLight ? 'text-amber-900' : ''}`}>Marks Distribution</h3>
        <p className={`text-xs uppercase tracking-wider ${isLight ? 'text-amber-700/80' : 'text-slate-400'}`}>
          Click to explore details
        </p>
      </div>
      <div className="grid grid-cols-3 gap-3 mb-5 text-xs md:text-sm">
        <div className={isLight ? 'text-amber-800' : 'text-slate-300'}>
          <p className="font-semibold">Average</p>
          <p className="text-lg font-bold">{stats.average}%</p>
        </div>
        <div className={isLight ? 'text-amber-800' : 'text-slate-300'}>
          <p className="font-semibold">Peak</p>
          <p>
            {stats.highest?.label ?? '—'} ({stats.highest ? `${stats.highest.score}%` : '0%'})
          </p>
        </div>
        <div className={isLight ? 'text-amber-800' : 'text-slate-300'}>
          <p className="font-semibold">Needs Focus</p>
          <p>
            {stats.lowest?.label ?? '—'} ({stats.lowest ? `${stats.lowest.score}%` : '0%'})
          </p>
        </div>
      </div>
      <ResponsiveContainer width="100%" height={280}>
        <BarChart data={data}>
          <CartesianGrid strokeDasharray="3 3" stroke={gridColor} />
          <XAxis dataKey="label" stroke={axisColor} tick={{ fill: axisColor }} />
          <YAxis stroke={axisColor} tick={{ fill: axisColor }} domain={[0, 100]} />
          <ReferenceLine
            y={stats.average}
            stroke="#f97316"
            strokeDasharray="4 4"
            label={{
              value: `Avg ${stats.average}%`,
              position: 'insideTopRight',
              fill: isLight ? '#9a3412' : '#f8fafc',
              fontSize: 12
            }}
          />
          <Tooltip
            cursor={{ fill: 'rgba(59,130,246,0.08)' }}
            contentStyle={tooltipStyle}
            formatter={(value) => [`${Math.round(value)}%`, 'Component score']}
          />
          <Legend
            wrapperStyle={{ color: axisColor, fontSize: 12 }}
            formatter={(value) => (value === 'score' ? 'Component score' : value)}
          />
          <Bar dataKey="score" fill="#3b82f6" radius={[12, 12, 12, 12]}>
            <LabelList
              dataKey="score"
              position="top"
              formatter={(value) => `${Math.round(value)}%`}
              fill={axisColor}
            />
          </Bar>
        </BarChart>
      </ResponsiveContainer>
    </div>
  )
}

export default MarksDistributionChart
