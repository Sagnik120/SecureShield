import { useState, type ChangeEvent, type FormEvent, type ReactNode } from 'react'
import { Link, Navigate, useLocation, useNavigate } from 'react-router-dom'
import { ArrowRight, Eye, EyeOff, KeyRound, Loader2, Lock, ShieldCheck, Smartphone } from 'lucide-react'
import { errorText, fieldErrors, login, register, sendOtp, verifyOtp } from '@/services/api'
import { store, useApp } from '@/store/app'
import { Alert, Field, SimBadge, Stepper } from '@/components/ui'
import { Logo } from '@/components/layout'
import { ageFromDob } from '@/utils/format'

// Synthetic demo accounts seeded by the backend (README.md).
const DEMO_CUSTOMER = { login: 'neha.kulkarni@example.com', password: 'Demo@1234' }
const DEMO_ADMIN = { login: 'admin@secureshield.example', password: 'Demo@1234' }

function AuthFrame({ children, side }: { children: ReactNode; side: ReactNode }) {
  return (
    <div className="grid min-h-screen gap-4 bg-bg p-3 sm:p-4 lg:grid-cols-[1fr_1.05fr]">
      <div className="flex flex-col rounded-xl3 bg-surface p-[clamp(22px,3vw,56px)] shadow-sm">
        <Logo />
        <div className="mx-auto flex w-full max-w-[440px] flex-1 flex-col justify-center py-10">{children}</div>
        <p className="text-center text-xs text-muted">Demo environment · synthetic data only</p>
      </div>
      <div className="relative hidden flex-col justify-between overflow-hidden rounded-xl3 bg-dark p-[clamp(28px,3vw,56px)] text-white lg:flex">{side}</div>
    </div>
  )
}

function Side({ title, text }: { title: string; text: string }) {
  return (
    <>
      <span className="chip chip-lime w-fit"><ShieldCheck size={13} /> SecureShield AI</span>
      <div className="grid gap-4">
        <h2 className="max-w-[16ch] text-[clamp(32px,3vw,52px)] font-medium leading-[1.05] tracking-[-0.04em]">{title}</h2>
        <p className="max-w-md text-[#b9b9c2]">{text}</p>
      </div>
      <div className="grid grid-cols-3 gap-3">
        {[['4', 'plans'], ['11.5k', 'hospitals'], ['97%', 'settlement']].map(([v, l]) => (
          <div key={l} className="rounded-2xl bg-dark-2 p-4"><strong className="block text-2xl font-medium text-lime">{v}</strong><span className="text-[13px] text-[#8b8b94]">{l}</span></div>
        ))}
      </div>
    </>
  )
}

function Password({ value, onChange, autoComplete = 'current-password' }: { value: string; onChange: (v: string) => void; autoComplete?: string }) {
  const [show, setShow] = useState(false)
  return (
    <div className="relative">
      <input className="input pr-12" type={show ? 'text' : 'password'} value={value} onChange={(e) => onChange(e.target.value)} autoComplete={autoComplete} />
      <button type="button" onClick={() => setShow((s) => !s)} className="absolute right-3 top-1/2 -translate-y-1/2 text-muted" aria-label={show ? 'Hide password' : 'Show password'}>
        {show ? <EyeOff size={18} /> : <Eye size={18} />}
      </button>
    </div>
  )
}

