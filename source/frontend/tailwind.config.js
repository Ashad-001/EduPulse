/** @type {import('tailwindcss').Config} */
export default {
  content: [
    './index.html',
    './src/**/*.{js,jsx}'
  ],
  theme: {
    extend: {
      colors: {
        primary: {
          50: '#fff7ed',
          100: '#ffedd5',
          200: '#fed7aa',
          500: '#f97316',
          600: '#ea580c',
          700: '#c2410c'
        },
        neon: {
          500: '#4dffdc',
          600: '#00f0ff',
          700: '#00b3ff'
        },
        dark: '#0f172a',
        afternoon: {
          sky: '#fde68a',
          glow: '#fbbf24',
          dusk: '#fb7185'
        }
      },
      backgroundImage: {
        'gradient-hero': 'linear-gradient(135deg, rgba(37,99,235,0.8), rgba(109,40,217,0.8))',
        'gradient-neon': 'radial-gradient(circle at top, rgba(77,255,220,0.4), rgba(37,99,235,0.2) 40%, rgba(15,23,42,0.95) 70%)',
        'gradient-afternoon': 'linear-gradient(160deg, rgba(250,204,21,0.7), rgba(249,115,22,0.75), rgba(244,63,94,0.65))'
      },
      boxShadow: {
        glass: '0 20px 45px -20px rgba(56,189,248,0.45)',
        neon: '0 0 20px rgba(77,255,220,0.6)',
        afternoon: '0 20px 40px -20px rgba(249,115,22,0.5)'
      }
    }
  },
  plugins: []
}
