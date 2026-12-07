import { useEffect, useState, type ReactNode } from 'react'
import { Link, NavLink, Navigate, Outlet, useLocation, useNavigate } from 'react-router-dom'
import {
  BadgeIndianRupee, Bot, ClipboardList, FilePlus2, GitCompare, History, LayoutDashboard, LayoutGrid, LogOut, Menu,
  MessageSquareText, Search, ShieldCheck, Sliders, Sparkles, User, X, ChevronDown, FlaskConical,
} from 'lucide-react'
import { commit } from '@/api'
import { store, useApp } from '@/store/app'
import { Avatar, Spinner } from './ui'
import { cx } from '@/utils/format'

export function Logo({ dark, to = '/', small }: { dark?: boolean; to?: string; small?: boolean }) {
  return (
    <Link to={to} className={cx('flex items-center gap-2.5 whitespace-nowrap font-bold tracking-tight', small ? 'text-[17px]' : 'text-[20px]')}>
      <span className={cx('grid h-9 w-9 place-items-center rounded-[11px]', dark ? 'bg-lime text-ink' : 'bg-ink text-lime')}>
        <ShieldCheck size={19} strokeWidth={2.2} />
      </span>
      <span>SecureShield<span className={dark ? 'text-lime' : 'text-indigo'}> AI</span></span>
    </Link>
  )
}

function DemoBar() {
  return (
    <div className="bg-dark text-[12.5px] text-[#c9c9d0]">
      <div className="mx-auto flex h-9 max-w-[1600px] items-center justify-center gap-2 px-4 text-center">
        <FlaskConical size={13} className="text-lime" />
        <span><b className="font-semibold text-lime">Demo</b> — synthetic data. OTP and payments run in sandbox mode.</span>
      </div>
    </div>
  )
}

/** Build commit from window.APP_CONFIG (proves which deploy is live). */
export function BuildTag({ className }: { className?: string }) {
  return <span className={cx('tabular-nums', className)}>Build {commit.slice(0, 7)}</span>
}

// ================= Public layout =================
const PUBLIC_LINKS = [
  { to: '/plans', label: 'Explore plans' },
  { to: '/compare', label: 'Compare' },
  { to: '/advisor', label: 'AI Advisor' },
  { to: '/ask', label: 'Ask SecureShield' },
]

