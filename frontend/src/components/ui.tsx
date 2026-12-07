import { createContext, useCallback, useContext, useEffect, useState, type CSSProperties, type ReactNode } from 'react'
import { AlertTriangle, Check, CheckCircle2, FlaskConical, Inbox, Loader2, X, XCircle, type LucideIcon } from 'lucide-react'
import { cx, initials } from '@/utils/format'

// ---------- Card ----------
export function Card({ title, icon: Icon, action, children, className, style }: { title?: ReactNode; icon?: LucideIcon; action?: ReactNode; children: ReactNode; className?: string; style?: CSSProperties }) {
  return (
    <section className={cx('card', className)} style={style}>
      {(title || action) && (
        <div className="card-head">
          <h3 className="card-title">
            {Icon && <span className="card-icon"><Icon size={17} /></span>}
            {title}
          </h3>
          {action}
        </div>
      )}
      {children}
    </section>
  )
}

export function Stat({ label, value, note, icon: Icon, accent }: { label: string; value: ReactNode; note?: ReactNode; icon: LucideIcon; accent?: 'lime' | 'lavender' | 'dark' }) {
  return (
    <div className={cx('card grid gap-0.5', accent === 'dark' && '!bg-dark text-white', accent === 'lime' && '!bg-lime')}>
      <span className={cx('card-icon mb-3', accent === 'dark' && '!bg-dark-2 !text-lime', accent === 'lime' && '!bg-ink !text-lime', accent === 'lavender' && '!bg-lavender-soft !text-lavender-ink')}>
        <Icon size={18} />
      </span>
      <span className={cx('text-[13.5px]', accent === 'dark' ? 'text-[#b9b9c2]' : accent === 'lime' ? 'text-[#4d5a14]' : 'text-muted')}>{label}</span>
      <strong className="kpi">{value}</strong>
      {note && <span className={cx('text-[12.5px]', accent === 'dark' ? 'text-[#8b8b94]' : accent === 'lime' ? 'text-[#4d5a14]' : 'text-muted')}>{note}</span>}
    </div>
  )
}

// ---------- Status pill ----------
const STATUS_TONE: Record<string, string> = {
  ACTIVE: 'green', VERIFIED: 'green', ACCEPTED: 'green', SUCCESS: 'green', APPROVED: 'green', SETTLED: 'green', INDEXED: 'green', OK: 'green', PAID: 'green',
  PENDING: 'amber', REFERRED: 'amber', UNDER_REVIEW: 'amber', INDEXING: 'amber', QUEUED: 'amber', SUBMITTED: 'blue', INTIMATED: 'blue', DOCUMENTS_RECEIVED: 'blue', NO_MATCH: 'amber', DRAFT: 'grey',
  DECLINED: 'red', FAILED: 'red', REJECTED: 'red', ERROR: 'red', NOT_FOUND: 'grey', EXPIRED: 'grey', CANCELLED: 'grey', NOT_STARTED: 'grey',
  RECEIVED: 'green', DUE: 'amber', DOCUMENTS_COMPLETE: 'blue', ELIGIBILITY_CHECK: 'amber', DECIDED: 'green', INACTIVE: 'grey', UPCOMING: 'blue',
}
/** Backend policy status ("Active", "Expired", "Cancelled", "Starts on 26 Nov 2026") → tone key */
export const policyTone = (s: string) => (s.startsWith('Starts') ? 'UPCOMING' : s.toUpperCase())
export const pretty = (s: string) => s.replace(/_/g, ' ').toLowerCase().replace(/^\w/, (c) => c.toUpperCase())
export function Status({ value, label }: { value: string; label?: string }) {
  return <span className={cx('status', `status-${STATUS_TONE[value] ?? 'grey'}`)}>{label ?? pretty(value)}</span>
}

