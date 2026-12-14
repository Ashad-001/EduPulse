import { motion, useAnimation } from 'framer-motion'
import { useEffect, useState, useRef } from 'react'

/* Original SimpleShapes - Exact match to reference image
   Stack of 4 shapes with faces:
   - Orange dome (half-circle)
   - Purple tall rectangle  
   - Black shorter rectangle
   - Yellow cylinder (truncated)
*/
const SimpleShapes = ({ focusedField }) => {
  const isUsername = focusedField === 'username'
  const isPassword = focusedField === 'password'

  const [blinkCycle, setBlinkCycle] = useState(false)
  const blinkTimerRef = useRef(null)
  const eyePeekControls = useAnimation()
  const breathControls = useAnimation()

  useEffect(() => {
    if (blinkTimerRef.current) clearInterval(blinkTimerRef.current)

    if (isUsername) {
      eyePeekControls.start({
        x: [0, 16, 6, 18, 10, 16],
        transition: { duration: 3, repeat: Infinity, ease: 'easeInOut' }
      })
      breathControls.start({
        y: [-3, -7, -3],
        transition: { duration: 4.2, repeat: Infinity, ease: 'easeInOut' }
      })
      blinkTimerRef.current = setInterval(() => {
        setBlinkCycle(v => !v)
      }, 3400)
    } else if (isPassword) {
      eyePeekControls.stop()
      breathControls.start({
        y: [0, -4, 0],
        transition: { duration: 3.5, repeat: Infinity, ease: 'easeInOut' }
      })
      setBlinkCycle(false)
    } else {
      eyePeekControls.stop()
      breathControls.start({
        y: [0, -2, 0],
        transition: { duration: 5, repeat: Infinity, ease: 'easeInOut' }
      })
      blinkTimerRef.current = setInterval(() => {
        setBlinkCycle(v => !v)
      }, 5200)
    }

    return () => {
      if (blinkTimerRef.current) clearInterval(blinkTimerRef.current)
    }
  }, [isUsername, isPassword, eyePeekControls, breathControls])

  const clusterTilt = isUsername ? 18 : isPassword ? -18 : 0
  const clusterShiftX = isUsername ? 36 : isPassword ? -36 : 0
  const clusterLift = isUsername ? -14 : isPassword ? -8 : 0
  const blinkForced = isPassword
  const blinkActive = blinkForced || blinkCycle

  const mouthDome = isUsername ? 'M 172 410 Q 200 435 228 410' : blinkActive ? 'M 172 410 Q 200 410 228 410' : 'M 172 410 Q 200 422 228 410'

  const eyebrowYOffset = isUsername ? -6 : 0

  return (
    <div className="relative h-full w-full flex items-center justify-center overflow-hidden">
      <svg viewBox="0 0 400 500" className="w-full h-full">
        <motion.g animate={breathControls}>
          <motion.g animate={{ rotate: clusterTilt, x: clusterShiftX, y: clusterLift }} transition={{ type: 'spring', stiffness: 280, damping: 22 }}>
              {/* Purple tall rectangle - at top */}
              <g id="rect-tall">
                <motion.rect x="150" y="50" width="100" height="150" rx="14" fill="#6366f1" animate={isUsername ? { x: 140, rotate: -4 } : isPassword ? { x: 160, rotate: 4 } : { x: 150, rotate: 0 }} transition={{ type: 'spring', stiffness: 300, damping: 22 }} />
                {/* Face */}
                {blinkActive ? (
                  <>
                    <line x1="178" y1="100" x2="192" y2="100" stroke="white" strokeWidth="4" strokeLinecap="round" />
                    <line x1="208" y1="100" x2="222" y2="100" stroke="white" strokeWidth="4" strokeLinecap="round" />
                  </>
                ) : (
                  <motion.g animate={eyePeekControls} initial={false}>
                    <circle cx="185" cy="100" r="6" fill="white" />
                    <circle cx="215" cy="100" r="6" fill="white" />
                  </motion.g>
                )}
                <motion.line x1="175" y1="85" x2="195" y2="87" stroke="white" strokeWidth="4" strokeLinecap="round" animate={{ y: eyebrowYOffset }} />
                <motion.line x1="205" y1="83" x2="225" y2="85" stroke="white" strokeWidth="4" strokeLinecap="round" animate={{ y: eyebrowYOffset }} />
                <motion.path d={isUsername ? 'M 180 125 Q 200 145 220 125' : blinkActive ? 'M 180 125 Q 200 125 220 125' : 'M 180 125 Q 200 135 220 125'} fill="none" stroke="white" strokeWidth="4" strokeLinecap="round" initial={false} transition={{ duration: 0.25 }} />
                {/* Stick hands/arms - left */}
                <motion.line x1="150" y1="150" x2="110" y2="190" stroke="white" strokeWidth="5" animate={isUsername ? { x1: 140, rotate: -15 } : { x1: 150, rotate: 0 }} style={{ transformOrigin: '150px 150px' }} />
                <motion.circle cx="110" cy="190" r="9" fill="white" animate={isUsername ? { cx: 95, cy: 200 } : { cx: 110, cy: 190 }} />
                {/* Stick hands/arms - right */}
                <motion.line x1="250" y1="150" x2="290" y2="190" stroke="white" strokeWidth="5" animate={isUsername ? { x1: 240, rotate: 15 } : { x1: 250, rotate: 0 }} style={{ transformOrigin: '250px 150px' }} />
                <motion.circle cx="290" cy="190" r="9" fill="white" animate={isUsername ? { cx: 305, cy: 200 } : { cx: 290, cy: 190 }} />
              </g>

              {/* Orange dome (half circle) - at bottom */}
              <g id="dome">
                <path d="M 120 450 Q 120 320 200 320 Q 280 320 280 450 Z" fill="#ff8c42" />
                {/* Face */}
                {blinkActive ? (
                  <>
                    <line x1="170" y1="380" x2="186" y2="380" stroke="#1e293b" strokeWidth="5" strokeLinecap="round" />
                    <line x1="214" y1="380" x2="230" y2="380" stroke="#1e293b" strokeWidth="5" strokeLinecap="round" />
                  </>
                ) : (
                  <motion.g animate={eyePeekControls} initial={false}>
                    <circle cx="178" cy="380" r="7" fill="#1e293b" />
                    <circle cx="222" cy="380" r="7" fill="#1e293b" />
                  </motion.g>
                )}
                <motion.line x1="166" y1="365" x2="186" y2="367" stroke="#1e293b" strokeWidth="5" strokeLinecap="round" animate={{ y: eyebrowYOffset }} />
                <motion.line x1="214" y1="363" x2="234" y2="365" stroke="#1e293b" strokeWidth="5" strokeLinecap="round" animate={{ y: eyebrowYOffset }} />
                <motion.path d={mouthDome} fill="none" stroke="#1e293b" strokeWidth="5" strokeLinecap="round" initial={false} transition={{ duration: 0.25 }} />
                {/* Stick hands/arms - left */}
                <motion.line x1="130" y1="360" x2="80" y2="425" stroke="#1e293b" strokeWidth="6" animate={isUsername ? { rotate: -15 } : { rotate: 0 }} style={{ transformOrigin: '130px 360px' }} />
                <motion.circle cx="80" cy="425" r="11" fill="#ff6b35" stroke="#1e293b" strokeWidth="3" animate={isUsername ? { cx: 65, cy: 435 } : { cx: 80, cy: 425 }} />
                {/* Stick hands/arms - right */}
                <motion.line x1="270" y1="360" x2="320" y2="425" stroke="#1e293b" strokeWidth="6" animate={isUsername ? { rotate: 15 } : { rotate: 0 }} style={{ transformOrigin: '270px 360px' }} />
                <motion.circle cx="320" cy="425" r="11" fill="#ff6b35" stroke="#1e293b" strokeWidth="3" animate={isUsername ? { cx: 335, cy: 435 } : { cx: 320, cy: 425 }} />
              </g>
          </motion.g>
        </motion.g>
      </svg>
    </div>
  )
}

export default SimpleShapes