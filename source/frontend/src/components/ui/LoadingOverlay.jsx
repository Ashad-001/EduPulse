import { motion } from 'framer-motion'

const LoadingOverlay = ({ message = 'Loading...', fullscreen = false }) => {
  const container = fullscreen ? 'fixed inset-0 z-50 flex items-center justify-center backdrop-blur-lg bg-slate-950/70' : 'flex items-center gap-3'

  return (
    <div className={container}>
      <motion.div
        className="w-12 h-12 rounded-full border-4 border-transparent border-t-primary-500"
        animate={{ rotate: 360 }}
        transition={{ duration: 1, repeat: Infinity, ease: 'linear' }}
      />
      <p className="text-lg font-medium tracking-wide">{message}</p>
    </div>
  )
}

export default LoadingOverlay
