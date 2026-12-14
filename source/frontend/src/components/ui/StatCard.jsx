import { motion } from 'framer-motion'
import useThemeContext from '../../context/ThemeContext'

const StatCard = ({ title, value, subtitle, icon: Icon }) => {
  const { theme } = useThemeContext()
  const isLight = theme === 'light'

  return (
    <motion.div
      initial={{ opacity: 0, y: 20 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.4 }}
      className={`glass-card rounded-3xl p-6 flex items-start gap-4 ${isLight ? 'text-amber-900' : ''}`}
    >
      <div
        className={`w-12 h-12 rounded-2xl flex items-center justify-center ${
          isLight ? 'bg-amber-100/80 text-amber-600' : 'bg-white/10'
        }`}
      >
        {Icon && <Icon className={isLight ? 'text-amber-500' : 'text-primary-500'} />}
      </div>
      <div>
        <p
          className={`text-sm uppercase tracking-widest ${
            isLight ? 'text-amber-700/80' : 'text-slate-400'
          }`}
        >
          {title}
        </p>
        <p className={`text-3xl font-semibold mt-2 ${isLight ? 'text-amber-900' : ''}`}>{value}</p>
        {subtitle && (
          <p className={`text-sm mt-1 ${isLight ? 'text-amber-700/80' : 'text-slate-300'}`}>{subtitle}</p>
        )}
      </div>
    </motion.div>
  )
}

export default StatCard
