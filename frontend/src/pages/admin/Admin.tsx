import { useState, type ChangeEvent } from 'react'
import { Link } from 'react-router-dom'
import { Check, History, LayoutGrid, Loader2, Pencil, Plus, ShieldCheck, Sliders, Users } from 'lucide-react'
import type { AdminPlan, RatingFactor } from '@/types'
import { COVERS } from '@/types'
import { adminAudit, adminCreatePlan, adminFactors, adminPlans, adminSetFactor, adminSetRate, adminUpdatePlan, fullError } from '@/services/api'
import { useAsync } from '@/hooks/useAsync'
import { Alert, Card, Empty, Field, Modal, PageHead, Spinner, Stat, Status, Toggle, useToast } from '@/components/ui'
import { cx, dateTime, inr, lakh, num } from '@/utils/format'

const ACTION_TONE: Record<string, string> = { PAYMENT_SUCCESS: 'SUCCESS', POLICY_ISSUED: 'ACTIVE', PAYMENT_FAILED: 'FAILED', PROPOSAL_DECLINED: 'DECLINED', PROPOSAL_REFERRED: 'REFERRED', PROPOSAL_ACCEPTED: 'ACCEPTED', POLICY_CANCELLED: 'CANCELLED' }

// ================= Dashboard =================
export function AdminDashboard() {
  const plans = useAsync(adminPlans, [])
  const audit = useAsync(() => adminAudit(100), [])
  const items = audit.data?.items ?? []
  const count = (a: string) => items.filter((i) => i.action === a).length
  const ps = plans.data?.plans ?? []
  return (
    <div>
      <PageHead title="Admin dashboard" sub="Catalogue and recent marketplace activity (last 100 audit events)." />
      {(plans.error || audit.error) && <Alert tone="error" className="mb-4">{plans.error || audit.error}</Alert>}
      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <Stat icon={LayoutGrid} label="Active plans" value={plans.loading ? '…' : ps.filter((p) => p.status === 'ACTIVE').length} note={`${ps.length} in catalogue`} accent="dark" />
        <Stat icon={Users} label="New registrations" value={audit.loading ? '…' : count('REGISTER')} note="in recent activity" />
        <Stat icon={ShieldCheck} label="Policies issued" value={audit.loading ? '…' : count('POLICY_ISSUED')} note={`${count('PAYMENT_FAILED')} failed payments`} accent="lime" />
        <Stat icon={Sliders} label="Proposals referred" value={audit.loading ? '…' : count('PROPOSAL_REFERRED')} note={`${count('PROPOSAL_DECLINED')} declined`} accent="lavender" />
      </div>
      <div className="mt-4 grid gap-4 xl:grid-cols-[1.2fr_1fr]">
        <Card title="Recent activity" icon={History} action={<Link to="/admin/audit-log" className="link">Full log</Link>}>
          {audit.loading && !audit.data ? <Spinner /> : items.length ? (
            <ul className="grid gap-2">{items.slice(0, 8).map((i) => (
              <li key={i.id} className="flex items-center justify-between gap-3 rounded-2xl bg-surface-2 p-3 text-sm">
                <span className="min-w-0"><b>{i.action.replace(/_/g, ' ').toLowerCase()}</b> <span className="text-muted">· {i.entity} #{i.entity_id}</span><span className="block text-[12px] text-muted">{dateTime(i.at)}</span></span>
                <Status value={ACTION_TONE[i.action] ?? 'SUBMITTED'} label={i.entity} />
              </li>
            ))}</ul>
          ) : <Empty title="No activity yet" />}
        </Card>
        <Card title="Plans" icon={LayoutGrid} action={<Link to="/admin/plans" className="link">Manage</Link>}>
          {ps.length ? <ul className="grid gap-2">{ps.map((p) => (
            <li key={p.id} className="flex items-center justify-between gap-3 rounded-2xl bg-surface-2 p-3 text-sm">
              <span><b>{p.name}</b> <span className="text-muted">· {p.insurer}</span></span>
              <Status value={p.status} />
            </li>
          ))}</ul> : plans.loading ? <Spinner /> : <Empty title="No plans" />}
        </Card>
      </div>
    </div>
  )
}