export function PublicLayout({ children }: { children?: ReactNode }) {
  const [open, setOpen] = useState(false)
  const [scrolled, setScrolled] = useState(false)
  const user = useApp((s) => s.user)
  const loc = useLocation()
  useEffect(() => {
    setOpen(false)
  }, [loc.pathname])
  useEffect(() => {
    const s = () => setScrolled(window.scrollY > 8)
    window.addEventListener('scroll', s)
    return () => window.removeEventListener('scroll', s)
  }, [])
  const home = user?.role === 'ADMIN' ? '/admin' : '/app'
  return (
    <div className="min-h-screen overflow-x-clip">
      <DemoBar />
      <header className={cx('sticky top-0 z-40 border-b bg-bg transition', scrolled ? 'border-line shadow-[0_6px_24px_-18px_rgba(18,18,20,0.4)]' : 'border-transparent')}>
        <div className="mx-auto flex h-[76px] max-w-[1600px] items-center gap-5 px-[clamp(16px,3vw,56px)]">
          <Logo />
          <nav className="mx-auto hidden gap-0.5 rounded-full border border-line bg-surface p-[5px] lg:flex">
            {PUBLIC_LINKS.map((l) => (
              <NavLink key={l.to} to={l.to} className={({ isActive }) => cx('flex h-9 items-center rounded-full px-4 text-[14.5px] font-medium transition', isActive ? 'bg-ink text-white' : 'text-ink-2 hover:bg-surface-2')}>
                {l.label}
              </NavLink>
            ))}
          </nav>
          <div className="ml-auto flex items-center gap-2 lg:ml-0">
            {user ? (
              <Link to={home} className="btn btn-dark btn-sm"><LayoutDashboard size={16} /> {user.role === 'ADMIN' ? 'Admin console' : 'My dashboard'}</Link>
            ) : (
              <>
                <Link to="/login" className="btn btn-light btn-sm hidden sm:inline-flex">Log in</Link>
                <Link to="/register" className="btn btn-dark btn-sm hidden sm:inline-flex">Get started</Link>
              </>
            )}
            <button className="icon-btn lg:hidden" onClick={() => setOpen((o) => !o)} aria-label="Menu">{open ? <X size={19} /> : <Menu size={19} />}</button>
          </div>
        </div>
        {open && (
          <div className="mx-4 mb-3 grid animate-rise gap-1 rounded-xl2 bg-surface p-3 shadow-md lg:hidden">
            {PUBLIC_LINKS.map((l) => <Link key={l.to} to={l.to} className="border-b border-surface-3 px-2 py-3 font-medium">{l.label}</Link>)}
            {!user && <div className="mt-2 grid grid-cols-2 gap-2"><Link to="/login" className="btn btn-light btn-sm">Log in</Link><Link to="/register" className="btn btn-dark btn-sm">Get started</Link></div>}
          </div>
        )}
      </header>
      <main>{children ?? <Outlet />}</main>
      <footer className="mt-16 bg-dark text-[#b9b9c2]">
        <div className="mx-auto grid max-w-[1600px] gap-8 px-[clamp(16px,3vw,56px)] py-12 md:grid-cols-[1.4fr_1fr_1fr_1fr]">
          <div className="grid content-start gap-3">
            <div className="text-white"><Logo dark /></div>
            <p className="max-w-sm text-sm">An online health insurance marketplace: quote, compare, transparent premium, underwriting, sandbox payment, policy and claims.</p>
          </div>
          {[
            ['Insurance', [['Explore plans', '/plans'], ['Compare plans', '/compare'], ['Get a quote', '/plans']]],
            ['AI tools', [['Plan Advisor', '/advisor'], ['Ask SecureShield', '/ask']]],
            ['Account', [['Customer login', '/login'], ['Register', '/register'], ['Admin console', '/admin/login']]],
          ].map(([h, links]) => (
            <div key={h as string} className="grid content-start gap-2.5 text-sm">
              <strong className="mb-1 text-[13px] font-semibold uppercase tracking-[0.08em] text-[#6f6f78]">{h as string}</strong>
              {(links as string[][]).map(([l, to]) => <Link key={l} to={to} className="hover:text-white">{l}</Link>)}
            </div>
          ))}
        </div>
        <div className="border-t border-dark-line py-5 text-center text-xs text-[#6f6f78]">© {new Date().getFullYear()} SecureShield · synthetic demo data · <BuildTag /></div>
      </footer>
    </div>
  )
}

// ================= Dashboard shell (customer + admin) =================
type NavItem = { to: string; label: string; icon: typeof User; end?: boolean }

