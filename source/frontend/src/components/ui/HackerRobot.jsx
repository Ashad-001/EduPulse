import { motion, useAnimation } from 'framer-motion'
import { useEffect } from 'react'

/*
  HackerRobot
  - Animated cyber-styled robot with a floating holo screen and scanning bar.
  - Reacts to focusedField:
      'username'  => leans forward, scan bar sweeps, eyes brighten.
      'password'  => visor narrows, lock icon pulses, eyes dim.
*/
const HackerRobot = ({ focusedField }) => {
  const isUser = focusedField === 'username'
  const isPass = focusedField === 'password'

  const scanControls = useAnimation()
  const codeControls = useAnimation()
  const lockControls = useAnimation()

  // Continuous falling code effect
  useEffect(() => {
    codeControls.start({
      y: [0, -42],
      opacity: [1, 0.85, 1],
      transition: { repeat: Infinity, duration: 3.8, ease: 'linear' }
    })
  }, [codeControls])

  // Scanner sweep when username focused
  useEffect(() => {
    if (isUser) {
      scanControls.start({ x: [0, 130, 0], transition: { repeat: Infinity, duration: 3, ease: 'easeInOut' } })
    } else {
      scanControls.stop()
    }
  }, [isUser, scanControls])

  // Lock pulse for password focus
  useEffect(() => {
    if (isPass) {
      lockControls.start({ scale: [1, 1.25, 1], transition: { repeat: Infinity, duration: 1.8, ease: 'easeInOut' } })
    } else {
      lockControls.stop()
    }
  }, [isPass, lockControls])

  return (
    <div className="relative h-full w-full flex items-end justify-start overflow-hidden pl-6 pr-4 py-6">
      <svg viewBox="0 0 480 380" className="w-full h-[360px] sm:h-[400px] md:h-[440px] lg:h-[480px]">
        <defs>
          <radialGradient id="bgGlow" cx="50%" cy="50%" r="50%">
            <stop offset="0%" stopColor="#3b82f6" stopOpacity="0.85" />
            <stop offset="70%" stopColor="#1e1e2e" stopOpacity="0" />
          </radialGradient>
          <linearGradient id="visorGrad" x1="0" x2="1" y1="0" y2="0">
            <stop offset="0%" stopColor="#0f172a" />
            <stop offset="100%" stopColor="#1e293b" />
          </linearGradient>
          <linearGradient id="screenGrad" x1="0" x2="0" y1="0" y2="1">
            <stop offset="0%" stopColor="#112240" />
            <stop offset="100%" stopColor="#0a1628" />
          </linearGradient>
          <filter id="glow" x="-50%" y="-50%" width="200%" height="200%">
            <feGaussianBlur stdDeviation="6" result="b" />
            <feMerge>
              <feMergeNode in="b" />
              <feMergeNode in="SourceGraphic" />
            </feMerge>
          </filter>
        </defs>

        {/* Ambient glow */}
        <motion.circle cx={150} cy={250} r={170} fill="url(#bgGlow)" initial={{ opacity: 0.32 }} animate={{ opacity: isUser ? 0.55 : isPass ? 0.45 : 0.38 }} transition={{ duration: 0.6 }} />

        {/* Floating holo screen */}
        <motion.g animate={{ y: isUser ? -10 : isPass ? -4 : 0 }} transition={{ type: 'spring', stiffness: 140, damping: 18 }}>
          <rect x="250" y="80" width="170" height="120" rx="12" fill="url(#screenGrad)" stroke="#2dd4bf" strokeWidth="2" />
          {/* Code rain */}
          <clipPath id="codeClip">
            <rect x="250" y="80" width="170" height="120" rx="12" />
          </clipPath>
          <motion.g clipPath="url(#codeClip)" animate={codeControls}>
            {[...Array(14)].map((_, i) => (
              <text key={i} x={260 + (i % 7) * 22} y={200 - Math.floor(i / 7) * 28} fontSize="18" fill={i % 2 ? '#2dd4bf' : '#38bdf8'} fontFamily="monospace" opacity={0.9}>
                {i % 3 ? '>' : '{'}
              </text>
            ))}
          </motion.g>
          {/* Scanner bar */}
          <motion.rect x={255} y={86} width={160} height={6} rx={3} fill="#2dd4bf" opacity={isUser ? 0.9 : 0.25} animate={scanControls} />
        </motion.g>

        {/* Robot group */}
        <motion.g animate={{ x: isUser ? 12 : isPass ? -8 : 0, rotate: isUser ? -4 : isPass ? 3 : 0 }} transition={{ type: 'spring', stiffness: 190, damping: 20 }}>
          {/* Torso */}
          <motion.rect x="60" y="120" width="160" height="150" rx="20" fill="#1e293b" stroke="#334155" strokeWidth="3" />
          {/* Side panels */}
          <rect x="50" y="140" width="10" height="110" rx="4" fill="#0f172a" />
          <rect x="220" y="140" width="10" height="110" rx="4" fill="#0f172a" />

          {/* Head */}
          <motion.g animate={{ y: isUser ? -8 : isPass ? -2 : 0 }}>
            <rect x="90" y="70" width="100" height="70" rx="12" fill="url(#visorGrad)" stroke="#334155" strokeWidth="3" />
            {/* Eyes */}
            {isPass ? (
              <>
                <line x1="115" y1="102" x2="135" y2="102" stroke="#38bdf8" strokeWidth="5" strokeLinecap="round" />
                <line x1="145" y1="102" x2="165" y2="102" stroke="#38bdf8" strokeWidth="5" strokeLinecap="round" />
              </>
            ) : (
              <>
                <motion.circle cx="125" cy="98" r="10" fill="#38bdf8" filter="url(#glow)" animate={{ r: isUser ? 12 : 10 }} />
                <motion.circle cx="155" cy="98" r="10" fill="#2dd4bf" filter="url(#glow)" animate={{ r: isUser ? 12 : 10 }} />
              </>
            )}
            {/* Eyebrow / indicator bars */}
            <motion.rect x="110" y="84" width="20" height="5" rx="2" fill="#38bdf8" animate={{ y: isUser ? 80 : 84 }} />
            <motion.rect x="150" y="84" width="20" height="5" rx="2" fill="#2dd4bf" animate={{ y: isUser ? 80 : 84 }} />
            {/* Mouth */}
            <motion.path d={isPass ? 'M 118 118 Q 138 118 158 118' : isUser ? 'M 118 118 Q 138 132 158 118' : 'M 118 118 Q 138 126 158 118'} stroke="#2dd4bf" strokeWidth="4" fill="none" strokeLinecap="round" />
          </motion.g>

          {/* Arms */}
          <motion.g animate={{ y: isUser ? -4 : 0 }}>
            <rect x="42" y="150" width="18" height="80" rx="6" fill="#1e293b" />
            <rect x="228" y="150" width="18" height="80" rx="6" fill="#1e293b" />
          </motion.g>

          {/* Chest HUD */}
          <g>
            <rect x="100" y="150" width="80" height="40" rx="8" fill="#0f172a" stroke="#334155" />
            {isPass ? (
              <motion.g animate={lockControls}>
                <rect x="132" y="158" width="28" height="22" rx="6" stroke="#38bdf8" strokeWidth="3" fill="none" />
                <circle cx="146" cy="158" r="7" stroke="#38bdf8" strokeWidth="3" fill="none" />
              </motion.g>
            ) : (
              <motion.rect x="108" y="158" width="64" height="24" rx="5" fill="#112240" stroke="#1e3a8a" strokeWidth="2" animate={{ opacity: isUser ? 1 : 0.6 }} />
            )}
          </g>

          {/* Base / feet */}
          <motion.g animate={{ y: isUser ? 2 : isPass ? 0 : 1 }}>
            <rect x="86" y="268" width="40" height="18" rx="6" fill="#0f172a" />
            <rect x="144" y="268" width="40" height="18" rx="6" fill="#0f172a" />
          </motion.g>
        </motion.g>
      </svg>
    </div>
  )
}

export default HackerRobot
