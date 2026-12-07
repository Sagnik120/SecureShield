import { useState, type FormEvent } from 'react'
import { Link, useLocation, useNavigate, useParams } from 'react-router-dom'
import {
  ArrowRight, BadgeIndianRupee, Bell, Bot, CalendarClock, Check, ClipboardList, CreditCard, FilePlus2, FileText, Hourglass, Loader2,
  MessageSquareText, RefreshCcw, ShieldCheck, Sparkles, Stethoscope, Upload, UserCheck, Wallet, X,
} from 'lucide-react'
import type { Claim, DocType, Policy, QuoteMember } from '@/types'
import { COVERS, type Cover } from '@/types'
import { cancelPolicy, fullError, getClaim, myClaims, myPolicies, myQuotes, raiseClaim, uploadClaimDoc } from '@/services/api'
import { store, useApp } from '@/store/app'
import { useAsync } from '@/hooks/useAsync'
import { Alert, Card, Empty, Field, Modal, PageHead, Seg, SimBadge, Spinner, Stat, Status, policyTone, pretty, useToast } from '@/components/ui'
import { ageFromDob, cx, date, dateTime, inr, lakh, maskMobile } from '@/utils/format'

const DOCS: { type: DocType; label: string; hint: string }[] = [
  { type: 'ID_CARD', label: 'Health card or ID', hint: 'Required' },
  { type: 'DOCTORS_ADVICE', label: "Doctor's advice", hint: 'Required' },
  { type: 'COST_ESTIMATE', label: 'Cost estimate', hint: 'Required' },
  { type: 'DISCHARGE_SUMMARY', label: 'Discharge summary', hint: 'After discharge' },
]
const MAX_BYTES = 5 * 1024 * 1024
const fileProblem = (f: File) =>
  !['application/pdf', 'image/jpeg', 'image/png'].includes(f.type) ? 'Upload a PDF, JPG or PNG' : f.size > MAX_BYTES ? 'The file must be 5 MB or smaller' : ''
const isActive = (p: Policy) => p.status === 'Active'
const relLabel = (r: string) => (r === 'self' ? 'Self' : r === 'spouse' ? 'Spouse' : 'Child')

/** Renewal: a new quote for the same plan, members a year older. */
function useRenew() {
  const navigate = useNavigate()
  return (p: Policy) => {
    const members: QuoteMember[] = p.members.map((m) => ({ relationship: m.relationship, age: ageFromDob(m.dob) }))
    const cover = (COVERS.includes(p.sumInsured as Cover) ? p.sumInsured : 1000000) as Cover
    store.setDraft({ planId: p.planId, planName: p.planName, cover, members, addons: [] })
    navigate('/app/quote')
  }
}