// ================= Plans & rates =================
type PlanForm = {
  id: string; code: string; insurer_id: string; name: string; room_rent_rule: string; copay_pct: number; ped_waiting_months: number
  restoration: string; maternity_cover: string; has_maternity: boolean; cashless_hospitals: number; claim_settlement_ratio: number; popular: boolean; status: 'ACTIVE' | 'INACTIVE'
}
const fromPlan = (p: AdminPlan): PlanForm => ({
  id: p.id, code: p.code, insurer_id: '', name: p.name, room_rent_rule: p.features.roomRent, copay_pct: p.features.copayPct, ped_waiting_months: p.features.waitingPeriodMonths,
  restoration: p.features.restoration, maternity_cover: p.features.maternity, has_maternity: p.features.hasMaternity, cashless_hospitals: p.features.cashlessHospitals,
  claim_settlement_ratio: p.features.claimSettlementRatio, popular: p.popular, status: p.status,
})
const blank = (): PlanForm => ({ id: '', code: '', insurer_id: 'ORION', name: '', room_rent_rule: 'Single private room', copay_pct: 0, ped_waiting_months: 36, restoration: 'None', maternity_cover: 'Not covered', has_maternity: false, cashless_hospitals: 5000, claim_settlement_ratio: 95, popular: false, status: 'INACTIVE' })