// ---------- Stepper ----------
export function Stepper({ steps, current }: { steps: string[]; current: number }) {
  return (
    <ol className="flex items-center gap-2 overflow-x-auto pb-1 [scrollbar-width:none]">
      {steps.map((s, i) => {
        const state = i < current ? 'done' : i === current ? 'now' : 'todo'
        return (
          <li key={s} className="flex flex-none items-center gap-2">
            <span className={cx('grid h-7 w-7 place-items-center rounded-full text-xs font-bold', state === 'done' && 'bg-ink text-lime', state === 'now' && 'bg-lime text-ink ring-2 ring-ink', state === 'todo' && 'bg-surface-3 text-muted')}>
              {state === 'done' ? <Check size={14} strokeWidth={3} /> : i + 1}
            </span>
            <span className={cx('whitespace-nowrap text-[13px] font-semibold', state === 'todo' ? 'text-muted' : 'text-ink')}>{s}</span>
            {i < steps.length - 1 && <span className={cx('h-px w-6 sm:w-10', i < current ? 'bg-ink' : 'bg-line')} />}
          </li>
        )
      })}
    </ol>
  )
}
export const PURCHASE_STEPS = ['Quote', 'Proposal', 'Underwriting', 'Payment', 'Policy']

// ---------- States ----------
export function Spinner({ label = 'Loading…', className }: { label?: string; className?: string }) {
  return (
    <div className={cx('flex items-center justify-center gap-2.5 py-10 text-sm font-medium text-muted', className)}>
      <Loader2 size={18} className="animate-spin" /> {label}
    </div>
  )
}

export function Skeleton({ className }: { className?: string }) {
  return <div className={cx('animate-pulse rounded-2xl bg-surface-3', className)} />
}

export function Empty({ title, text, action, icon: Icon = Inbox }: { title: string; text?: string; action?: ReactNode; icon?: LucideIcon }) {
  return (
    <div className="grid place-items-center gap-2 px-4 py-12 text-center">
      <span className="card-icon h-12 w-12"><Icon size={22} /></span>
      <strong className="mt-1 text-base font-semibold">{title}</strong>
      {text && <p className="max-w-sm text-sm text-muted">{text}</p>}
      {action && <div className="mt-2">{action}</div>}
    </div>
  )
}

export function Alert({ tone = 'info', children, className }: { tone?: 'info' | 'error' | 'success' | 'warn'; children: ReactNode; className?: string }) {
  const map = {
    info: ['bg-lavender-soft text-lavender-ink', FlaskConical],
    error: ['bg-[#fdecec] text-[#c0262d]', XCircle],
    success: ['bg-[#ecf8e3] text-[#3f7a12]', CheckCircle2],
    warn: ['bg-[#fff4dc] text-[#a86500]', AlertTriangle],
  } as const
  const [c, Icon] = map[tone]
  return (
    <div role={tone === 'error' ? 'alert' : 'status'} className={cx('flex items-start gap-2.5 rounded-2xl px-4 py-3 text-[13.5px] font-medium', c, className)}>
      <Icon size={17} className="mt-0.5 flex-none" />
      <div className="min-w-0">{children}</div>
    </div>
  )
}

/** Badge that marks a simulated operation, so demo flows are never mistaken for real ones. */
export function SimBadge({ children = 'Simulated' }: { children?: ReactNode }) {
  return (
    <span className="chip chip-lavender" title="This is a simulated operation — no real verification, payment or AI processing takes place.">
      <FlaskConical size={12} /> {children}
    </span>
  )
}

export function Avatar({ name, size = 40, className }: { name: string; size?: number; className?: string }) {
  return (
    <span className={cx('inline-grid flex-none place-items-center rounded-full bg-lavender font-bold text-ink', className)} style={{ width: size, height: size, fontSize: size * 0.36 }}>
      {initials(name)}
    </span>
  )
}

export function Seg<T extends string>({ value, options, onChange }: { value: T; options: { value: T; label: ReactNode }[]; onChange: (v: T) => void }) {
  return (
    <div className="seg" role="tablist">
      {options.map((o) => (
        <button key={o.value} role="tab" aria-selected={o.value === value} className={cx(o.value === value && 'active')} onClick={() => onChange(o.value)}>
          {o.label}
        </button>
      ))}
    </div>
  )
}

