import { createFileRoute } from '@tanstack/react-router'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useState, type ReactNode } from 'react'
import { getToken, useAuth } from '../lib/auth'
import {
  Badge,
  Button,
  Card,
  CardBody,
  EmptyState,
  ErrorMessage,
  LoadingState,
  PageHeading,
  Table,
  Td,
  Th,
  Thead,
  Tr,
} from '../components/ui'

export const Route = createFileRoute('/closing')({
  component: ClosingPage,
})

// ─── Types (ตรงกับ services/api/app/routers/closing.py) ────────────────────

type Summary = {
  target_minutes: number
  start_date: string
  deadline: string
  total_minutes: number
  percent_of_target: number | null
  total_records: number
  individual_minutes: number
  branch_bulk_minutes: number
  external_minutes: number
  branches_total: number
  branches_with_records: number
  external_orgs_approved: number
  external_orgs_with_records: number
  participants_approved: number
  participants_with_records: number
  last_record_at: string | null
}

type Severity = 'ok' | 'blocker' | 'warning' | 'decision' | 'info'

type Check = {
  key: string
  label: string
  count: number
  minutes: number | null
  severity: Severity
  hint: string
}

type Readiness = { start_date: string; deadline: string; ready: boolean; checks: Check[] }

type Member = {
  participant_id: number
  branch_id: string
  branch_name: string
  member_code: string | null
  prefix: string | null
  first_name: string
  last_name: string
  minutes: number
  days: number
  first_date: string | null
  last_date: string | null
  link_group_key: string | null
}

type DuplicateGroup = {
  key: string
  confidence: 'exact' | 'similar'
  scope: 'cross_branch' | 'same_branch'
  branch_ids: string[]
  combined_minutes: number
  combined_minutes_capped: number
  combined_days: number
  overlap_days: number
  link_group_key: string | null
  mergeable: boolean
  members: Member[]
}

type MergePreview = {
  keep_id: number
  merged_ids: number[]
  records_moved: number
  minutes_moved: number
  same_day_overlaps: number
}

type ClosingAction = {
  id: number
  action: string
  reference: string
  note: string | null
  detail: Record<string, unknown>
  created_by: string
  created_at: string
  undone_at: string | null
  undone_by: string | null
  can_undo: boolean
}

type Duplicates = { daily_cap: number; count: number; groups: DuplicateGroup[] }

type BlockedItem = {
  name: string
  sheet_branch_id: string
  sheet_branch_name: string
  registered_branch_id: string
  registered_branch_name: string | null
  blocked_rows: number
  days: number | null
  minutes: number | null
  first_date: string | null
  last_date: string | null
  registered_minutes: number | null
  synced_at: string | null
  missing_days: number | null
  missing_minutes: number | null
}

type Blocked = {
  count: number
  source: 'table' | 'sync_log'
  items: BlockedItem[]
  truncated_branches: Array<{ branch_id: string; error_count: number; stored: number }>
}

type BranchImpact = {
  branch_id: string
  branch_name: string | null
  cross_branch_people: number
  cross_branch_minutes: number
  similar_people: number
  similar_minutes: number
  same_branch_groups: number
  same_branch_extra_rows: number
  blocked_people: number
  blocked_days: number
  blocked_minutes: number
  registered_here_blocked_elsewhere_people: number
  registered_here_blocked_elsewhere_minutes: number
}

type Impact = { count: number; totals: Partial<Omit<BranchImpact, 'branch_id' | 'branch_name'>>; branches: BranchImpact[] }

type ExportKind = 'branches' | 'organizations' | 'participants' | 'certificates' | 'duplicates' | 'blocked' | 'impact' | 'date_issues'

// ─── API helpers ─────────────────────────────────────────────────────────────

function authHeaders() {
  return { Authorization: `Bearer ${getToken() ?? ''}` }
}

async function getJson<T>(path: string): Promise<T> {
  const r = await fetch(path, { headers: authHeaders() })
  if (!r.ok) throw new Error(`HTTP ${r.status}`)
  return (await r.json()) as T
}