export function AdminPlans() {
  const { data, error, loading, reload } = useAsync(adminPlans, [])
  const toast = useToast()
  const [edit, setEdit] = useState<PlanForm | null>(null)
  const [isNew, setIsNew] = useState(false)
  const [rates, setRates] = useState<AdminPlan | null>(null)
  const [rateDraft, setRateDraft] = useState<Record<number, string>>({})
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')

  const save = async () => {
    if (!edit) return
    setErr('')
    setBusy(true)
    try {
      const { id, code, insurer_id, ...rest } = edit
      if (isNew) await adminCreatePlan({ id, code, insurer_id, ...rest })
      else await adminUpdatePlan(id, rest)
      toast(isNew ? 'Plan created' : 'Plan updated')
      setEdit(null)
      reload()
    } catch (e) {
      setErr(fullError(e))
    } finally {
      setBusy(false)
    }
  }
  const saveRates = async () => {
    if (!rates) return
    setErr('')
    setBusy(true)
    try {
      for (const c of COVERS) {
        const v = rateDraft[c]
        const cur = rates.rates.find((r) => r.sumInsured === c)?.basePremium
        if (v && +v !== cur) await adminSetRate(rates.id, c, +v)
      }
      toast('Base rates saved')
      setRates(null)
      reload()
    } catch (e) {
      setErr(fullError(e))
    } finally {
      setBusy(false)
    }
  }
  const num_ = (k: keyof PlanForm) => (e: ChangeEvent<HTMLInputElement>) => setEdit({ ...edit!, [k]: +e.target.value })
  const str = (k: keyof PlanForm) => (e: ChangeEvent<HTMLInputElement | HTMLSelectElement>) => setEdit({ ...edit!, [k]: e.target.value })

  return (
    <div>
      <PageHead title="Plans & rates" sub="Plan features shown to customers and the base premium per cover." actions={<button className="btn btn-dark btn-sm" onClick={() => { setErr(''); setIsNew(true); setEdit(blank()) }}><Plus size={16} /> Add plan</button>} />
      {error && <Alert tone="error" className="mb-4">{error}</Alert>}
      <Card>
        {loading && !data ? <Spinner /> : (
          <div className="table-wrap"><table className="tbl">
            <thead><tr><th>Plan</th><th>Room rent</th><th>Co-pay</th><th>PED wait</th><th>Hospitals</th><th>Base rates (5L / 10L / 20L)</th><th>Status</th><th /></tr></thead>
            <tbody>{(data?.plans ?? []).map((p) => (
              <tr key={p.id}>
                <td><b>{p.name}</b>{p.popular && <span className="chip chip-lime ml-1.5">Popular</span>}<div className="text-xs text-muted">{p.id} · {p.insurer}</div></td>
                <td className="max-w-[180px] truncate">{p.features.roomRent}</td><td>{p.features.copayPct}%</td><td>{p.features.waitingPeriodMonths} mo</td><td>{num(p.features.cashlessHospitals)}</td>
                <td className="tabular-nums">{COVERS.map((c) => { const r = p.rates.find((x) => x.sumInsured === c); return r ? inr(r.basePremium) : '—' }).join(' / ')}</td>
                <td><Status value={p.status} /></td>
                <td>
                  <div className="flex gap-1.5">
                    <button className="btn btn-light btn-xs" onClick={() => { setErr(''); setIsNew(false); setEdit(fromPlan(p)) }}><Pencil size={13} /> Edit</button>
                    <button className="btn btn-light btn-xs" onClick={() => { setErr(''); setRates(p); setRateDraft(Object.fromEntries(p.rates.map((r) => [r.sumInsured, String(r.basePremium)]))) }}>Rates</button>
                  </div>
                </td>
              </tr>
            ))}</tbody>
          </table></div>
        )}
      </Card>

      <Modal open={!!edit} onClose={() => setEdit(null)} title={isNew ? 'Add plan' : `Edit ${edit?.name}`} wide>
        {edit && (
          <div className="grid gap-4">
            <div className="grid gap-3 sm:grid-cols-3">
              {isNew && <>
                <Field label="Plan ID" hint="e.g. OI-SP"><input className="input" value={edit.id} onChange={(e) => setEdit({ ...edit, id: e.target.value.toUpperCase() })} /></Field>
                <Field label="Code" hint="2–4 letters"><input className="input" value={edit.code} onChange={(e) => setEdit({ ...edit, code: e.target.value.toUpperCase() })} /></Field>
                <Field label="Insurer"><select className="input" value={edit.insurer_id} onChange={str('insurer_id')}>{['ORION', 'BLUECREST', 'HARBOR'].map((i) => <option key={i}>{i}</option>)}</select></Field>
              </>}
              <Field label="Plan name" className="sm:col-span-2"><input className="input" value={edit.name} onChange={str('name')} /></Field>
              <Field label="Room rent"><input className="input" value={edit.room_rent_rule} onChange={str('room_rent_rule')} /></Field>
              <Field label="Co-payment %"><input className="input" type="number" min={0} max={50} value={edit.copay_pct} onChange={num_('copay_pct')} /></Field>
              <Field label="PED waiting (months)"><input className="input" type="number" min={0} max={60} value={edit.ped_waiting_months} onChange={num_('ped_waiting_months')} /></Field>
              <Field label="Restoration"><input className="input" value={edit.restoration} onChange={str('restoration')} /></Field>
              <Field label="Cashless hospitals"><input className="input" type="number" min={0} value={edit.cashless_hospitals} onChange={num_('cashless_hospitals')} /></Field>
              <Field label="Claim settlement %"><input className="input" type="number" min={0} max={100} value={edit.claim_settlement_ratio} onChange={num_('claim_settlement_ratio')} /></Field>
              <Field label="Maternity cover"><input className="input" value={edit.maternity_cover} onChange={str('maternity_cover')} /></Field>
            </div>
            <div className="flex flex-wrap gap-5">
              <label className="flex items-center gap-3 text-sm font-semibold"><Toggle checked={edit.has_maternity} onChange={(v) => setEdit({ ...edit, has_maternity: v })} label="Has maternity" /> Has maternity</label>
              <label className="flex items-center gap-3 text-sm font-semibold"><Toggle checked={edit.popular} onChange={(v) => setEdit({ ...edit, popular: v })} label="Popular" /> Popular badge</label>
              <label className="flex items-center gap-3 text-sm font-semibold"><Toggle checked={edit.status === 'ACTIVE'} onChange={(v) => setEdit({ ...edit, status: v ? 'ACTIVE' : 'INACTIVE' })} label="Active" /> Visible to customers</label>
            </div>
            {isNew && <Alert tone="info">After creating the plan, set its base rates so it can be priced.</Alert>}
            {err && <Alert tone="error">{err}</Alert>}
            <div className="flex justify-end gap-2"><button className="btn btn-light btn-sm" onClick={() => setEdit(null)}>Cancel</button><button className="btn btn-dark btn-sm" onClick={save} disabled={busy}>{busy ? <Loader2 size={15} className="animate-spin" /> : <Check size={15} />} Save plan</button></div>
          </div>
        )}
      </Modal>

      <Modal open={!!rates} onClose={() => setRates(null)} title={`Base rates · ${rates?.name}`}>
        {rates && (
          <div className="grid gap-4">
            <p className="text-sm text-muted">Annual base premium for one adult aged 0–30. Leave blank if the plan is not offered at that cover.</p>
            <div className="grid gap-3 sm:grid-cols-3">
              {COVERS.map((c) => <Field key={c} label={lakh(c)}><input className="input" inputMode="numeric" value={rateDraft[c] ?? ''} onChange={(e) => setRateDraft({ ...rateDraft, [c]: e.target.value.replace(/\D/g, '') })} /></Field>)}
            </div>
            {err && <Alert tone="error">{err}</Alert>}
            <div className="flex justify-end gap-2"><button className="btn btn-light btn-sm" onClick={() => setRates(null)}>Cancel</button><button className="btn btn-dark btn-sm" onClick={saveRates} disabled={busy}>{busy ? <Loader2 size={15} className="animate-spin" /> : <Check size={15} />} Save rates</button></div>
          </div>
        )}
      </Modal>
    </div>
  )
}