function Shell({ nav, admin, sideCard, user, onLogout, children }: { nav: { label: string; items: NavItem[] }[]; admin?: boolean; sideCard?: ReactNode; user: { name: string; sub: string }; onLogout: () => void; children: ReactNode }) {
  const [open, setOpen] = useState(false)
  const [menu, setMenu] = useState(false)
  const loc = useLocation()
  const navigate = useNavigate()
  useEffect(() => {
    setOpen(false)
    setMenu(false)
    window.scrollTo(0, 0)
  }, [loc.pathname])
  const all = nav.flatMap((g) => g.items)
  const [q, setQ] = useState('')
  const match = q ? all.filter((i) => i.label.toLowerCase().includes(q.toLowerCase())) : []

  return (
    <div className="flex min-h-screen bg-bg">
      <aside className={cx('fixed left-0 top-0 z-50 flex h-screen w-[260px] flex-none -translate-x-full flex-col gap-4 overflow-y-auto bg-dark px-4 pb-4 pt-6 text-white transition-transform duration-300 xl:sticky xl:translate-x-0', open && 'translate-x-0 shadow-lg')}>
        <div className="flex items-center gap-2 px-2">
          <Logo dark small to={admin ? '/admin' : '/app'} />
          <em className="ml-auto rounded-full bg-[#2a2a2f] px-2 py-0.5 text-[10.5px] font-semibold not-italic text-[#b5b5bd]">{admin ? 'Admin' : 'App'}</em>
        </div>
        <nav className="flex flex-col gap-0.5">
          {nav.map((g) => (
            <div key={g.label} className="flex flex-col gap-0.5">
              <span className="mx-3 mb-1.5 mt-3.5 text-[11.5px] font-semibold uppercase tracking-[0.08em] text-[#6f6f78]">{g.label}</span>
              {g.items.map((i) => (
                <NavLink key={i.to} to={i.to} end={i.end} className={({ isActive }) => cx('flex h-11 items-center gap-3 rounded-full px-3 text-[14.5px] font-medium transition', isActive ? 'bg-white text-ink' : 'text-[#b9b9c2] hover:bg-dark-2 hover:text-white')}>
                  <i.icon size={18} /> {i.label}
                </NavLink>
              ))}
            </div>
          ))}
        </nav>
        {sideCard}
        <button onClick={onLogout} className={cx('flex h-11 items-center gap-3 rounded-full px-3 text-[14.5px] font-medium text-[#b9b9c2] hover:bg-dark-2 hover:text-white', !sideCard && 'mt-auto')}>
          <LogOut size={18} /> Log out
        </button>
        <BuildTag className="px-3 text-[11px] text-[#6f6f78]" />
      </aside>
      {open && <div className="fixed inset-0 z-[45] bg-ink/35 xl:hidden" onClick={() => setOpen(false)} />}

      <div className="min-w-0 flex-1">
        <header className="sticky top-0 z-20 flex h-[72px] items-center gap-3 bg-bg px-[clamp(16px,2.4vw,40px)]">
          <button className="icon-btn xl:hidden" onClick={() => setOpen(true)} aria-label="Open menu"><Menu size={19} /></button>
          <div className="relative min-w-0 max-w-[460px] flex-1">
            <label className="flex h-[46px] items-center gap-2.5 rounded-full border border-line bg-surface pl-4 pr-2 text-muted focus-within:border-ink">
              <Search size={18} />
              <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Jump to a page…" className="min-w-0 flex-1 border-0 bg-transparent text-[14.5px] text-ink outline-none" aria-label="Search pages" />
            </label>
            {match.length > 0 && (
              <div className="absolute left-0 right-0 top-[52px] z-30 grid gap-0.5 rounded-2xl bg-surface p-2 shadow-md">
                {match.map((m) => (
                  <button key={m.to} onClick={() => { navigate(m.to); setQ('') }} className="flex items-center gap-2.5 rounded-xl px-3 py-2 text-left text-sm font-medium hover:bg-surface-2">
                    <m.icon size={16} /> {m.label}
                  </button>
                ))}
              </div>
            )}
          </div>
          <div className="ml-auto flex items-center gap-2.5">
            <div className="relative">
              <button onClick={() => setMenu((m) => !m)} className="flex items-center gap-2.5 rounded-full border border-line bg-surface py-[3px] pl-[3px] pr-3 text-muted max-sm:pr-[3px]">
                <Avatar name={user.name} size={38} />
                <span className="hidden text-left leading-tight sm:grid"><strong className="text-sm font-semibold text-ink">{user.name}</strong><span className="text-xs">{user.sub}</span></span>
                <ChevronDown size={16} className="hidden sm:block" />
              </button>
              {menu && (
                <div className="absolute right-0 top-[52px] z-30 grid w-48 gap-0.5 rounded-2xl bg-surface p-2 shadow-md">
                  {!admin && <Link to="/app/profile" className="flex items-center gap-2 rounded-xl px-3 py-2 text-sm font-medium hover:bg-surface-2"><User size={16} /> My profile</Link>}
                  <Link to="/" className="flex items-center gap-2 rounded-xl px-3 py-2 text-sm font-medium hover:bg-surface-2"><LayoutGrid size={16} /> Public site</Link>
                  <button onClick={onLogout} className="flex items-center gap-2 rounded-xl px-3 py-2 text-left text-sm font-medium text-[#c0262d] hover:bg-surface-2"><LogOut size={16} /> Log out</button>
                </div>
              )}
            </div>
          </div>
        </header>
        <main className="px-[clamp(16px,2.4vw,40px)] pb-10 pt-1.5">{children}</main>
      </div>
    </div>
  )
}