async function postJson<T>(path: string, body: unknown): Promise<T> {
  const r = await fetch(path, {
    method: 'POST',
    headers: { ...authHeaders(), 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  })
  const data = await r.json().catch(() => null)
  if (!r.ok) throw new Error(data?.detail?.message ?? `HTTP ${r.status}`)
  return data as T
}

async function downloadCsv(kind: ExportKind) {
  const r = await fetch(`/api/closing/export/${kind}`, { headers: authHeaders() })
  if (!r.ok) throw new Error(`HTTP ${r.status}`)
  const url = URL.createObjectURL(await r.blob())
  const a = document.createElement('a')
  a.href = url
  a.download = `closing-${kind}-${new Date().toISOString().slice(0, 10)}.csv`
  a.click()
  URL.revokeObjectURL(url)
}

const num = (n: number | null | undefined) => (n == null ? '—' : n.toLocaleString('th-TH'))

// ─── Page ────────────────────────────────────────────────────────────────────

type TabKey = 'readiness' | 'duplicates' | 'blocked' | 'impact' | 'export' | 'history'

const TABS: Array<{ key: TabKey; label: string }> = [
  { key: 'readiness', label: 'ตรวจความพร้อม' },
  { key: 'duplicates', label: 'คนซ้ำ' },
  { key: 'blocked', label: 'ถูกกันตอน sync' },
  { key: 'impact', label: 'ผลกระทบรายสาขา' },
  { key: 'export', label: 'สรุปและส่งออก' },
  { key: 'history', label: 'ประวัติการดำเนินการ' },
]

function ClosingPage() {
  const { user } = useAuth()
  const [tab, setTab] = useState<TabKey>('readiness')

  if (user && user.role !== 'central_admin') {
    return <EmptyState>เมนูนี้สำหรับ Admin กลางเท่านั้น</EmptyState>
  }

  return (
    <div className="space-y-6">
      <PageHeading
        title="ปิดโครงการ"
        subtitle="ตรวจข้อมูลก่อนปิด จับคู่/รวมคนซ้ำตามที่ได้รับแจ้ง และเตรียมส่งต่อทีมออกใบประกาศ"
      />
      <StateCard />
      <div className="flex gap-1 border-b border-slate-200">
        {TABS.map((t) => (
          <button
            key={t.key}
            type="button"
            onClick={() => setTab(t.key)}
            className={`px-4 py-2 text-sm -mb-px border-b-2 transition ${
              tab === t.key
                ? 'border-blue-600 text-blue-700 font-semibold'
                : 'border-transparent text-slate-600 hover:text-slate-900'
            }`}
          >
            {t.label}
          </button>
        ))}
      </div>
      {tab === 'readiness' && <ReadinessTab />}
      {tab === 'duplicates' && <DuplicatesTab />}
      {tab === 'blocked' && <BlockedTab />}
      {tab === 'impact' && <ImpactTab />}
      {tab === 'export' && <ExportTab />}
      {tab === 'history' && <HistoryTab />}
    </div>
  )
}

function SearchBox({ value, onChange }: { value: string; onChange: (v: string) => void }) {
  return (
    <input
      type="search"
      value={value}
      onChange={(e) => onChange(e.target.value)}
      placeholder="ค้นหาชื่อ หรือรหัส/ชื่อสาขา"
      className="h-8 w-64 rounded-md border border-slate-300 px-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500"
    />
  )
}

const matches = (query: string, ...fields: Array<string | null | undefined>) => {
  const q = query.trim().toLowerCase()
  return !q || fields.some((f) => (f ?? '').toLowerCase().includes(q))
}

// ─── สถานะปิด/เปิดรับข้อมูล ─────────────────────────────────────────────────

type ProjectState = { closed: boolean; since: string | null; by: string | null; reference: string | null }

function StateCard() {
  const qc = useQueryClient()
  const [open, setOpen] = useState(false)
  const [reference, setReference] = useState('')
  const [busy, setBusy] = useState(false)
  const [failed, setFailed] = useState<string | null>(null)
  const { data } = useQuery({
    queryKey: ['closing', 'state'],
    queryFn: () => getJson<ProjectState>('/api/closing/state'),
  })
  if (!data) return null

  async function run() {
    setBusy(true)
    setFailed(null)
    try {
      await postJson(`/api/closing/state/${data!.closed ? 'reopen' : 'close'}`, { reference })
      setOpen(false)
      setReference('')
      await qc.invalidateQueries({ queryKey: ['closing'] })
    } catch (e) {
      setFailed(e instanceof Error ? e.message : String(e))
    } finally {
      setBusy(false)
    }
  }

  return (
    <Card>
      <CardBody className="space-y-3">
        <div className="flex items-center gap-3 flex-wrap">
          <Badge tone={data.closed ? 'red' : 'green'}>{data.closed ? 'ปิดรับข้อมูลแล้ว' : 'เปิดรับข้อมูลอยู่'}</Badge>
          <span className="text-sm text-slate-600">
            {data.closed
              ? `ตั้งแต่ ${new Date(data.since!).toLocaleString('th-TH')} โดย ${data.by} — ไม่รับบันทึกใหม่และไม่ sync Google Sheet`
              : 'ยังรับบันทึกใหม่และ sync Google Sheet ตามปกติ ตัวเลขในหน้านี้จึงยังขยับได้'}
          </span>
          <div className="ml-auto">
            <Button size="sm" variant="secondary" onClick={() => setOpen((v) => !v)}>
              {data.closed ? 'เปิดรับข้อมูลอีกครั้ง' : 'ปิดรับข้อมูล'}
            </Button>
          </div>
        </div>
        {open && (
          <div className="space-y-2">
            <div className="text-sm text-slate-600">
              {data.closed
                ? 'เปิดแล้ว sync อัตโนมัติจะกลับมาทำงานในรอบถัดไป และตัวเลขจะขยับได้อีก'
                : 'ปิดแล้วสาขาจะบันทึกใหม่ไม่ได้ และแถวใหม่ใน Google Sheet จะไม่ถูกดึงเข้า ไม่มีข้อมูลใดถูกแก้หรือลบ เปิดกลับได้ การอนุมัติบันทึกที่ค้าง จับคู่ รวม และส่งออกยังทำได้'}
            </div>
            <div className="flex items-center gap-2 flex-wrap">
              <ReferenceInput value={reference} onChange={setReference} />
              <Button size="sm" disabled={busy || reference.trim().length < 3} onClick={run}>
                {busy ? 'กำลังบันทึก…' : data.closed ? 'ยืนยันเปิดรับข้อมูล' : 'ยืนยันปิดรับข้อมูล'}
              </Button>
            </div>
            {failed && <ErrorMessage>{failed}</ErrorMessage>}
          </div>
        )}
      </CardBody>
    </Card>
  )
}

function QueryState({ isLoading, error }: { isLoading: boolean; error: unknown }) {
  if (isLoading) return <LoadingState />
  if (error) return <ErrorMessage>{String(error)}</ErrorMessage>
  return null
}

// ─── Tab: ตรวจความพร้อม ──────────────────────────────────────────────────────

const SEVERITY: Record<Severity, { tone: 'green' | 'red' | 'amber' | 'purple' | 'gray'; label: string }> = {
  ok: { tone: 'green', label: 'ผ่าน' },
  blocker: { tone: 'red', label: 'ต้องแก้ก่อนปิด' },
  warning: { tone: 'amber', label: 'ควรตรวจ' },
  decision: { tone: 'purple', label: 'รอตัดสินใจ' },
  info: { tone: 'gray', label: 'เพื่อทราบ' },
}

function ReadinessTab() {
  const { data, isLoading, error } = useQuery({
    queryKey: ['closing', 'readiness'],
    queryFn: () => getJson<Readiness>('/api/closing/readiness'),
  })
  if (!data) return <QueryState isLoading={isLoading} error={error} />

  return (
    <div className="space-y-4">
      <Card>
        <CardBody className="flex items-center gap-3 flex-wrap">
          <Badge tone={data.ready ? 'green' : 'red'}>{data.ready ? 'พร้อมปิด' : 'ยังไม่พร้อมปิด'}</Badge>
          <span className="text-sm text-slate-600">
            ช่วงโครงการ {data.start_date} ถึง {data.deadline} — "พร้อมปิด" เมื่อไม่มีข้อที่ต้องแก้ก่อนปิดเหลืออยู่
          </span>
        </CardBody>
      </Card>
      <Table>
        <Thead>
          <tr>
            <Th>รายการตรวจ</Th>
            <Th>สถานะ</Th>
            <Th align="right">จำนวน</Th>
            <Th align="right">นาที</Th>
            <Th>หมายเหตุ</Th>
          </tr>
        </Thead>
        <tbody>
          {data.checks.map((c) => (
            <Tr key={c.key}>
              <Td className="font-medium text-slate-900">{c.label}</Td>
              <Td>
                <Badge tone={SEVERITY[c.severity].tone}>{SEVERITY[c.severity].label}</Badge>
              </Td>
              <Td align="right">{num(c.count)}</Td>
              <Td align="right">{num(c.minutes)}</Td>
              <Td className="text-slate-600">{c.hint}</Td>
            </Tr>
          ))}
        </tbody>
      </Table>
    </div>
  )
}

// ─── Tab: คนซ้ำ ──────────────────────────────────────────────────────────────

// ─── ดำเนินการกับกลุ่มคนซ้ำ ──────────────────────────────────────────────────

type PendingAction = { kind: 'link' | 'merge' | 'cancel'; group: DuplicateGroup }

const ACTION_TEXT: Record<PendingAction['kind'], { title: string; effect: string; confirm: string }> = {
  link: {
    title: 'จับคู่เป็นคนเดียวกัน',
    effect: 'บันทึกอยู่ที่เดิม ยอดรายสาขาไม่เปลี่ยน ใช้ตอนคิดนาทีสำหรับใบประกาศเท่านั้น ยกเลิกได้',
    confirm: 'ยืนยันจับคู่',
  },
  merge: {
    title: 'รวมซ้ำในสาขาเดียวกัน',
    effect: 'ย้ายบันทึกไปรายการหลัก รายการที่เหลือถูกตั้งเป็น rejected ไม่ลบบันทึก ยอดรวมเท่าเดิม ย้อนได้จากแท็บประวัติ',
    confirm: 'ยืนยันรวม',
  },
  cancel: {
    title: 'ยกเลิกการจับคู่',
    effect: 'กลับไปคิดนาทีแยกรายการเหมือนเดิม ประวัติการจับคู่ยังเก็บไว้',
    confirm: 'ยืนยันยกเลิกการจับคู่',
  },
}

function ReferenceInput({ value, onChange }: { value: string; onChange: (v: string) => void }) {
  return (
    <input
      value={value}
      onChange={(e) => onChange(e.target.value)}
      placeholder="ทำตามคำสั่ง/การแจ้งใด เช่น แจ้งทางไลน์ 20 ธ.ค. จากประธานอนุฯ"
      className="h-9 flex-1 min-w-64 rounded-md border border-slate-300 px-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500"
    />
  )
}

function ActionPanel({ pending, onClose }: { pending: PendingAction; onClose: () => void }) {
  const qc = useQueryClient()
  const [reference, setReference] = useState('')
  const [busy, setBusy] = useState(false)
  const [failed, setFailed] = useState<string | null>(null)
  const { kind, group } = pending
  const ids = group.members.map((m) => m.participant_id)
  const text = ACTION_TEXT[kind]

  const preview = useQuery({
    queryKey: ['closing', 'merge-preview', ids.join(',')],
    queryFn: () => postJson<MergePreview>('/api/closing/same-branch-merge', { participant_ids: ids, dry_run: true }),
    enabled: kind === 'merge',
  })

  async function run() {
    setBusy(true)
    setFailed(null)
    try {
      if (kind === 'link') await postJson('/api/closing/links', { participant_ids: ids, reference })
      if (kind === 'merge')
        await postJson('/api/closing/same-branch-merge', { participant_ids: ids, reference, dry_run: false })
      if (kind === 'cancel') await postJson(`/api/closing/links/${group.link_group_key}/cancel`, { reference })
      await qc.invalidateQueries({ queryKey: ['closing'] })
      onClose()
    } catch (e) {
      setFailed(e instanceof Error ? e.message : String(e))
    } finally {
      setBusy(false)
    }
  }

  return (
    <Card>
      <CardBody className="space-y-3">
        <div className="text-sm font-semibold text-slate-900">{text.title}</div>
        <ul className="text-sm text-slate-700 list-disc pl-5">
          {group.members.map((m) => (
            <li key={m.participant_id}>
              <span className="font-mono text-xs text-slate-500">{m.branch_id}</span>{' '}
              {[m.prefix, m.first_name, m.last_name].filter(Boolean).join(' ')} — {num(m.minutes)} นาที
              {kind === 'merge' && preview.data?.keep_id === m.participant_id ? ' (รายการหลัก)' : ''}
            </li>
          ))}
        </ul>
        <div className="text-sm text-slate-600">{text.effect}</div>
        {kind === 'link' && (
          <div className="text-sm text-slate-600">
            นาทีสำหรับใบประกาศหลังจับคู่: {num(group.combined_minutes_capped)} (รวมตรงๆ {num(group.combined_minutes)})
          </div>
        )}
        {kind === 'merge' &&
          (preview.data ? (
            <div className="text-sm text-slate-600">
              จะย้าย {num(preview.data.records_moved)} บันทึก ({num(preview.data.minutes_moved)} นาที) ·
              วันที่ซ้อนกับรายการหลัก {num(preview.data.same_day_overlaps)} วัน
            </div>
          ) : (
            <QueryState isLoading={preview.isLoading} error={preview.error} />
          ))}
        <div className="flex items-center gap-2 flex-wrap">
          <ReferenceInput value={reference} onChange={setReference} />
          <Button
            size="sm"
            disabled={busy || reference.trim().length < 3 || (kind === 'merge' && !preview.data)}
            onClick={run}
          >
            {busy ? 'กำลังบันทึก…' : text.confirm}
          </Button>
          <Button size="sm" variant="secondary" disabled={busy} onClick={onClose}>
            ปิด
          </Button>
        </div>
        {failed && <ErrorMessage>{failed}</ErrorMessage>}
      </CardBody>
    </Card>
  )
}

type DuplicateMode = 'cross_branch' | 'same_branch' | 'similar'

const DUPLICATE_MODES: Array<{ key: DuplicateMode; label: string; query: string; note: string }> = [
  { key: 'cross_branch', label: 'ข้ามสาขา', query: 'scope=cross_branch&confidence=exact', note: 'ชื่อ-นามสกุลตรงกัน อยู่มากกว่า 1 สาขา' },
  { key: 'same_branch', label: 'ในสาขาเดียวกัน', query: 'scope=same_branch&confidence=exact', note: 'ชื่อ-นามสกุลตรงกัน ลงทะเบียนซ้ำในสาขาเดียว' },
  { key: 'similar', label: 'สะกดใกล้เคียง', query: 'scope=all&confidence=similar', note: 'สะกดต่างกัน 1 ตัวอักษร — อาจเป็นคนเดียวกันหรือคนละคน ต้องให้สาขายืนยัน' },
]

function DuplicatesTab() {
  const [mode, setMode] = useState<DuplicateMode>('cross_branch')
  const [search, setSearch] = useState('')
  const [pending, setPending] = useState<PendingAction | null>(null)
  const current = DUPLICATE_MODES.find((m) => m.key === mode)!
  const { data, isLoading, error } = useQuery({
    queryKey: ['closing', 'duplicates', mode],
    queryFn: () => getJson<Duplicates>(`/api/closing/duplicates?${current.query}`),
  })
  const groups = (data?.groups ?? []).filter((g) =>
    g.members.some((m) => matches(search, m.first_name, m.last_name, m.branch_id, m.branch_name, m.member_code)),
  )

  return (
    <div className="space-y-4">
      <div className="flex items-center gap-2 flex-wrap">
        {DUPLICATE_MODES.map((m) => (
          <Button key={m.key} size="sm" variant={mode === m.key ? 'primary' : 'secondary'} onClick={() => setMode(m.key)}>
            {m.label}
          </Button>
        ))}
        <SearchBox value={search} onChange={setSearch} />
        <div className="ml-auto">
          <DownloadButton kind="duplicates">ดาวน์โหลด CSV (ทุกกลุ่ม)</DownloadButton>
        </div>
      </div>
      {data && (
        <div className="text-sm text-slate-600">
          {num(groups.length)} กลุ่ม{search.trim() ? ` (จากทั้งหมด ${num(data.count)})` : ''} — {current.note}
        </div>
      )}
      {pending && <ActionPanel key={`${pending.kind}|${pending.group.key}`} pending={pending} onClose={() => setPending(null)} />}
      {!data ? (
        <QueryState isLoading={isLoading} error={error} />
      ) : groups.length === 0 ? (
        <EmptyState>ไม่พบรายการ</EmptyState>
      ) : (
        <Table>
          <Thead>
            <tr>
              <Th>กลุ่ม</Th>
              <Th>สาขา</Th>
              <Th>รหัส</Th>
              <Th>ชื่อ-นามสกุล</Th>
              <Th align="right">นาที</Th>
              <Th align="right">วัน</Th>
              <Th align="right">ถ้ารวม (ตรงๆ)</Th>
              <Th align="right">ถ้ารวม (ไม่เกิน {data.daily_cap}/วัน)</Th>
              <Th align="right">วันที่ซ้อนกัน</Th>
              <Th>ดำเนินการ</Th>
            </tr>
          </Thead>
          <tbody>
            {groups.map((g, gi) =>
              g.members.map((m, mi) => (
                <Tr key={`${g.key}|${m.participant_id}`} className={mi === 0 ? 'border-t-2 border-slate-200' : ''}>
                  <Td className="text-slate-500">{mi === 0 ? gi + 1 : ''}</Td>
                  <Td>
                    <span className="font-mono text-xs text-slate-500">{m.branch_id}</span> {m.branch_name}
                  </Td>
                  <Td className="font-mono text-xs">{m.member_code ?? '—'}</Td>
                  <Td className="font-medium text-slate-900">
                    {[m.prefix, m.first_name, m.last_name].filter(Boolean).join(' ')}
                  </Td>
                  <Td align="right">{num(m.minutes)}</Td>
                  <Td align="right">{num(m.days)}</Td>
                  <Td align="right">{mi === 0 ? num(g.combined_minutes) : ''}</Td>
                  <Td align="right" className="font-semibold">
                    {mi === 0 ? num(g.combined_minutes_capped) : ''}
                  </Td>
                  <Td align="right">{mi === 0 ? num(g.overlap_days) : ''}</Td>
                  <Td>
                    {mi !== 0 ? null : g.link_group_key ? (
                      <span className="inline-flex items-center gap-2">
                        <Badge tone="green">จับคู่แล้ว</Badge>
                        <Button size="sm" variant="secondary" onClick={() => setPending({ kind: 'cancel', group: g })}>
                          ยกเลิก
                        </Button>
                      </span>
                    ) : g.mergeable ? (
                      <Button size="sm" variant="secondary" onClick={() => setPending({ kind: 'merge', group: g })}>
                        รวมในสาขา
                      </Button>
                    ) : (
                      <Button size="sm" variant="secondary" onClick={() => setPending({ kind: 'link', group: g })}>
                        จับคู่เป็นคนเดียวกัน
                      </Button>
                    )}
                  </Td>
                </Tr>
              )),
            )}
          </tbody>
        </Table>
      )}
    </div>
  )
}

// ─── Tab: ถูกกันตอน sync ─────────────────────────────────────────────────────

function BlockedTab() {
  const [search, setSearch] = useState('')
  const { data, isLoading, error } = useQuery({
    queryKey: ['closing', 'blocked'],
    queryFn: () => getJson<Blocked>('/api/closing/blocked'),
  })
  if (!data) return <QueryState isLoading={isLoading} error={error} />
  const items = data.items.filter((i) =>
    matches(search, i.name, i.sheet_branch_id, i.sheet_branch_name, i.registered_branch_id, i.registered_branch_name),
  )

  return (
    <div className="space-y-4">
      <div className="flex items-center gap-2 flex-wrap">
        <span className="text-sm text-slate-600">
          {num(data.count)} รายการ — คนที่กรอกใน Google Sheet ของสาขาหนึ่ง แต่ระบบไม่นับให้เพราะชื่อลงทะเบียนอยู่อีกสาขา
          นาทีของแถวเหล่านี้ไม่อยู่ในยอดรวม
        </span>
        <SearchBox value={search} onChange={setSearch} />
        <div className="ml-auto">
          <DownloadButton kind="blocked">ดาวน์โหลด CSV</DownloadButton>
        </div>
      </div>
      {data.source === 'sync_log' && (
        <div className="text-sm text-slate-700 bg-slate-50 border border-slate-200 rounded-md p-3">
          ยังไม่มีข้อมูลจากรอบ sync ล่าสุด จึงแสดงจาก sync log (ได้เฉพาะจำนวนแถว) — จำนวนวันและนาทีจะขึ้นหลัง sync รอบถัดไป
        </div>
      )}
      {data.truncated_branches.length > 0 && (
        <div className="text-sm text-amber-800 bg-amber-50 border border-amber-200 rounded-md p-3">
          รายการอาจไม่ครบ: sync log เก็บ error ไว้สูงสุด 100 รายการต่อรอบ และมี {data.truncated_branches.length} สาขาที่ error เกิน (
          {data.truncated_branches.map((t) => t.branch_id).join(', ')})
        </div>
      )}
      {items.length === 0 ? (
        <EmptyState>ไม่พบแถวที่ถูกกัน</EmptyState>
      ) : (
        <Table>
          <Thead>
            <tr>
              <Th>ชื่อ-นามสกุล</Th>
              <Th>สาขาที่กรอกใน sheet</Th>
              <Th>สาขาที่ลงทะเบียนอยู่</Th>
              <Th align="right">{data.source === 'table' ? 'วันที่ไม่ถูกนับ' : 'แถวที่ถูกกัน'}</Th>
              <Th align="right">นาทีที่ไม่ถูกนับ</Th>
              <Th>ช่วงวันที่</Th>
              <Th align="right">นาทีที่หายจาก sheet แล้ว</Th>
              <Th align="right">นาทีที่นับอยู่ในสาขาที่ลงทะเบียน</Th>
            </tr>
          </Thead>
          <tbody>
            {items.map((i) => (
              <Tr key={`${i.sheet_branch_id}|${i.name}|${i.registered_branch_id}`}>
                <Td className="font-medium text-slate-900">{i.name}</Td>
                <Td>
                  <span className="font-mono text-xs text-slate-500">{i.sheet_branch_id}</span> {i.sheet_branch_name}
                </Td>
                <Td>
                  <span className="font-mono text-xs text-slate-500">{i.registered_branch_id}</span>{' '}
                  {i.registered_branch_name ?? ''}
                </Td>
                <Td align="right">{num(i.blocked_rows)}</Td>
                <Td align="right" className="font-semibold">
                  {num(i.minutes)}
                </Td>
                <Td className="text-slate-600">{i.first_date ? `${i.first_date} ถึง ${i.last_date}` : '—'}</Td>
                <Td align="right">{i.missing_days ? `${num(i.missing_minutes)} (${num(i.missing_days)} วัน)` : '—'}</Td>
                <Td align="right">{num(i.registered_minutes)}</Td>
              </Tr>
            ))}
          </tbody>
        </Table>
      )}
    </div>
  )
}

// ─── Tab: ผลกระทบรายสาขา ────────────────────────────────────────────────────

function ImpactTab() {
  const [search, setSearch] = useState('')
  const { data, isLoading, error } = useQuery({
    queryKey: ['closing', 'impact'],
    queryFn: () => getJson<Impact>('/api/closing/impact'),
  })
  if (!data) return <QueryState isLoading={isLoading} error={error} />
  const rows = data.branches.filter((b) => matches(search, b.branch_id, b.branch_name))
  const t = data.totals

  return (
    <div className="space-y-4">
      <div className="flex items-center gap-2 flex-wrap">
        <span className="text-sm text-slate-600">
          {num(rows.length)} สาขาที่เกี่ยวข้อง — เป็นยอดของคนที่อยู่ในรายการคนซ้ำหรือถูกกัน ยังไม่ใช่ยอดที่จะย้าย
          เพราะยังไม่ได้ตกลงว่ารวมแล้วนาทีจะอยู่สาขาใด
        </span>
        <SearchBox value={search} onChange={setSearch} />
        <div className="ml-auto">
          <DownloadButton kind="impact">ดาวน์โหลด CSV</DownloadButton>
        </div>
      </div>
      {rows.length === 0 ? (
        <EmptyState>ไม่พบสาขาที่เกี่ยวข้อง</EmptyState>
      ) : (
        <Table>
          <Thead>
            <tr>
              <Th>สาขา</Th>
              <Th align="right">ข้ามสาขา (คน)</Th>
              <Th align="right">นาทีในสาขานี้</Th>
              <Th align="right">สะกดใกล้เคียง (คน)</Th>
              <Th align="right">นาทีในสาขานี้</Th>
              <Th align="right">ซ้ำในสาขา (กลุ่ม)</Th>
              <Th align="right">รายการที่เกินมา</Th>
              <Th align="right">ถูกกันที่สาขานี้ (คน)</Th>
              <Th align="right">นาทีที่ไม่ถูกนับ</Th>
              <Th align="right">ลงทะเบียนที่นี่ แต่ถูกกันที่อื่น (คน)</Th>
            </tr>
          </Thead>
          <tbody>
            {rows.map((b) => (
              <Tr key={b.branch_id}>
                <Td>
                  <span className="font-mono text-xs text-slate-500">{b.branch_id}</span> {b.branch_name}
                </Td>
                <Td align="right">{num(b.cross_branch_people)}</Td>
                <Td align="right">{num(b.cross_branch_minutes)}</Td>
                <Td align="right">{num(b.similar_people)}</Td>
                <Td align="right">{num(b.similar_minutes)}</Td>
                <Td align="right">{num(b.same_branch_groups)}</Td>
                <Td align="right">{num(b.same_branch_extra_rows)}</Td>
                <Td align="right">{num(b.blocked_people)}</Td>
                <Td align="right" className="font-semibold">
                  {num(b.blocked_minutes)}
                </Td>
                <Td align="right">{num(b.registered_here_blocked_elsewhere_people)}</Td>
              </Tr>
            ))}
            {!search.trim() && (
              <Tr className="border-t-2 border-slate-300 font-semibold">
                <Td>รวม</Td>
                <Td align="right">{num(t.cross_branch_people)}</Td>
                <Td align="right">{num(t.cross_branch_minutes)}</Td>
                <Td align="right">{num(t.similar_people)}</Td>
                <Td align="right">{num(t.similar_minutes)}</Td>
                <Td align="right">{num(t.same_branch_groups)}</Td>
                <Td align="right">{num(t.same_branch_extra_rows)}</Td>
                <Td align="right">{num(t.blocked_people)}</Td>
                <Td align="right">{num(t.blocked_minutes)}</Td>
                <Td align="right">{num(t.registered_here_blocked_elsewhere_people)}</Td>
              </Tr>
            )}
          </tbody>
        </Table>
      )}
    </div>
  )
}

// ─── Tab: สรุปและส่งออก ──────────────────────────────────────────────────────

const EXPORTS: Array<{ kind: ExportKind; title: string; detail: string }> = [
  { kind: 'branches', title: 'สรุปรายสาขา', detail: 'นาทีของสาขา นาทีหน่วยงานภายนอก จำนวนผู้ร่วม' },
  { kind: 'organizations', title: 'สรุปรายหน่วยงาน', detail: 'บันทึกรายกลุ่มของแต่ละหน่วยงาน/โรงเรียน/วัด' },
  { kind: 'certificates', title: 'รายชื่อสำหรับออกใบประกาศ', detail: 'หนึ่งแถวต่อหนึ่งคน นาทีไม่เกิน 15/วัน รวมคู่ที่จับไว้และแถวที่ถูกกันตอน sync — มีชื่อ-นามสกุล' },
  { kind: 'participants', title: 'สรุปรายบุคคล', detail: 'นาที วัน และสถานะชื่อซ้ำ — มีชื่อ-นามสกุล' },
  { kind: 'duplicates', title: 'รายชื่อคนซ้ำ', detail: 'ข้ามสาขาและในสาขา พร้อมยอดถ้ารวม — มีชื่อ-นามสกุล' },
  { kind: 'impact', title: 'ผลกระทบรายสาขา', detail: 'จำนวนคนและนาทีที่เกี่ยวกับการรวมคนซ้ำและแถวที่ถูกกัน ต่อสาขา' },
  { kind: 'date_issues', title: 'วันที่ที่ต้องแก้ทีละใบ', detail: 'บันทึกที่วันที่อยู่นอกช่วงโครงการและแปลงปีอัตโนมัติไม่ได้ — มีเฉพาะรหัสบันทึกและสาขา' },
  { kind: 'blocked', title: 'ถูกกันตอน sync', detail: 'คนที่ระบบไม่นับเพราะชื่ออยู่สาขาอื่น — มีชื่อ-นามสกุล' },
]

function ExportTab() {
  const { data, isLoading, error } = useQuery({
    queryKey: ['closing', 'summary'],
    queryFn: () => getJson<Summary>('/api/closing/summary'),
  })

  return (
    <div className="space-y-6">
      {!data ? (
        <QueryState isLoading={isLoading} error={error} />
      ) : (
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
          <Stat label="นาทีรวมที่อนุมัติแล้ว" value={num(data.total_minutes)} sub={`${data.percent_of_target ?? '—'}% ของเป้า ${num(data.target_minutes)}`} />
          <Stat label="นาทีรายบุคคล" value={num(data.individual_minutes)} sub={`ผู้ร่วมที่มีบันทึก ${num(data.participants_with_records)} จาก ${num(data.participants_approved)}`} />
          <Stat label="นาทีหน่วยงานภายนอก" value={num(data.external_minutes)} sub={`หน่วยงานที่มีบันทึก ${num(data.external_orgs_with_records)} จาก ${num(data.external_orgs_approved)}`} />
          <Stat label="สาขาที่มีบันทึก" value={num(data.branches_with_records)} sub={`จาก ${num(data.branches_total)} สาขา · บันทึกรายกลุ่มของสาขา ${num(data.branch_bulk_minutes)} นาที`} />
        </div>
      )}
      <Card>
        <CardBody className="space-y-3">
          <div className="text-sm text-slate-600">
            ไฟล์ CSV (UTF-8 เปิดใน Excel ได้) นับเฉพาะบันทึกที่อนุมัติแล้ว ณ เวลาที่กดดาวน์โหลด — ไฟล์ที่มีชื่อ-นามสกุลควรส่งเฉพาะทีมที่เกี่ยวข้อง
          </div>
          <div className="divide-y divide-slate-100">
            {EXPORTS.map((e) => (
              <div key={e.kind} className="flex items-center gap-4 py-3">
                <div className="flex-1">
                  <div className="text-sm font-medium text-slate-900">{e.title}</div>
                  <div className="text-xs text-slate-500">{e.detail}</div>
                </div>
                <DownloadButton kind={e.kind}>ดาวน์โหลด CSV</DownloadButton>
              </div>
            ))}
          </div>
        </CardBody>
      </Card>
    </div>
  )
}

// ─── Tab: ประวัติการดำเนินการ ────────────────────────────────────────────────

const ACTION_LABEL: Record<string, string> = {
  link_create: 'จับคู่',
  link_cancel: 'ยกเลิกการจับคู่',
  same_branch_merge: 'รวมในสาขา',
  same_branch_merge_undo: 'ย้อนการรวมในสาขา',
  project_close: 'ปิดรับข้อมูล',
  project_reopen: 'เปิดรับข้อมูลอีกครั้ง',
}

function HistoryTab() {
  const qc = useQueryClient()
  const [undoId, setUndoId] = useState<number | null>(null)
  const [reference, setReference] = useState('')
  const [failed, setFailed] = useState<string | null>(null)
  const { data, isLoading, error } = useQuery({
    queryKey: ['closing', 'actions'],
    queryFn: () => getJson<{ count: number; actions: ClosingAction[] }>('/api/closing/actions'),
  })
  if (!data) return <QueryState isLoading={isLoading} error={error} />

  async function undo(id: number) {
    setFailed(null)
    try {
      await postJson(`/api/closing/actions/${id}/undo`, { reference })
      setUndoId(null)
      setReference('')
      await qc.invalidateQueries({ queryKey: ['closing'] })
    } catch (e) {
      setFailed(e instanceof Error ? e.message : String(e))
    }
  }

  if (data.actions.length === 0) return <EmptyState>ยังไม่มีการดำเนินการ</EmptyState>
  return (
    <div className="space-y-4">
      {failed && <ErrorMessage>{failed}</ErrorMessage>}
      <Table>
        <Thead>
          <tr>
            <Th>เวลา</Th>
            <Th>การดำเนินการ</Th>
            <Th>อ้างอิง</Th>
            <Th>รหัสที่เกี่ยวข้อง</Th>
            <Th>โดย</Th>
            <Th>ย้อน</Th>
          </tr>
        </Thead>
        <tbody>
          {data.actions.map((a) => (
            <Tr key={a.id}>
              <Td className="whitespace-nowrap">{new Date(a.created_at).toLocaleString('th-TH')}</Td>
              <Td>
                {ACTION_LABEL[a.action] ?? a.action}
                {a.undone_at && <span className="ml-2 text-xs text-slate-500">(ถูกย้อนแล้ว)</span>}
              </Td>
              <Td>{a.reference}</Td>
              <Td className="font-mono text-xs text-slate-600">{JSON.stringify(a.detail)}</Td>
              <Td>{a.created_by}</Td>
              <Td>
                {!a.can_undo ? null : undoId === a.id ? (
                  <span className="inline-flex items-center gap-2">
                    <ReferenceInput value={reference} onChange={setReference} />
                    <Button size="sm" disabled={reference.trim().length < 3} onClick={() => undo(a.id)}>
                      ยืนยันย้อน
                    </Button>
                  </span>
                ) : (
                  <Button size="sm" variant="secondary" onClick={() => setUndoId(a.id)}>
                    ย้อน
                  </Button>
                )}
              </Td>
            </Tr>
          ))}
        </tbody>
      </Table>
    </div>
  )
}

function Stat({ label, value, sub }: { label: string; value: string; sub: string }) {
  return (
    <Card>
      <CardBody>
        <div className="text-xs text-slate-500">{label}</div>
        <div className="text-2xl font-semibold text-slate-900 tabular-nums mt-1">{value}</div>
        <div className="text-xs text-slate-500 mt-1">{sub}</div>
      </CardBody>
    </Card>
  )
}

function DownloadButton({ kind, children }: { kind: ExportKind; children: ReactNode }) {
  const [busy, setBusy] = useState(false)
  const [failed, setFailed] = useState<string | null>(null)

  async function run() {
    setBusy(true)
    setFailed(null)
    try {
      await downloadCsv(kind)
    } catch (e) {
      setFailed(String(e))
    } finally {
      setBusy(false)
    }
  }

  return (
    <span className="inline-flex items-center gap-2">
      {failed && <span className="text-xs text-red-700">ดาวน์โหลดไม่สำเร็จ ({failed})</span>}
      <Button size="sm" variant="secondary" disabled={busy} onClick={run}>
        {busy ? 'กำลังเตรียมไฟล์…' : children}
      </Button>
    </span>
  )
}
