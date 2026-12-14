import { useEffect, useRef } from 'react'
import * as THREE from 'three'
import clsx from 'clsx'

/**
 * Fixed background canvas rendering a slowly morphing blob.
 * When the dark theme is active, a star field is layered in for a night-sky feel.
 */
const GradientBackground = ({ theme = 'dark' }) => {
  const canvasRef = useRef(null)
  const animationRef = useRef()
  const uniformsRef = useRef()
  const sceneRef = useRef()
  const starsCanvasRef = useRef(null)
  const starFieldRef = useRef({
    ctx: null,
    frame: null,
    stars: [],
    width: 0,
    height: 0,
    dpr: 1,
    lastTime: 0,
    active: false,
    populate: null
  })

  useEffect(() => {
    const canvas = canvasRef.current
    if (!canvas) return

    const renderer = new THREE.WebGLRenderer({ canvas, alpha: true })
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2))
    renderer.setSize(window.innerWidth, window.innerHeight)
    renderer.setClearColor(0x000000, 0)

    const scene = new THREE.Scene()
    const camera = new THREE.PerspectiveCamera(45, window.innerWidth / window.innerHeight, 0.1, 100)
    camera.position.set(0, 0, 9)

    const geometry = new THREE.IcosahedronGeometry(3.8, 6)
    const uniforms = {
      uTime: { value: 0 },
      uColorA: { value: new THREE.Color('#5f9cff') },
      uColorB: { value: new THREE.Color('#925bff') }
    }
    uniformsRef.current = uniforms

    const material = new THREE.ShaderMaterial({
      uniforms,
      transparent: true,
      vertexShader: `
        uniform float uTime;
        varying vec3 vPos;
        void main() {
          vec3 transformed = position;
          float noise = sin(transformed.x * 2.0 + uTime * 0.6) * 0.15;
          noise += sin(transformed.y * 3.4 + uTime * 0.4) * 0.12;
          transformed += normal * noise;
          vPos = transformed;
          gl_Position = projectionMatrix * modelViewMatrix * vec4(transformed, 1.0);
        }
      `,
      fragmentShader: `
        uniform vec3 uColorA;
        uniform vec3 uColorB;
        varying vec3 vPos;
        void main() {
          float hue = smoothstep(-2.0, 2.0, vPos.y);
          vec3 color = mix(uColorA, uColorB, hue);
          gl_FragColor = vec4(color, 0.28);
        }
      `
    })

    const blob = new THREE.Mesh(geometry, material)
    scene.add(blob)
    sceneRef.current = scene

    const resize = () => {
      const { innerWidth, innerHeight } = window
      renderer.setSize(innerWidth, innerHeight)
      camera.aspect = innerWidth / innerHeight
      camera.updateProjectionMatrix()
    }

    const tick = () => {
      uniformsRef.current.uTime.value += 0.01
      renderer.render(scene, camera)
      animationRef.current = requestAnimationFrame(tick)
    }

    resize()
    tick()
    window.addEventListener('resize', resize)

    return () => {
      cancelAnimationFrame(animationRef.current)
      window.removeEventListener('resize', resize)
      renderer.dispose()
      geometry.dispose()
      material.dispose()
      sceneRef.current = undefined
    }
  }, [])

  useEffect(() => {
    const starsCanvas = starsCanvasRef.current
    if (!starsCanvas) return

    const ctx = starsCanvas.getContext('2d')
    if (!ctx) return

    const starField = starFieldRef.current
    starField.ctx = ctx

    const configureCanvas = () => {
      const width = window.innerWidth
      const height = window.innerHeight
      const dpr = Math.min(window.devicePixelRatio || 1, 1.8)
      starsCanvas.width = Math.round(width * dpr)
      starsCanvas.height = Math.round(height * dpr)
      starsCanvas.style.width = `${width}px`
      starsCanvas.style.height = `${height}px`
      ctx.setTransform(1, 0, 0, 1, 0, 0)
      ctx.clearRect(0, 0, starsCanvas.width, starsCanvas.height)
      ctx.scale(dpr, dpr)
      starField.width = width
      starField.height = height
      starField.dpr = dpr
    }

    const createStar = (width, height) => {
      const depth = 0.3 + Math.random() * 0.7
      const radius = 0.6 + depth * 1.4
      const speed = 0.015 + depth * 0.02
      const heading = Math.random() * Math.PI * 2
      const hue = 200 + Math.random() * 30
      const saturation = 18 + Math.random() * 24
      const lightness = 68 + depth * 18

      return {
        x: Math.random() * width,
        y: Math.random() * height,
        radius,
        baseAlpha: 0.22 + depth * 0.32,
        twinkleSpeed: 0.55 + Math.random() * 0.9,
        twinkleAmp: 0.1 + Math.random() * 0.18,
        pulseSpeed: 0.35 + Math.random() * 0.55,
        phase: Math.random() * Math.PI * 2,
        offset: Math.random() * Math.PI * 2,
        vx: Math.cos(heading) * speed,
        vy: Math.sin(heading) * speed,
        color: { hue, saturation, lightness }
      }
    }

      starField.populate = (width, height) => {
        const density = 0.00028
        const desired = Math.round(width * height * density)
        const clamped = Math.min(620, Math.max(210, desired))
        starField.stars = Array.from({ length: clamped }, () => createStar(width, height))
    }

    const handleResize = () => {
      configureCanvas()
      starField.populate?.(starField.width, starField.height)
    }

    configureCanvas()
    starField.populate?.(starField.width, starField.height)
    window.addEventListener('resize', handleResize)

    return () => {
      window.removeEventListener('resize', handleResize)
      cancelAnimationFrame(starField.frame)
      starField.frame = null
    }
  }, [])

  useEffect(() => {
    const starsCanvas = starsCanvasRef.current
    const starField = starFieldRef.current
    if (!starsCanvas || !starField.ctx) return

    cancelAnimationFrame(starField.frame)
    starField.frame = null
    starField.active = theme === 'dark'

    if (theme !== 'dark') {
      const ctx = starField.ctx
      ctx.setTransform(1, 0, 0, 1, 0, 0)
      ctx.clearRect(0, 0, starsCanvas.width, starsCanvas.height)
      if (starField.dpr) {
        ctx.scale(starField.dpr, starField.dpr)
      }
      starField.lastTime = 0
      return
    }

    if (!starField.stars.length) {
      starField.populate?.(starField.width || window.innerWidth, starField.height || window.innerHeight)
    }

    const animate = (timestamp) => {
      if (!starField.active) return
      const ctx = starField.ctx
      if (!ctx) return

      if (!starField.lastTime) {
        starField.lastTime = timestamp
      }

      const width = starField.width || window.innerWidth
      const height = starField.height || window.innerHeight
      const deltaSeconds = Math.min(0.05, (timestamp - starField.lastTime) / 1000 || 0.016)
      const driftFactor = deltaSeconds * 60
      const time = timestamp * 0.001

      starField.lastTime = timestamp

      ctx.clearRect(0, 0, width, height)
      ctx.save()
      ctx.globalCompositeOperation = 'lighter'

      const wrapMargin = 6

      for (let i = 0; i < starField.stars.length; i += 1) {
        const star = starField.stars[i]
        star.x += star.vx * driftFactor
        star.y += star.vy * driftFactor

        if (star.x < -wrapMargin) star.x = width + wrapMargin
        if (star.x > width + wrapMargin) star.x = -wrapMargin
        if (star.y < -wrapMargin) star.y = height + wrapMargin
        if (star.y > height + wrapMargin) star.y = -wrapMargin

  const twinkle = star.baseAlpha + Math.sin(time * star.twinkleSpeed + star.phase) * star.twinkleAmp
  const alpha = Math.max(0.12, Math.min(0.92, twinkle))
  const size = star.radius * (1 + Math.sin(time * star.pulseSpeed + star.offset) * 0.22)
  const glowRadius = size * 3.2

  const gradient = ctx.createRadialGradient(star.x, star.y, 0, star.x, star.y, glowRadius)
          const innerLightness = Math.min(96, star.color.lightness + 12)
  gradient.addColorStop(0, `hsla(${star.color.hue}, ${star.color.saturation}%, ${star.color.lightness}%, ${alpha})`)
          gradient.addColorStop(0.35, `hsla(${star.color.hue}, ${star.color.saturation}%, ${innerLightness}%, ${alpha * 0.68})`)
          gradient.addColorStop(1, 'rgba(4, 12, 24, 0)')

        ctx.globalAlpha = 1
        ctx.fillStyle = gradient
        ctx.beginPath()
        ctx.arc(star.x, star.y, glowRadius, 0, Math.PI * 2)
        ctx.fill()
      }

      ctx.restore()
      ctx.globalAlpha = 1
      starField.frame = requestAnimationFrame(animate)
    }

    starField.lastTime = 0
    starField.frame = requestAnimationFrame(animate)

    return () => {
      starField.active = false
      cancelAnimationFrame(starField.frame)
      starField.frame = null
    }
  }, [theme])

  return (
    <div className="gradient-background">
      <canvas ref={canvasRef} className="gradient-background__canvas" aria-hidden="true" />
      <canvas ref={starsCanvasRef} className="gradient-background__stars" aria-hidden="true" />
      <div
        className={clsx('gradient-background__overlay', {
          'gradient-background__overlay--dark': theme === 'dark'
        })}
        aria-hidden="true"
      />
    </div>
  )
}

export default GradientBackground