function Restoring() {
  return <div className="grid min-h-screen place-items-center bg-bg"><Spinner label="Signing you in…" /></div>
}

export function CustomerLayout({ children }: { children?: ReactNode }) {
  const user = useApp((s) => s.user)
  const restoring = useApp((s) => s.restoring)
  const navigate = useNavigate()
  const loc = useLocation()
  if (restoring) return <Restoring />
  if (!user) return <Navigate to="/login" replace state={{ from: loc.pathname }} />
  if (user.role === 'ADMIN') return <Navigate to="/admin" replace />
  const nav = [
    { label: 'Overview', items: [{ to: '/app', label: 'Dashboard', icon: LayoutDashboard, end: true }] },
    { label: 'Buy insurance', items: [
      { to: '/plans', label: 'Explore plans', icon: LayoutGrid },
      { to: '/compare', label: 'Compare plans', icon: GitCompare },
      { to: '/app/quote', label: 'Premium & checkout', icon: BadgeIndianRupee },
    ] },
    { label: 'My cover', items: [
      { to: '/app/policies', label: 'My policies', icon: ShieldCheck },
      { to: '/app/claims/new', label: 'Raise claim', icon: FilePlus2, end: true },
      { to: '/app/claims', label: 'Claim tracker', icon: ClipboardList, end: true },
    ] },
    { label: 'AI assistants', items: [
      { to: '/advisor', label: 'AI Plan Advisor', icon: Sparkles },
      { to: '/ask', label: 'Ask SecureShield', icon: MessageSquareText },
    ] },
    { label: 'Account', items: [{ to: '/app/profile', label: 'My profile', icon: User }] },
  ]
  return (
    <Shell
      nav={nav}
      user={{ name: user.fullName ?? user.email, sub: user.kycStatus === 'VERIFIED' ? 'KYC verified' : 'KYC pending' }}
      onLogout={() => { store.signOut(); navigate('/login') }}
      sideCard={
        <div className="mt-auto grid gap-1.5 rounded-[20px] bg-lime p-[18px] text-ink">
          <span className="mb-1 grid h-[34px] w-[34px] place-items-center rounded-full bg-ink text-lime"><Bot size={17} /></span>
          <strong className="text-base leading-tight">Not sure which plan fits?</strong>
          <span className="text-[13px] text-[#4d5a14]">Tell the AI Advisor about your family and budget.</span>
          <Link to="/advisor" className="mt-1.5 inline-flex items-center gap-1.5 text-sm font-semibold">Ask the advisor →</Link>
        </div>
      }
    >
      {children ?? <Outlet />}
    </Shell>
  )
}

export function AdminLayout() {
  const user = useApp((s) => s.user)
  const restoring = useApp((s) => s.restoring)
  const navigate = useNavigate()
  if (restoring) return <Restoring />
  if (!user || user.role !== 'ADMIN') return <Navigate to="/admin/login" replace />
  const nav = [
    { label: 'Overview', items: [{ to: '/admin', label: 'Dashboard', icon: LayoutDashboard, end: true }] },
    { label: 'Catalogue', items: [
      { to: '/admin/plans', label: 'Plans & rates', icon: LayoutGrid },
      { to: '/admin/rating-factors', label: 'Rating factors', icon: Sliders },
    ] },
    { label: 'Governance', items: [{ to: '/admin/audit-log', label: 'Audit log', icon: History }] },
  ]
  return (
    <Shell nav={nav} admin user={{ name: user.fullName ?? 'Administrator', sub: user.email }} onLogout={() => { store.signOut(); navigate('/admin/login') }}>
      <Outlet />
    </Shell>
  )
}

/** Plans / Compare / AI pages: dashboard shell when a customer is signed in, public site otherwise. */
export function AdaptiveLayout() {
  const user = useApp((s) => s.user)
  return user?.role === 'CUSTOMER'
    ? <CustomerLayout />
    : <PublicLayout><div className="mx-auto max-w-[1600px] px-[clamp(16px,3vw,56px)] pt-2"><Outlet /></div></PublicLayout>
}