// ================= Dashboard =================
export function CustomerDashboard() {
  const user = useApp((s) => s.user)!
  const policies = useAsync(myPolicies, [])
  const claims = useAsync(myClaims, [])
  const quotes = useAsync(myQuotes, [])
  const renew = useRenew()
  const all = policies.data?.policies ?? []
  const active = all.filter(isActive)
  const open = (claims.data?.claims ?? []).filter((c) => c.status !== 'DECIDED')
  const renewals = all.filter((p) => p.renewal.canRenew && (p.renewal.dueSoon || p.renewal.inGracePeriod))
  const totalSI = active.reduce((s, p) => s + p.sumInsured, 0)
  const recentQuotes = (quotes.data?.quotes ?? []).filter((q) => !q.expired).slice(0, 4)

  return (
    <div>
      <PageHead title={`Hello, ${(user.fullName ?? 'there').split(' ')[0]}`} sub="Here's what's happening with your cover." actions={
        <>
          <Link to="/ask" className="btn btn-light btn-sm"><MessageSquareText size={16} /> Ask SecureShield</Link>
          <Link to="/plans" className="btn btn-dark btn-sm">Buy a plan <ArrowRight size={16} /></Link>
        </>
      } />
      {user.kycStatus !== 'VERIFIED' && <Alert tone="warn" className="mb-4">Your KYC is {pretty(user.kycStatus ?? 'PENDING').toLowerCase()}. It is completed when your mobile number is verified.</Alert>}
      {(policies.error || claims.error) && <Alert tone="error" className="mb-4">{policies.error || claims.error}</Alert>}
      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <Stat icon={ShieldCheck} label="Active policies" value={policies.loading ? '…' : active.length} note={`${lakh(totalSI)} total cover`} accent="dark" />
        <Stat icon={Stethoscope} label="Open claims" value={claims.loading ? '…' : open.length} note={open[0] ? `Latest: ${pretty(open[0].status)}` : 'No open claims'} />
        <Stat icon={CalendarClock} label="Renewals due" value={renewals.length} note={renewals[0] ? `Next: ${date(renewals[0].endDate)}` : 'Nothing due in 30 days'} accent={renewals.length ? 'lime' : undefined} />
        <Stat icon={UserCheck} label="KYC status" value={<span className="text-[26px]">{pretty(user.kycStatus ?? 'PENDING')}</span>} note={`PAN ${user.panMasked ?? '—'}`} accent="lavender" />
      </div>

      <div className="mt-4 grid gap-4 xl:grid-cols-[1.7fr_1fr]">
        <Card title="Active policies" icon={ShieldCheck} action={<Link to="/app/policies" className="link">View all <ArrowRight size={15} /></Link>}>
          {policies.loading && !policies.data ? <Spinner /> : active.length ? (
            <div className="grid gap-3">
              {active.map((p) => {
                const left = p.renewal.daysUntilRenewal
                const pct = Math.max(0, Math.min(100, 100 - (left / 365) * 100))
                return (
                  <div key={p.id} className="grid gap-3 rounded-2xl bg-surface-2 p-4 sm:grid-cols-[1fr_auto] sm:items-center">
                    <div className="min-w-0">
                      <div className="flex flex-wrap items-center gap-2"><strong className="text-[17px]">{p.planName}</strong><Status value={policyTone(p.status)} label={p.status} /></div>
                      <div className="text-[13px] text-muted">{p.policyNo} · {lakh(p.sumInsured)} · {p.members.length} member{p.members.length > 1 ? 's' : ''}</div>
                      <div className="mt-2.5 h-2 overflow-hidden rounded-full bg-white"><i className="block h-full rounded-full bg-indigo" style={{ width: `${pct}%` }} /></div>
                      <div className="mt-1 text-[12px] text-muted">{left} days left · renews {date(p.endDate)}</div>
                    </div>
                    <div className="flex gap-2">
                      <Link to="/app/claims/new" state={{ policyId: p.id }} className="btn btn-light btn-xs">Claim</Link>
                      <Link to="/app/policies" className="btn btn-dark btn-xs">Details</Link>
                    </div>
                  </div>
                )
              })}
            </div>
          ) : <Empty icon={ShieldCheck} title="No active policies" text="Get a quote in under a minute." action={<Link to="/plans" className="btn btn-dark btn-sm">Explore plans</Link>} />}
        </Card>

        <Card title="Quick actions" icon={Sparkles}>
          <div className="grid grid-cols-2 gap-2.5">
            {[
              ['/plans', BadgeIndianRupee, 'Get a quote'],
              ['/app/claims/new', FilePlus2, 'Raise a claim'],
              ['/app/claims', ClipboardList, 'Track claims'],
              ['/advisor', Bot, 'AI Advisor'],
              ['/ask', MessageSquareText, 'Ask a question'],
              ['/app/profile', Bell, 'My profile'],
            ].map(([to, Icon, l]) => {
              const I = Icon as typeof Bot
              return <Link key={to as string} to={to as string} className="flex flex-col gap-3 rounded-2xl bg-surface-2 p-4 text-sm font-semibold transition hover:bg-surface-3"><I size={20} /> {l as string}</Link>
            })}
          </div>
        </Card>
      </div>

      <div className="mt-4 grid gap-4 xl:grid-cols-3">
        <Card title="Open claims" icon={Stethoscope} action={<Link to="/app/claims" className="link">All <ArrowRight size={15} /></Link>}>
          {open.length ? <ul className="grid gap-2">{open.map((cl) => (
            <li key={cl.id}><Link to={`/app/claims/${cl.id}`} className="flex items-center justify-between gap-3 rounded-2xl bg-surface-2 p-3.5 hover:bg-surface-3">
              <span className="min-w-0 flex-1"><b className="block truncate">{cl.member} · {cl.hospital}</b><span className="text-[12.5px] text-muted">{cl.claimNo} · {inr(cl.estimate)}</span></span><span className="flex-none"><Status value={cl.status} /></span>
            </Link></li>
          ))}</ul> : <Empty title="No open claims" />}
        </Card>
        <Card title="Renewal reminders" icon={CalendarClock}>
          {renewals.length ? <ul className="grid gap-2">{renewals.map((p) => (
            <li key={p.id} className="flex items-center justify-between gap-3 rounded-2xl bg-surface-2 p-3.5">
              <span className="min-w-0"><b className="block">{p.planName}</b><span className={cx('text-[12.5px]', p.renewal.inGracePeriod ? 'font-semibold text-[#c0262d]' : 'text-muted')}>{p.renewal.inGracePeriod ? `In ${p.renewal.graceDays}-day grace period` : `Renews in ${p.renewal.daysUntilRenewal} days`} · {date(p.endDate)}</span></span>
              <button className="btn btn-dark btn-xs" onClick={() => renew(p)}><RefreshCcw size={13} /> Renew</button>
            </li>
          ))}</ul> : <Empty title="No renewals in the next 30 days" />}
        </Card>
        <Card title="Saved quotes" icon={Hourglass}>
          {recentQuotes.length ? <ul className="grid gap-2">{recentQuotes.map((q) => (
            <li key={q.id}><Link to={`/app/proposal/${encodeURIComponent(q.quoteRef)}`} className="flex items-center justify-between gap-3 rounded-2xl bg-surface-2 p-3 text-sm hover:bg-surface-3">
              <span className="min-w-0"><b className="block truncate">{q.planName} · {lakh(q.sumInsured)}</b><span className="text-[12px] text-muted">{q.quoteRef} · valid till {date(q.validTill)}</span></span>
              <span className="font-semibold tabular-nums">{inr(q.total)}</span>
            </Link></li>
          ))}</ul> : <Empty title="No saved quotes" text="Quotes you save are kept for 7 days." />}
        </Card>
      </div>
    </div>
  )
}

