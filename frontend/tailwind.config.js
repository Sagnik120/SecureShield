/** Design tokens mirrored from the reference UI/ folder (index.css + ui.css). */
export default {
  content: ['./index.html', './src/**/*.{ts,tsx}'],
  theme: {
    extend: {
      fontFamily: { sans: ['Urbanist', 'system-ui', '-apple-system', 'Segoe UI', 'Roboto', 'sans-serif'] },
      colors: {
        bg: '#ededf0',
        surface: { DEFAULT: '#ffffff', 2: '#f4f4f6', 3: '#e9e9ee' },
        line: '#e2e2e8',
        ink: { DEFAULT: '#121214', 2: '#3a3a42' },
        muted: '#74747e',
        dark: { DEFAULT: '#161618', 2: '#222226', line: '#2f2f35' },
        lime: { DEFAULT: '#d7f26b', strong: '#c8e94b' },
        lavender: { DEFAULT: '#b8b1f7', soft: '#eeecfe', ink: '#4a42b5' },
        indigo: '#6c5ce7',
        star: '#f5a524',
      },
      borderRadius: { xl2: '22px', card: '24px', xl3: '28px' },
      boxShadow: {
        sm: '0 1px 2px rgba(18,18,20,0.04)',
        md: '0 10px 30px -12px rgba(18,18,20,0.16)',
        lg: '0 28px 70px -24px rgba(18,18,20,0.35)',
      },
      keyframes: { rise: { from: { opacity: '0', transform: 'translateY(10px)' }, to: { opacity: '1', transform: 'none' } } },
      animation: { rise: 'rise .45s cubic-bezier(0.2,0.7,0.2,1) both' },
    },
  },
  plugins: [],
}