export function Field({ label, error, hint, children, className }: { label: string; error?: string; hint?: ReactNode; children: ReactNode; className?: string }) {
  return (
    <label className={cx('field', className)}>
      <span className="label">{label}</span>
      {children}
      {error ? <span className="err">{error}</span> : hint ? <span className="hint">{hint}</span> : null}
    </label>
  )
}

export function Toggle({ checked, onChange, label }: { checked: boolean; onChange: (v: boolean) => void; label?: string }) {
  return (
    <button type="button" role="switch" aria-checked={checked} aria-label={label} onClick={() => onChange(!checked)} className={cx('relative h-6 w-11 flex-none rounded-full transition', checked ? 'bg-ink' : 'bg-surface-3')}>
      <span className={cx('absolute top-0.5 h-5 w-5 rounded-full transition-all', checked ? 'left-[22px] bg-lime' : 'left-0.5 bg-white shadow')} />
    </button>
  )
}

// ---------- Modal ----------
export function Modal({ open, onClose, title, children, wide }: { open: boolean; onClose: () => void; title: ReactNode; children: ReactNode; wide?: boolean }) {
  useEffect(() => {
    if (!open) return
    const k = (e: KeyboardEvent) => e.key === 'Escape' && onClose()
    window.addEventListener('keydown', k)
    document.body.style.overflow = 'hidden'
    return () => {
      window.removeEventListener('keydown', k)
      document.body.style.overflow = ''
    }
  }, [open, onClose])
  if (!open) return null
  return (
    <div className="fixed inset-0 z-[80] grid place-items-center bg-ink/40 p-3 sm:p-6" onMouseDown={onClose}>
      <div role="dialog" aria-modal="true" className={cx('max-h-[92vh] w-full animate-rise overflow-y-auto rounded-card bg-surface p-5 shadow-lg sm:p-6', wide ? 'max-w-3xl' : 'max-w-lg')} onMouseDown={(e) => e.stopPropagation()}>
        <div className="mb-4 flex items-center justify-between gap-3">
          <h2 className="text-xl font-semibold tracking-tight">{title}</h2>
          <button className="icon-btn h-9 w-9" onClick={onClose} aria-label="Close"><X size={17} /></button>
        </div>
        {children}
      </div>
    </div>
  )
}

// ---------- Toasts ----------
type Toast = { id: number; text: string; tone: 'success' | 'error' | 'info' }
const ToastCtx = createContext<(text: string, tone?: Toast['tone']) => void>(() => {})
export const useToast = () => useContext(ToastCtx)

export function ToastProvider({ children }: { children: ReactNode }) {
  const [toasts, setToasts] = useState<Toast[]>([])
  const push = useCallback((text: string, tone: Toast['tone'] = 'success') => {
    const id = Date.now() + Math.random()
    setToasts((t) => [...t, { id, text, tone }])
    setTimeout(() => setToasts((t) => t.filter((x) => x.id !== id)), 3500)
  }, [])
  return (
    <ToastCtx.Provider value={push}>
      {children}
      <div className="pointer-events-none fixed bottom-4 right-4 z-[90] grid gap-2">
        {toasts.map((t) => (
          <div key={t.id} className="flex animate-rise items-center gap-2.5 rounded-2xl bg-ink px-4 py-3 text-sm font-medium text-white shadow-lg">
            {t.tone === 'error' ? <XCircle size={17} className="text-[#ff8a8e]" /> : t.tone === 'info' ? <FlaskConical size={17} className="text-lavender" /> : <CheckCircle2 size={17} className="text-lime" />}
            {t.text}
          </div>
        ))}
      </div>
    </ToastCtx.Provider>
  )
}

export function PageHead({ title, sub, actions }: { title: ReactNode; sub?: ReactNode; actions?: ReactNode }) {
  return (
    <div className="mb-5 flex flex-wrap items-end justify-between gap-4">
      <div>
        <h1 className="page-title">{title}</h1>
        {sub && <p className="mt-1 text-muted">{sub}</p>}
      </div>
      {actions && <div className="flex flex-wrap items-center gap-2.5">{actions}</div>}
    </div>
  )
}