// ================= My policies =================
export function MyPolicies() {
  const { data, error, loading, reload } = useAsync(myPolicies, [])
  const toast = useToast()
  const renew = useRenew()
  const [tab, setTab] = useState<'CURRENT' | 'PAST'>('CURRENT')
  const [open, setOpen] = useState<Policy | null>(null)
  const [card, setCard] = useState<Policy | null>(null)
  const [cancel, setCancel] = useState<Policy | null>(null)
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')
  const current = (p: Policy) => p.status === 'Active' || p.status.startsWith('Starts')
  const policies = (data?.policies ?? []).filter((p) => (tab === 'CURRENT' ? current(p) : !current(p)))

  const doCancel = async () => {
    if (!cancel) return
    setBusy(true)
    setErr('')
    try {
      const r = await cancelPolicy(cancel.id)
      toast(`Policy cancelled. Refund ${inr(r.refundAmount ?? 0)}`)
      setCancel(null)
      reload()
    } catch (e) {
      setErr(fullError(e))
    } finally {
      setBusy(false)
    }
  }

  return (
    <div>
      <PageHead title="My policies" sub="Policy details, renewals, free-look cancellation and digital health cards." actions={<Seg value={tab} onChange={setTab} options={[{ value: 'CURRENT', label: 'Current' }, { value: 'PAST', label: 'Expired & cancelled' }]} />} />
      {error && <Alert tone="error" className="mb-4">{error}</Alert>}
      {loading && !data ? <Spinner /> : policies.length ? (
        <div className="grid gap-4 lg:grid-cols-2">
          {policies.map((p) => (
            <article key={p.id} className="card grid gap-4">
              <div className="flex items-start justify-between gap-3">
                <div><h3 className="text-xl font-semibold">{p.planName}</h3><p className="text-[13px] tabular-nums text-muted">{p.policyNo} · {p.insurer}</p></div>
                <Status value={policyTone(p.status)} label={p.status} />
              </div>
              <dl className="grid grid-cols-2 gap-3 rounded-2xl bg-surface-2 p-4 text-sm sm:grid-cols-4">
                {[['Sum insured', lakh(p.sumInsured)], ['Premium', inr(p.premiumPaid)], ['Valid from', date(p.startDate)], ['Valid till', date(p.endDate)]].map(([k, v]) => <div key={k}><dt className="text-[12.5px] text-muted">{k}</dt><dd className="font-semibold">{v}</dd></div>)}
              </dl>
              <div className="flex flex-wrap gap-1.5">{p.members.map((m) => <span key={m.id} className="chip">{m.name} · {relLabel(m.relationship)}</span>)}</div>
              {p.renewal.dueSoon && <Alert tone="warn">Renewal due in {p.renewal.daysUntilRenewal} days.</Alert>}
              {p.renewal.inGracePeriod && <Alert tone="warn">Expired — you are in the {p.renewal.graceDays}-day grace period. Renew now to keep continuity.</Alert>}
              {p.refundAmount != null && <Alert tone="info">Cancelled in the free-look period. Refund: <b>{inr(p.refundAmount)}</b></Alert>}
              <div className="flex flex-wrap gap-2">
                <button className="btn btn-light btn-sm" onClick={() => setOpen(p)}><FileText size={15} /> Details</button>
                <button className="btn btn-light btn-sm" onClick={() => setCard(p)}><CreditCard size={15} /> Health card</button>
                {isActive(p) && <Link to="/app/claims/new" state={{ policyId: p.id }} className="btn btn-light btn-sm"><FilePlus2 size={15} /> Claim</Link>}
                {p.canCancel && <button className="btn btn-danger btn-sm" onClick={() => { setErr(''); setCancel(p) }}><X size={15} /> Free-look cancel</button>}
                {p.renewal.canRenew && <button className="btn btn-dark btn-sm" onClick={() => renew(p)}><RefreshCcw size={15} /> Renew</button>}
              </div>
            </article>
          ))}
        </div>
      ) : <Card><Empty icon={ShieldCheck} title={tab === 'CURRENT' ? 'No current policies' : 'No expired or cancelled policies'} action={tab === 'CURRENT' && <Link to="/plans" className="btn btn-dark btn-sm">Explore plans</Link>} /></Card>}

      <Modal open={!!open} onClose={() => setOpen(null)} title="Policy details" wide>
        {open && (
          <div className="grid gap-4">
            <dl className="grid gap-3 rounded-2xl bg-surface-2 p-4 text-sm sm:grid-cols-3">
              {[['Plan', open.planName], ['Policy number', open.policyNo], ['Status', open.status], ['Sum insured', lakh(open.sumInsured)], ['Premium paid', inr(open.premiumPaid)], ['Wording', open.wordingVersion], ['Start', date(open.startDate)], ['End', date(open.endDate)], ['Free-look ends', date(open.freeLookEnd)], ['Nominee', open.nominee ? `${open.nominee.name} (${open.nominee.relationship})` : '—']].map(([k, v]) => <div key={k}><dt className="text-[12.5px] text-muted">{k}</dt><dd className="font-semibold">{v}</dd></div>)}
            </dl>
            <div className="table-wrap"><table className="tbl"><thead><tr><th>Insured member</th><th>Relationship</th><th>Date of birth</th></tr></thead><tbody>
              {open.members.map((m) => <tr key={m.id}><td className="font-semibold">{m.name}</td><td>{relLabel(m.relationship)}</td><td>{date(m.dob)}</td></tr>)}
            </tbody></table></div>
            <div className="flex flex-wrap gap-2">
              <Link to={`/plans/${open.planId}`} className="btn btn-light btn-sm">Plan benefits</Link>
              <Link to={`/ask?plan=${open.planId}`} className="btn btn-light btn-sm"><MessageSquareText size={15} /> Ask about this policy</Link>
            </div>
          </div>
        )}
      </Modal>

      <Modal open={!!card} onClose={() => setCard(null)} title="Digital health card">
        {card && (
          <div className="grid gap-3">
            {card.members.map((m, i) => (
              <div key={m.id} className="relative overflow-hidden rounded-[20px] bg-dark p-5 text-white">
                <div className="absolute -right-10 -top-10 h-36 w-36 rounded-full bg-lime/15" />
                <div className="flex items-center justify-between"><span className="flex items-center gap-2 font-bold"><ShieldCheck size={18} className="text-lime" /> SecureShield</span><span className="chip bg-dark-2 text-lime">{card.planName}</span></div>
                <div className="mt-6 text-xl font-semibold">{m.name}</div>
                <div className="mt-3 grid grid-cols-3 gap-3 text-[12px] text-[#b9b9c2]">
                  <div>Member ID<b className="block text-sm text-white">{card.policyNo.slice(-6)}-{String(i + 1).padStart(2, '0')}</b></div>
                  <div>Valid till<b className="block text-sm text-white">{date(card.endDate)}</b></div>
                  <div>Insurer<b className="block text-sm text-white">{card.insurer}</b></div>
                </div>
              </div>
            ))}
            <p className="hint text-center">Show at any network hospital for cashless treatment (demo card).</p>
          </div>
        )}
      </Modal>

      <Modal open={!!cancel} onClose={() => setCancel(null)} title="Cancel in the free-look period?">
        {cancel && (
          <div className="grid gap-4 text-sm">
            <p>You are cancelling <b>{cancel.planName}</b> ({cancel.policyNo}). The free-look period ends on <b>{date(cancel.freeLookEnd)}</b>.</p>
            <p className="text-muted">The refund is the premium paid minus a proportionate risk premium for the days the policy was in force. If a claim was made, there is no refund. This cannot be undone.</p>
            {err && <Alert tone="error">{err}</Alert>}
            <div className="flex justify-end gap-2"><button className="btn btn-light btn-sm" onClick={() => setCancel(null)}>Keep policy</button><button className="btn btn-danger btn-sm" disabled={busy} onClick={doCancel}>{busy ? <Loader2 size={14} className="animate-spin" /> : <X size={14} />} Cancel policy</button></div>
          </div>
        )}
      </Modal>
    </div>
  )
}