// ================= Rating factors =================
export function AdminRatingFactors() {
  const { data, error, loading, reload } = useAsync(adminFactors, [])
  const toast = useToast()
  const [edit, setEdit] = useState<Record<string, string>>({})
  const [busy, setBusy] = useState<string | null>(null)
  const k = (f: RatingFactor) => `${f.factor_type}:${f.key}`
  const save = async (f: RatingFactor) => {
    const v = +edit[k(f)]
    if (!v || v <= 0 || v > 10) return toast('Enter a factor between 0 and 10', 'error')
    setBusy(k(f))
    try {
      await adminSetFactor(f.factor_type, f.key, v)
      toast(`${f.key} set to ${v}`)
      setEdit(({ [k(f)]: _, ...rest }) => rest)
      reload()
    } catch (e) {
      toast(fullError(e), 'error')
    } finally {
      setBusy(null)
    }
  }
  const group = (type: RatingFactor['factor_type'], title: string, note: string) => {
    const rows = (data?.factors ?? []).filter((f) => f.factor_type === type)
    return (
      <Card title={title}>
        <p className="mb-3 text-sm text-muted">{note}</p>
        <div className="table-wrap"><table className="tbl">
          <thead><tr><th>Key</th><th>Ages</th><th>Factor</th><th>Version</th><th /></tr></thead>
          <tbody>{rows.map((f) => {
            const editing = k(f) in edit
            return (
              <tr key={k(f)}>
                <td className="font-semibold">{f.key}</td>
                <td>{f.min_age != null ? `${f.min_age}–${f.max_age}` : '—'}</td>
                <td>{editing ? <input className="input h-9 w-24" value={edit[k(f)]} onChange={(e) => setEdit({ ...edit, [k(f)]: e.target.value })} /> : <span className="tabular-nums">{f.value}×</span>}</td>
                <td>{f.version}</td>
                <td>{editing
                  ? <div className="flex gap-1.5"><button className="btn btn-dark btn-xs" disabled={busy === k(f)} onClick={() => save(f)}>{busy === k(f) ? <Loader2 size={13} className="animate-spin" /> : 'Save'}</button><button className="btn btn-light btn-xs" onClick={() => setEdit(({ [k(f)]: _, ...rest }) => rest)}>Cancel</button></div>
                  : <button className="btn btn-light btn-xs" onClick={() => setEdit({ ...edit, [k(f)]: String(f.value) })}><Pencil size={13} /> Edit</button>}
                </td>
              </tr>
            )
          })}</tbody>
        </table></div>
      </Card>
    )
  }
  return (
    <div>
      <PageHead title="Rating factors" sub="Plan premium = base rate × family factor × age-band factor of the eldest member." />
      {error && <Alert tone="error" className="mb-4">{error}</Alert>}
      {loading && !data ? <Spinner /> : (
        <div className="grid gap-4 xl:grid-cols-2">
          {group('family', 'Family factors', 'Key = adults (A) and children (C) covered, e.g. 2A1C.')}
          {group('age_band', 'Age-band factors', 'Applied for the eldest member covered.')}
        </div>
      )}
    </div>
  )
}

// ================= Audit log =================
export function AdminAuditLog() {
  const PAGE = 50
  const [offset, setOffset] = useState(0)
  const { data, error, loading } = useAsync(() => adminAudit(PAGE, offset), [offset])
  const items = data?.items ?? []
  return (
    <div>
      <PageHead title="Audit log" sub="Every sign-up, proposal, payment, policy, claim and admin change." />
      {error && <Alert tone="error" className="mb-4">{error}</Alert>}
      <Card>
        {loading && !data ? <Spinner /> : items.length ? (
          <div className="table-wrap"><table className="tbl">
            <thead><tr><th>#</th><th>Time</th><th>Action</th><th>Entity</th><th>Actor</th><th>Detail</th></tr></thead>
            <tbody>{items.map((i) => (
              <tr key={i.id}>
                <td className="tabular-nums text-muted">{i.id}</td>
                <td>{dateTime(i.at)}</td>
                <td><span className={cx('status', `status-${ACTION_TONE[i.action] === 'FAILED' || ACTION_TONE[i.action] === 'DECLINED' ? 'red' : 'blue'}`)}>{i.action.replace(/_/g, ' ').toLowerCase()}</span></td>
                <td>{i.entity} #{i.entity_id}</td>
                <td className="tabular-nums">{i.actor_id ?? '—'}</td>
                <td className="max-w-[360px] truncate text-[12.5px] text-muted" title={i.detail ? JSON.stringify(i.detail) : ''}>{i.detail ? JSON.stringify(i.detail) : '—'}</td>
              </tr>
            ))}</tbody>
          </table></div>
        ) : <Empty title="No audit events" />}
        <div className="mt-4 flex items-center justify-between">
          <button className="btn btn-light btn-sm" disabled={!offset} onClick={() => setOffset(Math.max(0, offset - PAGE))}>← Newer</button>
          <span className="text-sm text-muted">{items.length ? `${offset + 1}–${offset + items.length}` : ''}</span>
          <button className="btn btn-light btn-sm" disabled={items.length < PAGE} onClick={() => setOffset(offset + PAGE)}>Older →</button>
        </div>
      </Card>
    </div>
  )
}