function SignInForm({ admin }: { admin?: boolean }) {
  const [id, setId] = useState('')
  const [password, setPassword] = useState('')
  const [err, setErr] = useState('')
  const [busy, setBusy] = useState(false)
  const navigate = useNavigate()
  const loc = useLocation()
  const from = (loc.state as { from?: string } | null)?.from
  const demo = admin ? DEMO_ADMIN : DEMO_CUSTOMER

  const submit = async (e: FormEvent) => {
    e.preventDefault()
    setErr('')
    if (!id || !password) return setErr('Enter your sign-in details.')
    setBusy(true)
    try {
      const r = await login(id, password)
      if (admin && r.user.role !== 'ADMIN') return setErr('This is not an admin account. Use the customer login.')
      if (!admin && r.user.role === 'ADMIN') return setErr('Admin accounts sign in through the admin console.')
      store.signIn(r.token, r.user)
      navigate(admin ? '/admin' : from ?? '/app', { replace: true })
    } catch (e) {
      setErr(errorText(e))
    } finally {
      setBusy(false)
    }
  }
  return (
    <>
      <form onSubmit={submit} className="mt-7 grid gap-4">
        <Field label={admin ? 'Admin email' : 'Email or mobile'}><input className="input" value={id} onChange={(e) => setId(e.target.value)} autoComplete="username" /></Field>
        <Field label="Password"><Password value={password} onChange={setPassword} /></Field>
        {err && <Alert tone="error">{err}</Alert>}
        <button className="btn btn-dark" disabled={busy}>{busy ? <Loader2 size={17} className="animate-spin" /> : <Lock size={16} />} {admin ? 'Sign in' : 'Log in'}</button>
      </form>
      <div className="mt-6 grid gap-2 rounded-2xl bg-surface-2 p-4 text-sm">
        <div className="flex items-center justify-between"><strong>Demo {admin ? 'admin' : 'customer'}</strong><SimBadge>Synthetic</SimBadge></div>
        <span className="break-all text-muted">{demo.login} · {demo.password}</span>
        <button type="button" className="btn btn-light btn-xs w-fit" onClick={() => { setId(demo.login); setPassword(demo.password) }}>Fill demo credentials</button>
      </div>
    </>
  )
}

// ================= Customer login =================
export function Login() {
  const user = useApp((s) => s.user)
  if (user) return <Navigate to={user.role === 'ADMIN' ? '/admin' : '/app'} replace />
  return (
    <AuthFrame side={<Side title="Welcome back to calmer cover." text="Check your policies, track claims and get answers from your policy wording." />}>
      <h1 className="text-[34px] font-medium tracking-[-0.04em]">Log in</h1>
      <p className="mt-1 text-muted">Customer account. New here? <Link to="/register" className="font-semibold text-ink underline underline-offset-4">Create an account</Link></p>
      <SignInForm />
      <p className="mt-5 text-center text-sm text-muted">Administrator? <Link to="/admin/login" className="font-semibold text-ink">Admin console →</Link></p>
    </AuthFrame>
  )
}

// ================= Registration: details → OTP → account =================
const STEPS = ['Your details', 'Verify mobile', 'Done']
type RegForm = { full_name: string; dob: string; email: string; mobile: string; pan: string; pin_code: string; password: string; confirm_password: string }