// ================= Raise claim =================
export function RaiseClaim() {
  const navigate = useNavigate()
  const toast = useToast()
  const loc = useLocation()
  const preset = (loc.state as { policyId?: number } | null)?.policyId
  const { data, loading, error } = useAsync(myPolicies, [])
  const policies = (data?.policies ?? []).filter(isActive)
  const [f, setF] = useState({ policyId: 0, memberId: 0, hospital: '', admissionDate: new Date().toISOString().slice(0, 10), mode: 'CASHLESS' as Claim['mode'], cause: 'ILLNESS' as Claim['cause'], estimate: '', consumables: '', related: false })
  const [files, setFiles] = useState<Partial<Record<DocType, File>>>({})
  const [errors, setErrors] = useState<Record<string, string>>({})
  const [err, setErr] = useState('')
  const [busy, setBusy] = useState(false)

  if (loading && !data) return <Spinner />
  if (error) return <Alert tone="error">{error}</Alert>
  if (!policies.length) return (<><PageHead title="Raise a claim" /><Card><Empty icon={ShieldCheck} title="No active policy" text="You need an active policy to raise a claim." action={<Link to="/plans" className="btn btn-dark btn-sm">Explore plans</Link>} /></Card></>)
  const policyId = f.policyId || (policies.find((p) => p.id === preset) ?? policies[0]).id
  const policy = policies.find((p) => p.id === policyId)!

  const submit = async (e: FormEvent) => {
    e.preventDefault()
    const er: Record<string, string> = {}
    if (!f.memberId) er.member_id = 'Select the patient'
    if (f.hospital.trim().length < 3) er.hospital = 'Enter the hospital name'
    const est = +f.estimate
    if (!est || est <= 0) er.estimate = 'Enter the estimated amount'
    const cons = +(f.consumables || 0)
    if (cons < 0 || cons > est) er.consumables = 'Consumables must be between 0 and the estimate'
    setErrors(er)
    if (Object.keys(er).length) return
    setBusy(true)
    setErr('')
    try {
      let claim = await raiseClaim({ policy_id: policyId, member_id: f.memberId, hospital: f.hospital.trim(), admission_date: f.admissionDate, mode: f.mode, cause: f.cause, estimate: est, consumables: cons, related_to_declared_condition: f.related })
      const failed: string[] = []
      for (const d of DOCS) {
        const file = files[d.type]
        if (!file) continue
        try { claim = await uploadClaimDoc(claim.id, d.type, file) } catch { failed.push(d.label) }
      }
      toast(`Claim ${claim.claimNo} raised`)
      if (failed.length) toast(`Could not upload: ${failed.join(', ')}. Retry from the tracker.`, 'error')
      navigate(`/app/claims/${claim.id}`)
    } catch (e) {
      setErrors((x) => ({ ...x, ...((e as { fields?: Record<string, string> }).fields ?? {}) }))
      setErr(fullError(e, 'Could not raise the claim'))
    } finally {
      setBusy(false)
    }
  }

  return (
    <div>
      <PageHead title="Raise a claim" sub="Intimate a new claim and upload supporting documents." />
      <form onSubmit={submit} className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_400px]" noValidate>
        <div className="grid content-start gap-4">
          <Card title="Policy & patient" icon={ShieldCheck}>
            <div className="grid gap-3 sm:grid-cols-2">
              <Field label="Policy">
                <select className="input" value={policyId} onChange={(e) => setF({ ...f, policyId: +e.target.value, memberId: 0 })}>
                  {policies.map((p) => <option key={p.id} value={p.id}>{p.planName} · {p.policyNo}</option>)}
                </select>
              </Field>
              <Field label="Patient" error={errors.member_id}>
                <select className="input" value={f.memberId} onChange={(e) => setF({ ...f, memberId: +e.target.value })}>
                  <option value={0}>Select insured member</option>
                  {policy.members.map((m) => <option key={m.id} value={m.id}>{m.name} ({relLabel(m.relationship)})</option>)}
                </select>
              </Field>
            </div>
          </Card>
          <Card title="Hospitalisation details" icon={Stethoscope}>
            <div className="mb-4 grid gap-2 sm:grid-cols-2">
              {(['CASHLESS', 'REIMBURSEMENT'] as const).map((t) => (
                <button type="button" key={t} onClick={() => setF({ ...f, mode: t })} className={cx('rounded-2xl border p-4 text-left transition', f.mode === t ? 'border-ink bg-ink text-white' : 'border-line hover:border-[#c9c9d1]')}>
                  <b className="block">{pretty(t)}</b><span className={cx('text-[13px]', f.mode === t ? 'text-[#b9b9c2]' : 'text-muted')}>{t === 'CASHLESS' ? 'Treatment at a network hospital; the insurer pays the hospital.' : 'You pay first; you are reimbursed after review.'}</span>
                </button>
              ))}
            </div>
            <div className="grid gap-3 sm:grid-cols-2">
              <Field label="Hospital name" error={errors.hospital}><input className="input" value={f.hospital} onChange={(e) => setF({ ...f, hospital: e.target.value })} placeholder="e.g. Ruby Hall Clinic, Pune" /></Field>
              <Field label="Admission date" error={errors.admission_date}><input className="input" type="date" value={f.admissionDate} max={new Date().toISOString().slice(0, 10)} onChange={(e) => setF({ ...f, admissionDate: e.target.value })} /></Field>
              <Field label="Cause">
                <select className="input" value={f.cause} onChange={(e) => setF({ ...f, cause: e.target.value as Claim['cause'] })}><option value="ILLNESS">Illness</option><option value="ACCIDENT">Accident</option></select>
              </Field>
              <Field label="Estimated amount (₹)" error={errors.estimate} hint={`Sum insured ${lakh(policy.sumInsured)}`}><input className="input" inputMode="numeric" value={f.estimate} onChange={(e) => setF({ ...f, estimate: e.target.value.replace(/\D/g, '') })} /></Field>
              <Field label="Of which consumables (₹)" error={errors.consumables} hint="Consumables are not payable"><input className="input" inputMode="numeric" value={f.consumables} onChange={(e) => setF({ ...f, consumables: e.target.value.replace(/\D/g, '') })} /></Field>
              <label className="flex items-center gap-2.5 self-end pb-3 text-sm font-medium"><input type="checkbox" className="h-4 w-4 accent-ink" checked={f.related} onChange={(e) => setF({ ...f, related: e.target.checked })} /> Related to a declared pre-existing condition</label>
            </div>
          </Card>
          {err && <Alert tone="error">{err}</Alert>}
        </div>
        <Card title="Documents" icon={Upload} className="h-fit xl:sticky xl:top-24">
          <p className="mb-3 text-sm text-muted">PDF, JPG or PNG up to 5 MB. You can also upload later from the tracker.</p>
          <ul className="grid gap-2">
            {DOCS.map((d) => {
              const file = files[d.type]
              return (
                <li key={d.type} className="flex items-center gap-3 rounded-2xl bg-surface-2 p-3">
                  <span className={cx('grid h-8 w-8 flex-none place-items-center rounded-full', file ? 'bg-lime' : 'bg-white')}>{file ? <Check size={15} /> : <FileText size={15} />}</span>
                  <span className="min-w-0 flex-1 text-sm"><b className="block">{d.label}</b><span className="block truncate text-[12px] text-muted">{file?.name ?? d.hint}</span></span>
                  <label className="btn btn-light btn-xs cursor-pointer">
                    {file ? 'Replace' : 'Choose'}
                    <input type="file" accept=".pdf,.jpg,.jpeg,.png" className="hidden" onChange={(e) => {
                      const file = e.target.files?.[0]
                      if (!file) return
                      const problem = fileProblem(file)
                      if (problem) return toast(problem, 'error')
                      setFiles((x) => ({ ...x, [d.type]: file }))
                    }} />
                  </label>
                </li>
              )
            })}
          </ul>
          <button className="btn btn-dark mt-4 w-full" disabled={busy}>{busy ? <Loader2 size={17} className="animate-spin" /> : <FilePlus2 size={16} />} Submit claim</button>
        </Card>
      </form>
    </div>
  )
}

