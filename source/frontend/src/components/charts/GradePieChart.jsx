import { useMemo } from 'react'
import { useNavigate } from 'react-router-dom'
import { ResponsiveContainer, PieChart, Pie, Cell, Tooltip, Legend } from 'recharts'
import clsx from 'clsx'

import useThemeContext from '../../context/ThemeContext'

const COLORS = ['#34d399', '#60a5fa', '#fbbf24', '#f472b6', '#a855f7']

const GradePieChart = ({
  data,
  className,
  variant,
  atRiskPercent,
  passingPercent,
  avgScore,
  atRiskCount,
  passingCount,
  totalRecords,
  topGradeLabel
}) => {
  const { theme } = useThemeContext()
  const isLight = theme === 'light'
  const navigate = useNavigate()

  const totals = useMemo(() => {
    const total = data.reduce((sum, item) => sum + item.value, 0)
    const sorted = [...data].sort((a, b) => b.value - a.value)
    return {
      total,
      topGrade: sorted[0] || null,
      bottomGrade: sorted[sorted.length - 1] || null
    }
  }, [data])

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

  const handleNavigate = () => {
    navigate('/dashboard/grades-insights')
  }

  // Compact gauge variant — donut with center percentage
  if (variant === 'gauge') {
    // Use passing vs at-risk for ring; center shows average predicted score
    const riskPercent = atRiskPercent ?? 0
    const passPercent = passingPercent != null ? passingPercent : (riskPercent ? (100 - riskPercent) : 100)
    const centerScore = avgScore ?? Math.round(
      totals.total && totals.topGrade ? (totals.topGrade.value / totals.total) * 100 : 0
    )
    const gaugeData = [
      { name: 'Passing', value: passPercent },
      { name: 'At-Risk', value: riskPercent }
    ]
    const gaugeColors = [
      isLight ? '#3b82f6' : '#1d4ed8', // passing
      isLight ? '#10b981' : '#22c55e' // at-risk
    ]
    return (
      <div className={clsx('flex flex-col', className)} style={{ minHeight: 280 }}>
        <div className="relative flex items-center justify-center" style={{ flex: 1 }}>
          <ResponsiveContainer width="100%" height={220}>
            <PieChart>
              <Pie
                data={gaugeData}
                dataKey="value"
                innerRadius={75}
                outerRadius={105}
                startAngle={90}
                endAngle={450}
                stroke="none"
                strokeWidth={0}
              >
                {gaugeData.map((_entry, index) => (
                  <Cell key={`gcell-${index}`} fill={gaugeColors[index % gaugeColors.length]} />
                ))}
              </Pie>
            </PieChart>
          </ResponsiveContainer>
          <div className="absolute text-center">
            <div className={`text-sm font-medium mb-1 ${isLight ? 'text-slate-500' : 'text-slate-400'}`}>Percent</div>
            <div className={`text-5xl font-bold ${isLight ? 'text-slate-900' : 'text-white'}`}>{centerScore}</div>
          </div>
        </div>
        <div className="mt-4 pt-4 border-t" style={{ borderColor: isLight ? '#e5e7eb' : '#334155' }}>
          <div className="grid grid-cols-2 gap-x-4 gap-y-2 text-sm">
            <div>
              <p className="font-semibold">Passing</p>
              <p className="text-slate-600 dark:text-slate-300">{passingCount ?? '—'} ({passPercent}%)</p>
            </div>
            <div>
              <p className="font-semibold">At-Risk</p>
              <p className="text-slate-600 dark:text-slate-300">{atRiskCount ?? '—'} ({riskPercent}%)</p>
            </div>
            <div>
              <p className="font-semibold">Total Records</p>
              <p className="text-slate-600 dark:text-slate-300">{totalRecords ?? totals.total}</p>
            </div>
            <div>
              <p className="font-semibold">Top Grade</p>
              <p className="text-slate-600 dark:text-slate-300">{topGradeLabel ?? totals.topGrade?.grade ?? '—'}</p>
            </div>
          </div>
          <div className="mt-3">
            <div className="flex items-center justify-between mb-1">
              <span className="text-xs font-medium text-slate-500 dark:text-slate-400">At-Risk Share</span>
              <span className="text-xs font-semibold" style={{ color: '#dc2626' }}>{riskPercent}%</span>
            </div>
            <div className="h-2 rounded-full bg-slate-100 dark:bg-slate-700 overflow-hidden">
              <div
                className="h-full rounded-full transition-all"
                style={{ width: `${riskPercent}%`, backgroundColor: '#dc2626' }}
              />
            </div>
          </div>
        </div>
      </div>
    )
  }

  const interactiveClasses =
    'rounded-3xl p-6 focus:outline-none focus:ring-2 focus:ring-primary-400/50 transition-transform hover:-translate-y-0.5 cursor-pointer'
  const themeClasses = className ? className : 'glass-card hover:shadow-xl'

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
        <h3 className={`text-lg font-semibold ${isLight ? 'text-amber-900' : ''}`}>Grade Distribution</h3>
        <p className={`text-xs uppercase tracking-wider ${isLight ? 'text-amber-700/80' : 'text-slate-400'}`}>
          Click to explore details
        </p>
      </div>
      <div className="grid grid-cols-3 gap-3 mb-5 text-xs md:text-sm">
        <div className={isLight ? 'text-amber-800' : 'text-slate-300'}>
          <p className="font-semibold">Total Records</p>
          <p className="text-lg font-bold">{totals.total}</p>
        </div>
        <div className={isLight ? 'text-amber-800' : 'text-slate-300'}>
          <p className="font-semibold">Most Common</p>
          <p>
            {totals.topGrade?.grade ?? '—'} ({
              totals.topGrade ? Math.round((totals.topGrade.value / totals.total) * 100) : 0
            }
            %)
          </p>
        </div>
        <div className={isLight ? 'text-amber-800' : 'text-slate-300'}>
          <p className="font-semibold">Least Common</p>
          <p>
            {totals.bottomGrade?.grade ?? '—'} ({
              totals.bottomGrade && totals.total
                ? Math.max(Math.round((totals.bottomGrade.value / totals.total) * 100), 1)
                : 0
            }
            %)
          </p>
        </div>
      </div>
      <ResponsiveContainer width="100%" height={280}>
        <PieChart>
          <Pie
            data={data}
            dataKey="value"
            nameKey="grade"
            outerRadius={110}
            innerRadius={60}
            paddingAngle={3}
            label={({ grade, value }) => {
              if (!totals.total) return grade
              const percent = Math.round((value / totals.total) * 100)
              return `${grade} · ${percent}%`
            }}
            labelLine={false}
          >
            {data.map((_entry, index) => (
              <Cell key={`cell-${index}`} fill={COLORS[index % COLORS.length]} />
            ))}
          </Pie>
          <Tooltip
            formatter={(value, _name, payload) => {
              const percent = totals.total ? Math.round((value / totals.total) * 100) : 0
              return [`${value} students (${percent}%)`, payload?.payload?.grade]
            }}
            contentStyle={tooltipStyle}
          />
          <Legend
            verticalAlign="bottom"
            wrapperStyle={{ color: isLight ? '#7c2d12' : '#cbd5f5', fontSize: 12 }}
            iconType="circle"
          />
        </PieChart>
      </ResponsiveContainer>
    </div>
  )
}

export default GradePieChart
