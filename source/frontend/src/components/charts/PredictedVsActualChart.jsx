import { ResponsiveContainer, ComposedChart, Bar, Line, CartesianGrid, XAxis, YAxis, Tooltip, Legend } from 'recharts'
import useThemeContext from '../../context/ThemeContext'

// Render chart without inner card wrapper so only parent exec-card styles apply
const PredictedVsActualChart = ({ data }) => {
  const { theme } = useThemeContext()
  const isLight = theme === 'light'
  const axisColor = isLight ? 'rgba(15,23,42,0.6)' : 'rgba(255,255,255,0.6)'
  const gridColor = isLight ? 'rgba(15,23,42,0.08)' : 'rgba(255,255,255,0.06)'
  const tooltipStyle = isLight
    ? {
        backgroundColor: '#ffffff',
        borderRadius: '0.5rem',
        border: '1px solid rgba(0,0,0,0.08)',
        color: '#0f172a'
      }
    : {
        backgroundColor: '#1e293b',
        borderRadius: '0.5rem',
        border: '1px solid rgba(255,255,255,0.1)',
        color: '#f8fafc'
      }

  return (
    <ResponsiveContainer width="100%" height={320}>
      <ComposedChart data={data} margin={{ top: 10, right: 20, left: 0, bottom: 5 }}>
        <CartesianGrid strokeDasharray="3 3" stroke={gridColor} vertical={false} />
        <XAxis
          dataKey="name"
          stroke={axisColor}
          tick={{ fill: axisColor, fontSize: 12 }}
          axisLine={{ stroke: gridColor }}
        />
        <YAxis
          stroke={axisColor}
          tick={{ fill: axisColor, fontSize: 12 }}
          domain={[0, 100]}
          axisLine={{ stroke: gridColor }}
        />
        <Tooltip contentStyle={tooltipStyle} cursor={{ fill: 'rgba(96,165,250,0.05)' }} />
        <Legend wrapperStyle={{ fontSize: 12, paddingTop: 6 }} iconType="circle" />
        <Bar
          dataKey="predicted"
          fill="#3b82f6"
          radius={[4, 4, 0, 0]}
          name="Predicted Scores"
        />
        <Line
          type="monotone"
          dataKey="actual"
          stroke="#10b981"
          strokeWidth={2.25}
          dot={{ fill: '#10b981', r: 4, strokeWidth: 2, stroke: '#fff' }}
          activeDot={{ r: 6 }}
          name="Actual Performance"
        />
      </ComposedChart>
    </ResponsiveContainer>
  )
}

export default PredictedVsActualChart