// ================= Claim tracker =================
export function ClaimTimeline({ claim }: { claim: Claim }) {
  return (
    <ol className="grid gap-0">
      {claim.tracker.map((t, i) => {
        const done = t.status === 'DONE'
        return (
          <li key={t.step} className="grid grid-cols-[28px_1fr] gap-3">
            <div className="flex flex-col items-center">
              <span className={cx('grid h-7 w-7 place-items-center rounded-full text-xs font-bold', done ? 'bg-ink text-lime' : 'bg-surface-3 text-muted')}>{done ? <Check size={13} strokeWidth={3} /> : i + 1}</span>
              {i < claim.tracker.length - 1 && <span className={cx('w-px flex-1', done ? 'bg-ink' : 'bg-line')} />}
            </div>
            <div className="pb-5">
              <b className={cx('block text-sm', !done && 'text-muted')}>{t.step}</b>
              <span className="text-[12.5px] text-muted">{t.date ? dateTime(t.date) : 'Pending'}{t.note ? ` · ${t.note}` : ''}</span>
            </div>
          </li>
        )
      })}
    </ol>
  )
}

export function ClaimTracker() {
  const { data, error, loading } = useAsync(myClaims, [])
  const [tab, setTab] = useState<'all' | 'open' | 'closed'>('all')
  const claims = (data?.claims ?? []).filter((c) => tab === 'all' || (tab === 'open') === (c.status !== 'DECIDED'))
  return (
    <div>
      <PageHead title="Claim tracker" sub="Track every claim from intimation to decision." actions={
        <>
          <Seg value={tab} onChange={setTab} options={[{ value: 'all', label: 'All' }, { value: 'open', label: 'Open' }, { value: 'closed', label: 'Decided' }]} />
          <Link to="/app/claims/new" className="btn btn-dark btn-sm"><FilePlus2 size={16} /> Raise claim</Link>
        </>
      } />
      {error && <Alert tone="error" className="mb-4">{error}</Alert>}
      <Card>
        {loading && !data ? <Spinner /> : claims.length ? (
          <div className="table-wrap"><table className="tbl">
            <thead><tr><th>Claim no.</th><th>Patient</th><th>Plan</th><th>Hospital</th><th>Mode</th><th>Estimate</th><th>Documents</th><th>Status</th><th /></tr></thead>
            <tbody>{claims.map((cl) => (
              <tr key={cl.id}>
                <td className="font-semibold tabular-nums">{cl.claimNo}</td>
                <td>{cl.member}<div className="text-xs text-muted">{pretty(cl.cause)} · {date(cl.admissionDate)}</div></td>
                <td>{cl.planName}</td>
                <td className="max-w-[200px] truncate">{cl.hospital}</td>
                <td>{pretty(cl.mode)}</td>
                <td className="tabular-nums">{inr(cl.estimate)}</td>
                <td>{cl.documents.filter((d) => d.status === 'RECEIVED').length}/{cl.documents.length}</td>
                <td><Status value={cl.status} /></td>
                <td><Link to={`/app/claims/${cl.id}`} className="btn btn-light btn-xs">Track</Link></td>
              </tr>
            ))}</tbody>
          </table></div>
        ) : <Empty icon={ClipboardList} title="No claims here" text="Raised claims appear here with live status." action={<Link to="/app/claims/new" className="btn btn-dark btn-sm">Raise a claim</Link>} />}
      </Card>
    </div>
  )
}