export function Register() {
  const user = useApp((s) => s.user)
  const [step, setStep] = useState(0)
  const [f, setF] = useState<RegForm>({ full_name: '', dob: '', email: '', mobile: '', pan: '', pin_code: '', password: '', confirm_password: '' })
  const [consentTerms, setConsentTerms] = useState(false)
  const [consentKyc, setConsentKyc] = useState(false)
  const [reminders, setReminders] = useState(true)
  const [errors, setErrors] = useState<Record<string, string>>({})
  const [err, setErr] = useState('')
  const [busy, setBusy] = useState(false)
  const [otp, setOtp] = useState('')
  const [demoCode, setDemoCode] = useState('')
  const set = (k: keyof RegForm) => (e: ChangeEvent<HTMLInputElement>) =>
    setF((x) => ({ ...x, [k]: k === 'pan' ? e.target.value.toUpperCase() : e.target.value }))

  if (user && step < 2) return <Navigate to={user.role === 'ADMIN' ? '/admin' : '/app'} replace />

  // Quick checks in the browser; the server validates everything again and its messages win.
  const validate = () => {
    const e: Record<string, string> = {}
    if (f.full_name.trim().length < 2) e.full_name = 'Enter your full name as on PAN'
    if (!f.dob) e.dob = 'Enter your date of birth'
    else if (ageFromDob(f.dob) < 18) e.dob = 'You must be at least 18 years old'
    if (!/^\S+@\S+\.\S+$/.test(f.email)) e.email = 'Enter a valid email address'
    if (!/^[6-9]\d{9}$/.test(f.mobile)) e.mobile = 'Enter a valid 10-digit Indian mobile number'
    if (!/^[A-Z]{5}\d{4}[A-Z]$/.test(f.pan)) e.pan = 'PAN format: ABCDE1234F'
    if (!/^[1-9]\d{5}$/.test(f.pin_code)) e.pin_code = 'PIN code must be 6 digits'
    if (f.password.length < 8 || !/\d/.test(f.password) || !/[A-Za-z]/.test(f.password) || !/[^A-Za-z0-9]/.test(f.password)) e.password = 'At least 8 characters with a letter, a number and a symbol'
    if (f.confirm_password !== f.password) e.confirm_password = 'Passwords do not match'
    if (!consentTerms) e.consent_terms = 'Please accept the Terms of Use and Privacy Policy'
    if (!consentKyc) e.consent_kyc = 'Please consent to KYC using your PAN and address'
    setErrors(e)
    return !Object.keys(e).length
  }

  const run = async (fn: () => Promise<void>) => {
    setErr('')
    setBusy(true)
    try {
      await fn()
    } catch (e) {
      const fe = fieldErrors(e)
      if (Object.keys(fe).length) {
        setErrors(fe)
        if (fe.code) setErr(fe.code)
        else if (step === 1) { setStep(0); setErr('Please fix the highlighted details.') }
      } else setErr(errorText(e))
    } finally {
      setBusy(false)
    }
  }

  const requestOtp = () => run(async () => {
    const r = await sendOtp(f.mobile)
    setDemoCode(r.demoCode)
    setOtp('')
    setStep(1)
  })

  const createAccount = () => run(async () => {
    await verifyOtp(f.mobile, otp)
    const r = await register({ ...f, full_name: f.full_name.trim(), email: f.email.trim(), consent_terms: consentTerms, consent_kyc: consentKyc, renewal_reminders: reminders })
    store.signIn(r.token, r.user)
    setStep(2)
  })

  const check = (label: ReactNode, v: boolean, on: (b: boolean) => void, error?: string) => (
    <label className="grid gap-1 text-sm">
      <span className="flex items-start gap-2.5"><input type="checkbox" className="mt-0.5 h-4 w-4 accent-ink" checked={v} onChange={(e) => on(e.target.checked)} /><span>{label}</span></span>
      {error && <span className="err pl-6">{error}</span>}
    </label>
  )

  return (
    <AuthFrame side={<Side title="Cover in minutes, not days." text="Register once, verify your mobile with an OTP, then buy and manage policies end to end." />}>
      <div className="mb-6"><Stepper steps={STEPS} current={step} /></div>

      {step === 0 && (
        <form onSubmit={(e) => { e.preventDefault(); if (validate()) requestOtp() }} className="grid gap-3.5" noValidate>
          <div>
            <h1 className="text-[32px] font-medium tracking-[-0.04em]">Create your account</h1>
            <p className="mt-1 text-muted">Already registered? <Link to="/login" className="font-semibold text-ink underline underline-offset-4">Log in</Link></p>
          </div>
          <Field label="Full name (as per PAN)" error={errors.full_name}><input className="input" value={f.full_name} onChange={set('full_name')} autoComplete="name" /></Field>
          <div className="grid gap-3.5 sm:grid-cols-2">
            <Field label="Date of birth" error={errors.dob}><input className="input" type="date" value={f.dob} onChange={set('dob')} max={new Date().toISOString().slice(0, 10)} /></Field>
            <Field label="PIN code" error={errors.pin_code}><input className="input" inputMode="numeric" maxLength={6} value={f.pin_code} onChange={set('pin_code')} /></Field>
          </div>
          <Field label="Email" error={errors.email}><input className="input" type="email" value={f.email} onChange={set('email')} autoComplete="email" /></Field>
          <div className="grid gap-3.5 sm:grid-cols-2">
            <Field label="Mobile" error={errors.mobile}><input className="input" inputMode="tel" maxLength={10} value={f.mobile} onChange={set('mobile')} placeholder="9876543210" /></Field>
            <Field label="PAN" error={errors.pan} hint="Stored encrypted, shown masked"><input className="input uppercase" maxLength={10} value={f.pan} onChange={set('pan')} placeholder="ABCDE1234F" /></Field>
          </div>
          <div className="grid gap-3.5 sm:grid-cols-2">
            <Field label="Password" error={errors.password}><Password value={f.password} onChange={(v) => setF((x) => ({ ...x, password: v }))} autoComplete="new-password" /></Field>
            <Field label="Confirm password" error={errors.confirm_password}><Password value={f.confirm_password} onChange={(v) => setF((x) => ({ ...x, confirm_password: v }))} autoComplete="new-password" /></Field>
          </div>
          <div className="grid gap-2 rounded-2xl bg-surface-2 p-4">
            {check('I accept the Terms of Use and Privacy Policy.', consentTerms, setConsentTerms, errors.consent_terms)}
            {check('I consent to KYC verification using my PAN and address.', consentKyc, setConsentKyc, errors.consent_kyc)}
            {check(<span className="text-muted">Send me renewal reminders.</span>, reminders, setReminders)}
          </div>
          {err && <Alert tone="error">{err}</Alert>}
          <button className="btn btn-dark mt-1" disabled={busy}>{busy ? <Loader2 size={17} className="animate-spin" /> : <Smartphone size={16} />} Send OTP</button>
          <p className="text-center text-xs text-muted">Public registration creates a customer account only.</p>
        </form>
      )}

      {step === 1 && (
        <form onSubmit={(e) => { e.preventDefault(); createAccount() }} className="grid gap-4">
          <div>
            <h1 className="text-[32px] font-medium tracking-[-0.04em]">Verify your mobile</h1>
            <p className="mt-1 text-muted">We sent a 6-digit code to +91 {f.mobile.slice(0, 2)}XXXXXX{f.mobile.slice(-2)}.</p>
          </div>
          {demoCode && <Alert tone="info"><b>Sandbox OTP:</b> your code is <b className="tracking-widest">{demoCode}</b>. No SMS is sent in this demo.</Alert>}
          <Field label="One-time password">
            <input className="input text-center text-2xl font-semibold tracking-[0.5em]" inputMode="numeric" maxLength={6} value={otp} onChange={(e) => setOtp(e.target.value.replace(/\D/g, ''))} autoFocus />
          </Field>
          {err && <Alert tone="error">{err}</Alert>}
          <button className="btn btn-dark" disabled={busy || otp.length !== 6}>{busy ? <Loader2 size={17} className="animate-spin" /> : <KeyRound size={16} />} Verify & create account</button>
          <div className="flex justify-between text-sm">
            <button type="button" className="font-semibold text-muted" onClick={() => setStep(0)}>← Edit details</button>
            <button type="button" className="font-semibold" disabled={busy} onClick={requestOtp}>Resend OTP</button>
          </div>
        </form>
      )}

      {step === 2 && (
        <div className="grid gap-4 text-center">
          <span className="mx-auto grid h-16 w-16 place-items-center rounded-full bg-lime"><ShieldCheck size={28} /></span>
          <h1 className="text-[32px] font-medium tracking-[-0.04em]">You're all set</h1>
          <p className="text-muted">Mobile verified and KYC {user?.kycStatus === 'VERIFIED' ? 'verified' : 'pending'}. You can now buy policies and raise claims.</p>
          <div className="grid gap-2 sm:grid-cols-2">
            <Link to="/plans" className="btn btn-dark">Explore plans <ArrowRight size={16} /></Link>
            <Link to="/app" className="btn btn-light">Go to dashboard</Link>
          </div>
        </div>
      )}
    </AuthFrame>
  )
}

// ================= Admin login =================
export function AdminLogin() {
  const user = useApp((s) => s.user)
  if (user?.role === 'ADMIN') return <Navigate to="/admin" replace />
  return (
    <AuthFrame side={<Side title="Operations console." text="Manage plans, base rates and rating factors, and review the audit log." />}>
      <span className="chip chip-dark mb-3 w-fit">Admin</span>
      <h1 className="text-[34px] font-medium tracking-[-0.04em]">Admin sign in</h1>
      <p className="mt-1 text-muted">Admin accounts are seeded. There is no admin registration.</p>
      <SignInForm admin />
      <p className="mt-5 text-center text-sm text-muted"><Link to="/login" className="font-semibold text-ink">← Customer login</Link></p>
    </AuthFrame>
  )
}