export function ClaimDetail() {
  const { id = '' } = useParams()
  const { data: claim, error, loading, setData } = useAsync(() => getClaim(id), [id])
  const toast = useToast()
  const [busy, setBusy] = useState<DocType | null>(null)
  if (loading && !claim) return <Spinner />
  if (error || !claim) return <Card><Empty title="Claim not found" text={error} action={<Link to="/app/claims" className="btn btn-dark btn-sm">All claims</Link>} /></Card>
  const due = claim.documents.filter((d) => d.status !== 'RECEIVED' && d.type !== 'DISCHARGE_SUMMARY')
  const upload = async (type: DocType, file?: File) => {
    if (!file) return
    const problem = fileProblem(file)
    if (problem) return toast(problem, 'error')
    setBusy(type)
    try {
      setData(await uploadClaimDoc(claim.id, type, file))
      toast('Document uploaded')
    } catch (e) {
      toast(fullError(e, 'Upload failed'), 'error')
    } finally {
      setBusy(null)
    }
  }
  const el = claim.eligibility
  return (
    <div>
      <Link to="/app/claims" className="link mb-3 text-muted">← All claims</Link>
      <PageHead title={claim.claimNo} sub={`${claim.member} · ${claim.hospital} · ${claim.planName}`} actions={<Status value={claim.status} />} />
      {due.length > 0 && <Alert tone="warn" className="mb-4">{due.length} required document{due.length > 1 ? 's are' : ' is'} pending. The eligibility check runs once they are received.</Alert>}
      {claim.decision && <Alert tone="info" className="mb-4">Decision: <b>{claim.decision}</b></Alert>}
      <div className="grid gap-4 xl:grid-cols-[1fr_1.1fr]">
        <div className="grid content-start gap-4">
          <Card title="Status timeline" icon={Hourglass}><ClaimTimeline claim={claim} /></Card>
          {el && (
            <Card title="Eligibility check" icon={ShieldCheck} action={<Status value={el.eligible ? 'OK' : 'FAILED'} label={el.eligible ? 'Eligible' : 'Not eligible'} />}>
              <ul className="grid gap-1.5">{el.reasons.map((r) => <li key={r} className="flex items-start gap-2 text-sm"><Check size={16} className="mt-0.5 flex-none text-muted" /> {r}</li>)}</ul>
              <div className="mt-3 flex items-center justify-between rounded-2xl bg-surface-2 p-3.5 text-sm"><span className="text-muted">Payable estimate · wording {el.wordingVersion}</span><b className="tabular-nums">{inr(+el.payableEstimate)}</b></div>
              <p className="hint mt-2">{el.note}</p>
            </Card>
          )}
        </div>
        <div className="grid content-start gap-4">
          <Card title="Claim summary" icon={FileText}>
            <dl className="grid gap-3 text-sm sm:grid-cols-2">
              {[['Policy', claim.policyNo], ['Mode', pretty(claim.mode)], ['Cause', pretty(claim.cause)], ['Admission', date(claim.admissionDate)], ['Estimate', inr(claim.estimate)], ['Plan', claim.planName]].map(([k, v]) => <div key={k}><dt className="text-[12.5px] text-muted">{k}</dt><dd className="font-semibold">{v}</dd></div>)}
            </dl>
          </Card>
          <Card title="Document checklist" icon={ClipboardList}>
            <ul className="grid gap-2">
              {claim.documents.map((d) => {
                const received = d.status === 'RECEIVED'
                return (
                  <li key={d.type} className="flex items-center gap-3 rounded-2xl bg-surface-2 p-3">
                    <span className={cx('grid h-8 w-8 flex-none place-items-center rounded-full', received ? 'bg-lime' : 'bg-white')}>{received ? <Check size={15} /> : <FileText size={15} />}</span>
                    <span className="min-w-0 flex-1 text-sm"><b className="block">{d.label}</b><span className="block truncate text-[12px] text-muted">{d.fileName ?? d.note ?? 'Not uploaded yet'}{d.uploadedAt ? ` · ${dateTime(d.uploadedAt)}` : ''}</span></span>
                    {claim.status !== 'DECIDED' && (
                      <label className={cx('btn btn-xs cursor-pointer', received ? 'btn-light' : 'btn-dark')}>
                        {busy === d.type ? <Loader2 size={13} className="animate-spin" /> : received ? 'Replace' : 'Upload'}
                        <input type="file" className="hidden" accept=".pdf,.jpg,.jpeg,.png" onChange={(e) => upload(d.type, e.target.files?.[0])} />
                      </label>
                    )}
                  </li>
                )
              })}
            </ul>
          </Card>
        </div>
      </div>
    </div>
  )
}

// ================= Profile =================
export function Profile() {
  const u = useApp((s) => s.user)!
  return (
    <div>
      <PageHead title="My profile" sub="Personal information and KYC. Contact support to change verified details." />
      <div className="grid gap-4 xl:grid-cols-[1.3fr_1fr]">
        <Card title="Personal information" icon={UserCheck}>
          <div className="grid gap-3 sm:grid-cols-2">
            <Field label="Full name"><input className="input" value={u.fullName ?? ''} disabled /></Field>
            <Field label="Email"><input className="input" value={u.email} disabled /></Field>
            <Field label="Mobile" hint={u.mobileVerified ? 'Verified' : 'Not verified'}><input className="input" value={u.mobile ? `+91 ${maskMobile(u.mobile)}` : '—'} disabled /></Field>
            <Field label="Date of birth"><input className="input" value={u.dob ? `${date(u.dob)} (age ${u.age})` : '—'} disabled /></Field>
            <Field label="PAN" hint="Stored encrypted, shown masked"><input className="input tracking-wider" value={u.panMasked ?? '—'} disabled /></Field>
            <Field label="PIN code"><input className="input" value={`${u.pinCode ?? ''}${u.city ? ` · ${u.city}` : ''}`} disabled /></Field>
          </div>
        </Card>
        <div className="grid content-start gap-4">
          <Card title="KYC status" icon={ShieldCheck} action={<SimBadge />}>
            <div className="rounded-2xl bg-surface-2 p-4">
              <Status value={u.kycStatus ?? 'PENDING'} />
              <p className="mt-1.5 text-sm text-muted">{u.kycStatus === 'VERIFIED' ? 'PAN and mobile verified. You can buy and renew policies.' : 'KYC completes when your mobile number is verified with an OTP.'}</p>
            </div>
          </Card>
          <Card title="Notifications" icon={Bell}>
            <div className="flex items-center justify-between gap-3 text-sm font-medium">Renewal reminders <Status value={u.renewalReminders ? 'OK' : 'NOT_STARTED'} label={u.renewalReminders ? 'On' : 'Off'} /></div>
          </Card>
          <Card title="Account" icon={Wallet}><p className="text-sm text-muted">Customer ID <b className="text-ink">{u.id}</b></p></Card>
        </div>
      </div>
    </div>
  )
}
