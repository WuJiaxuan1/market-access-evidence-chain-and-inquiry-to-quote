import { useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Check, Download, Eye, FlaskConical, Pencil, Send, ShieldAlert, ShieldCheck, Sparkles, Trash2, Undo2, X } from 'lucide-react'
import { api, download, message, post } from '../api'
import { useSession } from '../App'
import ResponseCountdown from '../components/ResponseCountdown'
import {
  checkStatusLabels,
  claimStatusLabels,
  evidenceSummary,
  expiryText,
  fieldLabels,
  formatDate,
  formatMoney,
  formatNumber,
  formatValue,
  isConfirmed,
  parseInput,
  QUOTE_PENDING_FLAGS,
  quoteStatusLabels,
  requirementStatusLabels,
  toInput,
} from '../format'

const CHECK_STATUSES = ['已匹配', '部分匹配', '不匹配', '缺件', '未生效', '过期', '待核实']
const PRIMARY_FIELDS = ['products', 'product_preference', 'first_order_tons', 'monthly_tons', 'containers', 'packaging', 'trade_term', 'destination_port', 'delivery_window', 'payment_terms', 'industry', 'certification_and_documents']
const EDITABLE_FIELDS = ['products', 'product_preference', 'first_order_tons', 'monthly_tons', 'containers', 'packaging', 'trade_term', 'destination_port', 'delivery_window', 'payment_terms', 'industry', 'production_site', 'certification_and_documents']
const SOURCE_ONLY_FIELDS = ['questions', 'brand_requirement', 'end_use', 'market', 'lot_number_question', 'samples', 'alternative_accepted', 'certification_hard', 'attachment_yarn_list']

export default function InquiryWorkflow() {
  const { id = '' } = useParams()
  const cache = useQueryClient()
  const { data: session } = useSession()
  const isManager = session?.role === 'manager'
  const [notice, setNotice] = useState('')
  const [mail, setMail] = useState('')
  const [editing, setEditing] = useState<string | null>(null)
  const [editValue, setEditValue] = useState('')
  const [decision, setDecision] = useState<{ id: number; status: string; conclusion: string } | null>(null)
  const [returnReason, setReturnReason] = useState<Record<number, string>>({})
  const [replyKind, setReplyKind] = useState('阶段性回复')
  const [replyLanguage, setReplyLanguage] = useState('en')
  const [replyWhen, setReplyWhen] = useState(new Date().toISOString().slice(0, 16))
  const [showMail, setShowMail] = useState(false)
  const [showConsistent, setShowConsistent] = useState(false)
  const [showResolved, setShowResolved] = useState(false)
  const [showClosed, setShowClosed] = useState(false)
  const [claimNote, setClaimNote] = useState<{ claim: any; note: string } | null>(null)
  const [taskNote, setTaskNote] = useState<{ id: number; title: string; note: string } | null>(null)
  const [quoteForm, setQuoteForm] = useState<any>(null)
  const [selectedQuoteId, setSelectedQuoteId] = useState<number | null>(null)
  const query = useQuery<any>({ queryKey: ['inquiry', id], queryFn: () => api('inquiries/' + id + '/') })
  const history = useQuery<any>({ queryKey: ['history', id], queryFn: () => api('inquiries/' + id + '/customer_history/') })
  const readiness = useQuery<any>({ queryKey: ['readiness', id], queryFn: () => api('inquiries/' + id + '/readiness/') })
  const customers = useQuery<any[]>({ queryKey: ['customers', 'all'], queryFn: () => api('customers/') })
  const products = useQuery<any[]>({ queryKey: ['products'], queryFn: () => api('products/') })
  const refresh = () => {
    cache.invalidateQueries({ queryKey: ['inquiry', id] })
    cache.invalidateQueries({ queryKey: ['history', id] })
    cache.invalidateQueries({ queryKey: ['dashboard'] })
  }
  const fail = (problem: unknown) => setNotice(message(problem))
  const done = (text: string) => {
    setNotice(text)
    refresh()
  }
  const addMail = useMutation({ mutationFn: () => post(`inquiries/${id}/messages/`, { body: mail }), onSuccess: () => { setMail(''); done('邮件已追加') }, onError: fail })
  const verify = useMutation({ mutationFn: () => post(`inquiries/${id}/verify/`), onSuccess: () => done('核验已更新'), onError: fail })
  const decide = useMutation({
    mutationFn: () => post(`inquiries/${id}/check_decision/`, { check_id: decision?.id, status: decision?.status, conclusion: decision?.conclusion }),
    onSuccess: () => { setDecision(null); done('核验结论已登记') },
    onError: fail,
  })
  const saveField = useMutation({
    mutationFn: (key: string) => post(`inquiries/${id}/requirement/`, { key, value: parseInput(key, editValue), revision: query.data?.revision }),
    onSuccess: () => { setEditing(null); done('需求字段已确认') },
    onError: fail,
  })
  const confirmField = useMutation({
    mutationFn: ({ key, value }: { key: string; value: any }) => post(`inquiries/${id}/requirement/`, { key, value, revision: query.data?.revision }),
    onSuccess: () => done('需求字段已确认'),
    onError: fail,
  })
  const linkCustomer = useMutation({ mutationFn: (customerId: number) => post(`inquiries/${id}/link_customer/`, { customer_id: customerId }), onSuccess: () => done('客户档案已关联'), onError: fail })
  const closeTask = useMutation({ mutationFn: (taskId: number) => post(`inquiries/${id}/review_task/`, { task_id: taskId, status: 'closed', reason: '销售已与客户确认' }), onSuccess: () => done('任务已关闭'), onError: fail })
  const closeTaskWithNote = useMutation({
    mutationFn: () => post(`inquiries/${id}/review_task/`, { task_id: taskNote?.id, status: 'closed', reason: taskNote?.note }),
    onSuccess: () => { setTaskNote(null); done('待办已关闭') },
    onError: fail,
  })
  const reopenTask = useMutation({ mutationFn: (taskId: number) => post(`inquiries/${id}/review_task/`, { task_id: taskId, status: 'open', reason: '' }), onSuccess: () => done('待办已重新打开'), onError: fail })
  const decideClaim = useMutation({
    mutationFn: ({ claim, resolved, note }: { claim: any; resolved: boolean; note: string }) => post(`inquiries/${id}/claim_decision/`, { kind: claim.kind, statement: claim.statement, source_message: claim.source_message, resolved, note }),
    onSuccess: () => { setClaimNote(null); done('已保存核对结果') },
    onError: fail,
  })
  const confirmAll = useMutation({
    mutationFn: () => post(`inquiries/${id}/confirm_requirements/`, { revision: query.data?.revision }),
    onSuccess: (data: any) => done(data?.confirmed?.length ? `已确认 ${data.confirmed.length} 项需求` : '所有需求字段都已确认'),
    onError: fail,
  })
  const deleteQuote = useMutation({
    mutationFn: (quoteId: number) => post(`inquiries/${id}/delete_quote/`, { quote_id: quoteId }),
    onSuccess: (data: any) => done(`已删除 ${data?.deleted || '草稿'}`),
    onError: fail,
  })
  const downloadDocs = useMutation({
    mutationFn: () => download(`inquiries/${id}/export_documents/`, `认证资料-${id.slice(0, 8)}.zip`),
    onSuccess: () => done('资料包已下载'),
    onError: fail,
  })
  const calculate = useMutation({ mutationFn: (body: any) => post(`inquiries/${id}/quote/`, { ...body, revision: query.data?.revision }), onSuccess: () => done('报价草稿已生成'), onError: fail })
  const submit = useMutation({ mutationFn: (quoteId: number) => post(`inquiries/${id}/submit_quote/`, { quote_id: quoteId }), onSuccess: () => done('已提交经理审批'), onError: fail })
  const withdraw = useMutation({ mutationFn: (quoteId: number) => post(`inquiries/${id}/withdraw_quote/`, { quote_id: quoteId }), onSuccess: () => done('已撤回为草稿'), onError: fail })
  const approve = useMutation({ mutationFn: (quoteId: number) => post(`inquiries/${id}/approve_quote/`, { quote_id: quoteId }), onSuccess: () => done('报价已批准'), onError: fail })
  const returnQuote = useMutation({ mutationFn: (quoteId: number) => post(`inquiries/${id}/return_quote/`, { quote_id: quoteId, reason: returnReason[quoteId] || '' }), onSuccess: () => done('报价已退回'), onError: fail })
  const revise = useMutation({
    mutationFn: (quote: any) => post(`inquiries/${id}/revise_quote/`, { ...quote.inputs, quote_id: quote.id, revision: query.data?.revision }),
    onSuccess: () => done('修订版已生成'),
    onError: fail,
  })
  const draft = useMutation({
    mutationFn: (body: any) => post(`inquiries/${id}/reply_draft/`, body),
    onSuccess: () => done('回复草稿已生成'),
    onError: fail,
  })
  const saveReply = useMutation({
    mutationFn: (body: any) => post(`inquiries/${id}/save_reply/`, body),
    onSuccess: () => done('回复已保存'),
    onError: fail,
  })
  const record = useMutation({
    mutationFn: (body: any) => post(`inquiries/${id}/record_response/`, body),
    onSuccess: () => done('已登记实际回复'),
    onError: fail,
  })
  if (query.isLoading) return <div className="loading-row">正在载入询盘…</div>
  if (query.error || !query.data) return <div className="error-banner">无法载入询盘记录</div>
  const inquiry = query.data
  const requirements = inquiry.requirements || {}
  const catalogCodes: string[] = (products.data || []).map((item: any) => item.code).filter(Boolean)
  const selectedCodes: string[] = requirements.products?.value || catalogCodes
  const checks: any[] = inquiry.checks || []
  const quotes: any[] = inquiry.quotes || []
  const tasks: any[] = inquiry.tasks || []
  const claims: any[] = inquiry.claims || []
  const openTasks = tasks.filter((task) => task.status === 'open')
  const approved = quotes.find((quote) => quote.status === 'approved')
  const selectedQuote = quotes.find((quote) => quote.id === selectedQuoteId) || quotes[quotes.length - 1]
  const reply = inquiry.reply && inquiry.reply.body ? inquiry.reply : null
  const form: any = quoteForm || {
    product_code: selectedCodes[0] || '',
    first_order_tons: toInput('first_order_tons', requirements.first_order_tons?.value) || '24',
    monthly_tons: toInput('monthly_tons', requirements.monthly_tons?.value) || '',
    year: 2027,
    industry: requirements.industry?.value || '纺织业',
    trade_term: requirements.trade_term?.value || '',
    destination_port: requirements.destination_port?.value || '',
    containers: toInput('containers', requirements.containers?.value) || '1',
    payment_terms: requirements.payment_terms?.value || '',
    delivery_window: requirements.delivery_window?.value || '',
    valid_until: '',
    pending_flags: [] as string[],
  }
  const setForm = (patch: Record<string, any>) => setQuoteForm({ ...form, ...patch })
  const fixedFields = PRIMARY_FIELDS.map((key) => [key, requirements[key]] as [string, any])
  const confirmedCount = PRIMARY_FIELDS.filter((key) => requirements[key] && isConfirmed(requirements[key].status)).length
  const conflictingClaims = claims.filter((claim) => claim.status === 'conflict')
  const unverifiedClaims = claims.filter((claim) => claim.status === 'unverified')
  const consistentClaims = claims.filter((claim) => claim.status === 'consistent')
  const pendingClaims = claims.filter((claim) => (claim.status === 'conflict' || claim.status === 'unverified') && !claim.resolved)
  const resolvedClaims = claims.filter((claim) => claim.resolved)
  const humanChecks = checks.filter((check) => check.needs_human)
  const settledChecks = checks.filter((check) => !check.needs_human)
  const summary = evidenceSummary(checks)
  const missingPrimary = PRIMARY_FIELDS.filter((key) => !requirements[key] || !isConfirmed(requirements[key].status))
  const readinessGroups = (() => {
    const items = [...(readiness.data?.missing_requirements || []), ...(readiness.data?.open_evidence || [])]
    const buckets: Record<string, string[]> = {}
    for (const item of items) {
      const owner = item.owner || '其他'
      const label = item.kind === '需求'
        ? (fieldLabels[item.field] || item.text)
        : item.kind === '待办'
          ? item.text
          : item.requirement || item.text
      if (!buckets[owner]) buckets[owner] = []
      if (!buckets[owner].includes(label)) buckets[owner].push(label)
    }
    return Object.entries(buckets)
  })()
  const extraTasks = openTasks.filter((task) => task.source !== 'check')
  const closedTasks = tasks.filter((task) => task.status === 'closed' && task.source !== 'check')
  const claimRow = (claim: any, index: number) => (
    <div className={claim.resolved ? 'claim-row resolved' : 'claim-row'} key={index}>
      <span className={claim.status === 'conflict' ? 'tag danger' : claim.status === 'consistent' ? 'tag ok' : 'tag'}>{claimStatusLabels[claim.status] || claim.status}</span>
      <div>
        <strong>{claim.title || claim.statement}</strong>
        {claim.action && <small>{claim.owner_role ? `${claim.owner_role}：` : ''}{claim.action}</small>}
        {claim.resolved && <small>已核对：{claim.resolution_note}（{claim.resolved_by}）</small>}
      </div>
      {(claim.status === 'conflict' || claim.status === 'unverified') && claim.can_decide && (
        <div className="row-actions">
          {claim.resolved ? (
            <button className="button secondary small" disabled={decideClaim.isPending} onClick={() => decideClaim.mutate({ claim, resolved: false, note: '' })}>重新打开</button>
          ) : (
            <button className="button secondary small" onClick={() => setClaimNote({ claim, note: '' })}>标记已核对</button>
          )}
        </div>
      )}
    </div>
  )
  const editValid = (key: string) => {
    const parsed = parseInput(key, editValue)
    if (parsed === null || parsed === undefined) return false
    if (Array.isArray(parsed)) return parsed.length > 0
    if (typeof parsed === 'number') return Number.isFinite(parsed)
    return String(parsed).trim().length > 0
  }
  const renderField = ([key, field]: [string, any]) => (
    <div className={(field && isConfirmed(field.status) ? 'requirement-cell confirmed' : 'requirement-cell') + (editing === key ? ' editing' : '')} key={key}>
      <label>{fieldLabels[key]}</label>
      {!field && <div className="cell-value empty">客户未说明</div>}
      {field && key === 'certification_and_documents' && editing !== key && (
        <div className="chip-row">
          {(field.value || []).map((item: string) => <span className="chip" key={item}>{item}</span>)}
          <button className="button secondary small" disabled={downloadDocs.isPending} onClick={() => downloadDocs.mutate()}>
            <Download size={14} />下载资料包
          </button>
        </div>
      )}
      {field && editing === key && (
        <div className="cell-editor">
          <input value={editValue} onChange={(event) => setEditValue(event.target.value)} autoFocus />
          <button className="button primary small" onClick={() => saveField.mutate(key)} disabled={saveField.isPending || !editValid(key)}><Check size={15} />保存</button>
          <button className="button secondary small" onClick={() => setEditing(null)}>取消</button>
        </div>
      )}
      {field && editing !== key && key !== 'certification_and_documents' && <div className={formatValue(key, field.value).length > 24 ? 'cell-value compact' : 'cell-value'}>{formatValue(key, field.value)}</div>}
      <small>
        {field ? requirementStatusLabels[field.status] || field.status : '待补充'}
        {EDITABLE_FIELDS.includes(key) && editing !== key && (
          field && isConfirmed(field.status) ? (
            <button className="text-link" onClick={() => { setEditing(key); setEditValue(toInput(key, field.value)) }}><Pencil size={14} />修改</button>
          ) : field ? (
            <>
              <button className="button primary small" disabled={confirmField.isPending} onClick={() => confirmField.mutate({ key, value: field.value })}><Check size={14} />确认</button>
              <button className="text-link" onClick={() => { setEditing(key); setEditValue(toInput(key, field.value)) }}><Pencil size={14} />修改</button>
            </>
          ) : (
            <button className="text-link" onClick={() => { setEditing(key); setEditValue('') }}><Pencil size={14} />补充</button>
          )
        )}
      </small>
    </div>
  )
  const copy = async (text: string) => {
    try {
      await navigator.clipboard.writeText(text)
      setNotice('已复制到剪贴板')
    } catch {
      const area = document.createElement('textarea')
      area.value = text
      document.body.appendChild(area)
      area.select()
      document.execCommand('copy')
      area.remove()
      setNotice('内容已选中，可手动复制')
    }
  }
  return (
    <div className="workflow">
      <div className="page-heading">
        <div>
          <div className="back-link"><Link to="/inquiries">询盘与报价</Link><span>/</span>{inquiry.customer_name}</div>
          <h1>{inquiry.customer_name} <span className="code-chip">{inquiry.reference || '待编号'}</span></h1>
          <p>{inquiry.subject || '产品需求待整理'} · {inquiry.messages.length} 封往来邮件{inquiry.owner_name ? ` · 负责人 ${inquiry.owner_name}` : ''}</p>
        </div>
        <ResponseCountdown dueAt={inquiry.due_at} receivedAt={inquiry.received_at} />
        <button className="button secondary" onClick={() => verify.mutate()} disabled={verify.isPending}>
          <ShieldCheck size={18} />{verify.isPending ? '正在核验…' : '重新核验'}
        </button>
      </div>
      {notice && <div className="notice-banner">{notice}<button className="icon-button" aria-label="关闭提示" onClick={() => setNotice('')}><X size={16} /></button></div>}

      <div className={missingPrimary.length === 0 ? 'verdict ok' : 'verdict'}>
        <ShieldCheck size={20} />
        <div>
          <strong>{missingPrimary.length === 0 ? '需求已齐全，可以进入报价试算' : `还差 ${missingPrimary.length} 项需求要向客户追问`}</strong>
          <small>{missingPrimary.length === 0 ? '12 项客户需求已逐项确认' : missingPrimary.map((key) => fieldLabels[key]).join('、')}</small>
        </div>
      </div>

      {readiness.data && (
        <section className="panel readiness-panel">
          <div className="panel-heading">
            <h2>回邮件前还差这些</h2>
            <span className="panel-meta">{readiness.data.can_quote ? '需求与准入资料已齐，可以试算报价' : readiness.data.summary}</span>
          </div>
          {readinessGroups.length === 0 ? (
            <div className="readiness-clear">需求字段已确认，准入资料已核对完成</div>
          ) : (
            <ul className="readiness-list">
              {readinessGroups.map(([owner, labels]) => (
                <li key={owner}>
                  <span className="tag">{owner}</span>
                  <span className="readiness-text">{labels.join('、')}</span>
                  <span className="readiness-count">{labels.length} 项</span>
                </li>
              ))}
            </ul>
          )}
        </section>
      )}

      <section className="panel">
        <div className="panel-heading">
          <h2>客户需求</h2>
          <div className="heading-actions">
            <span className="panel-meta">{confirmedCount} / {PRIMARY_FIELDS.length} 项已确认</span>
            {confirmedCount < PRIMARY_FIELDS.length && (
              <button className="button primary small" disabled={confirmAll.isPending} onClick={() => confirmAll.mutate()}><Check size={15} />一键确认全部</button>
            )}
          </div>
        </div>
        <div className="requirement-grid">
          {fixedFields.map(renderField)}
        </div>
        <div className="mail-toggle">
          <button className="button secondary" onClick={() => setShowMail(!showMail)}><Eye size={16} />{showMail ? '收起邮件往来' : `查看邮件往来（${inquiry.messages.length} 封）`}</button>
        </div>
        {showMail && (
          <div className="mail-list">
            {!isManager && (
              <div className="inline-add">
                <textarea value={mail} onChange={(event) => setMail(event.target.value)} placeholder="粘贴需要追加的邮件正文，保留原始换行" />
                <button className="button secondary" disabled={!mail.trim() || addMail.isPending} onClick={() => addMail.mutate()}>追加邮件</button>
              </div>
            )}
            {inquiry.messages.map((item: any) => (
              <article className={item.direction === 'inbound' ? 'message-entry inbound' : 'message-entry outbound'} key={item.id}>
                <strong>{item.direction === 'inbound' ? '客户来信' : '销售发出'} · 第 {item.sequence} 封 · {item.source_date || (item.received_at ? formatDate(item.received_at, false) : '时间待确认')}</strong>
                <pre>{item.body}</pre>
              </article>
            ))}
          </div>
        )}
      </section>

      {claims.length > 0 && (
        <section className="panel">
          <div className="panel-heading"><h2>已发出邮件里需要核对的内容</h2><span className="panel-meta">{pendingClaims.length} 项待核对</span></div>
          {pendingClaims.map(claimRow)}
          {pendingClaims.length === 0 && <div className="empty-state">已发出的邮件没有待核对的内容</div>}
          {claimNote && (
            <div className="resolve-box">
              <strong>{claimNote.claim.title || claimNote.claim.statement}</strong>
              <label className="field-label">备注（选填）
                <input value={claimNote.note} onChange={(event) => setClaimNote({ ...claimNote, note: event.target.value })} placeholder="不填即按系统结论记录" />
              </label>
              <div className="button-row">
                <button className="button primary" disabled={decideClaim.isPending} onClick={() => decideClaim.mutate({ claim: claimNote.claim, resolved: true, note: claimNote.note })}>确认已核对</button>
                <button className="button secondary" onClick={() => setClaimNote(null)}>取消</button>
              </div>
            </div>
          )}
          {resolvedClaims.length > 0 && (
            <div className="fold-row">
              <button className="text-link" onClick={() => setShowResolved(!showResolved)}>{showResolved ? '收起' : `展开 ${resolvedClaims.length} 项已核对的内容`}</button>
              {showResolved && <div className="fold-body">{resolvedClaims.map(claimRow)}</div>}
            </div>
          )}
          {consistentClaims.length > 0 && (
            <div className="fold-row">
              <button className="text-link" onClick={() => setShowConsistent(!showConsistent)}>{showConsistent ? '收起' : `展开 ${consistentClaims.length} 项与归档一致的内容`}</button>
              {showConsistent && <div className="fold-body">{consistentClaims.map(claimRow)}</div>}
            </div>
          )}
        </section>
      )}

      <section className="panel">
        <div className="panel-heading">
          <h2>需要人来确认的准入问题</h2>
          <span className="panel-meta">{checks.length === 0 ? '尚未核验' : `${humanChecks.length} 项待确认 · ${settledChecks.length} 项系统已核对`}</span>
        </div>
        {checks.length > 0 && (
          <div className="evidence-counts">
            <span className="ok">已匹配 {summary.matched}</span>
            {summary.pending > 0 && <span>待核实 {summary.pending}</span>}
            {summary.partial > 0 && <span>部分匹配 {summary.partial}</span>}
            {summary.mismatch > 0 && <span className="danger">不匹配 {summary.mismatch}</span>}
            {summary.missing > 0 && <span className="danger">缺件 {summary.missing}</span>}
            {summary.expiring > 0 && <span className="warn">临期 {summary.expiring}</span>}
            {summary.expired > 0 && <span className="danger">已过期 {summary.expired}</span>}
          </div>
        )}
        {checks.length === 0 && <div className="empty-state">点击右上角「重新核验」，按牌号、厂址和有效期逐项对照证据</div>}
        {checks.length > 0 && humanChecks.length === 0 && <div className="empty-state">本单准入资料系统已核对完毕，可以直接试算报价</div>}
        {humanChecks.map((check) => (
          <div className="check-row" key={check.id}>
            <span className={check.status === '已匹配' ? 'tag ok' : check.status === '不匹配' || check.status === '缺件' || check.status === '过期' ? 'tag danger' : 'tag'}>{checkStatusLabels[check.status] || check.status}</span>
            <div className="check-body">
              <strong>{check.requirement}：{check.detail}</strong>
              <small className="next-step">{check.owner_role}：{check.next_step}</small>
              {check.reference && <small>依据 {check.reference}{check.valid_to ? ` · ${expiryText(check.valid_to, check.days_to_expiry)}` : ''}</small>}
              {(check.expiring_soon || check.expired) && (
                <small className={check.expired ? 'expiry danger' : 'expiry warn'}>{check.expired ? `证书已过期 ${Math.abs(check.days_to_expiry || 0)} 天，不能用于本单` : `证书 ${expiryText(check.valid_to, check.days_to_expiry)}，临近到期`}</small>
              )}
              {check.conclusion && <small>登记结论：{check.conclusion}（{check.decided_by_name || '负责人'}）</small>}
            </div>
            {check.can_decide && (
              <div className="row-actions">
                <button className="button secondary small" onClick={() => setDecision({ id: check.id, status: check.status, conclusion: check.conclusion || '' })}>登记结论</button>
              </div>
            )}
          </div>
        ))}
        {decision && (
          <div className="decision-box">
            <label className="field-label">核验状态
              <select value={decision.status} onChange={(event) => setDecision({ ...decision, status: event.target.value })}>
                {CHECK_STATUSES.map((status) => <option key={status}>{status}</option>)}
              </select>
            </label>
            <label className="field-label">结论（选填，不填按状态自动记录）
              <input value={decision.conclusion} onChange={(event) => setDecision({ ...decision, conclusion: event.target.value })} placeholder="例如：已核对证书第 2 页适用范围" />
            </label>
            <div className="button-row">
              <button className="button primary" disabled={decide.isPending} onClick={() => decide.mutate()}>确认结论</button>
              <button className="button secondary" onClick={() => setDecision(null)}>取消</button>
            </div>
          </div>
        )}
      </section>

      {extraTasks.length > 0 && (
        <section className="panel">
          <div className="panel-heading"><h2>其他待办</h2><span className="panel-meta">{extraTasks.length} 项</span></div>
          {extraTasks.map((task) => (
            <div className="task-row" key={task.id}>
              <div><strong>{task.title}</strong><small>{task.owner_role} · 关闭条件：{task.close_condition}</small></div>
              {task.can_close && <div className="row-actions"><button className="button secondary small" onClick={() => setTaskNote({ id: task.id, title: task.title, note: '' })}>关闭</button></div>}
            </div>
          ))}
          {taskNote && (
            <div className="resolve-box">
              <strong>{taskNote.title}</strong>
              <label className="field-label">备注（选填）
                <input value={taskNote.note} onChange={(event) => setTaskNote({ ...taskNote, note: event.target.value })} placeholder="不填即按系统结论记录" />
              </label>
              <div className="button-row">
                <button className="button primary" disabled={closeTaskWithNote.isPending} onClick={() => closeTaskWithNote.mutate()}>确认已处理</button>
                <button className="button secondary" onClick={() => setTaskNote(null)}>取消</button>
              </div>
            </div>
          )}
          {closedTasks.length > 0 && (
            <div className="fold-row">
              <button className="text-link" onClick={() => setShowClosed(!showClosed)}>{showClosed ? '收起' : `展开 ${closedTasks.length} 项已关闭的待办`}</button>
              {showClosed && <div className="fold-body">{closedTasks.map((task) => <div className="task-row closed" key={task.id}><div><strong>{task.title}</strong><small>{task.return_reason || '已关闭'}</small></div>{task.can_close && <div className="row-actions"><button className="button secondary small" disabled={reopenTask.isPending} onClick={() => reopenTask.mutate(task.id)}>重新打开</button></div>}</div>)}</div>}
            </div>
          )}
        </section>
      )}

      <section className="panel">
        <div className="panel-heading"><h2>{isManager ? '报价审批' : '报价准备'}</h2></div>
        {!isManager && (
          <div className="quote-form">
            <label className="field-label">产品
              <select value={form.product_code} onChange={(event) => setForm({ product_code: event.target.value })}>
                {selectedCodes.map((code: string) => <option key={code}>{code}</option>)}
              </select>
            </label>
            <label className="field-label">首批数量（吨）<input value={form.first_order_tons} onChange={(event) => setForm({ first_order_tons: event.target.value })} /></label>
            <label className="field-label">月采购量（吨）<input value={form.monthly_tons} onChange={(event) => setForm({ monthly_tons: event.target.value })} placeholder="单一数值或区间" /></label>
            <label className="field-label">价表年份
              <select value={form.year} onChange={(event) => setForm({ year: Number(event.target.value) })}><option value={2027}>2027</option><option value={2029}>2029</option><option value={2030}>2030</option></select>
            </label>
            <label className="field-label">行业<input value={form.industry} onChange={(event) => setForm({ industry: event.target.value })} /></label>
            <label className="field-label">贸易条款<input value={form.trade_term} onChange={(event) => setForm({ trade_term: event.target.value })} /></label>
            <label className="field-label">目的港<input value={form.destination_port} onChange={(event) => setForm({ destination_port: event.target.value })} /></label>
            <label className="field-label">货柜数量<input value={form.containers} onChange={(event) => setForm({ containers: event.target.value })} /></label>
            <label className="field-label">付款条件<input value={form.payment_terms} onChange={(event) => setForm({ payment_terms: event.target.value })} /></label>
            <label className="field-label">交付时间<input value={form.delivery_window} onChange={(event) => setForm({ delivery_window: event.target.value })} /></label>
            <label className="field-label">报价有效期<input type="date" value={form.valid_until} onChange={(event) => setForm({ valid_until: event.target.value })} /></label>
            <div className="field-label">待经理确认项
              <div className="flag-grid">
                {QUOTE_PENDING_FLAGS.map((flag) => (
                  <label className="flag-option" key={flag}>
                    <input
                      type="checkbox"
                      checked={(form.pending_flags || []).includes(flag)}
                      onChange={(event) => setForm({
                        pending_flags: event.target.checked
                          ? [...(form.pending_flags || []), flag]
                          : (form.pending_flags || []).filter((item: string) => item !== flag),
                      })}
                    />
                    <span>{flag}</span>
                  </label>
                ))}
              </div>
            </div>
            <button className="button primary" disabled={calculate.isPending} onClick={() => calculate.mutate(form)}><FlaskConical size={18} />生成报价方案</button>
          </div>
        )}
        {quotes.length === 0 && <div className="empty-state">尚无报价版本</div>}
        {quotes.length > 0 && (
          <div className="quote-layout">
            <div className="quote-index">
              {quotes.slice().reverse().map((quote) => (
                <button
                  type="button"
                  key={quote.id}
                  className={'quote-index-item' + (selectedQuote?.id === quote.id ? ' active' : '')}
                  onClick={() => setSelectedQuoteId(quote.id)}
                >
                  <span className="quote-index-head">
                    <span className="code-chip">{quote.quote_number}</span>
                    <span className={quote.status === 'approved' ? 'tag ok' : quote.status === 'returned' ? 'tag danger' : 'tag'}>{quoteStatusLabels[quote.status] || quote.status}</span>
                  </span>
                  <strong>{quote.result?.product_code || '未定价'}</strong>
                  <small>{quote.result?.amount_cny
                    ? (quote.status === 'approved' ? `${formatMoney(quote.result.amount_cny)} 元` : `${formatMoney(quote.result.amount_cny)} 元（草稿口径，非正式报价）`)
                    : '未定价'}</small>
                  <small>更新 {formatDate(quote.updated_at)}</small>
                </button>
              ))}
            </div>
            <div className="quote-detail">
            {selectedQuote && (
          <article className="quote-card" key={selectedQuote.id}>
            <div className="quote-head">
              <strong>{selectedQuote.quote_number} · 第 {selectedQuote.revision} 版</strong>
              <span className={selectedQuote.status === 'approved' ? 'tag ok' : selectedQuote.status === 'returned' ? 'tag danger' : 'tag'}>{quoteStatusLabels[selectedQuote.status] || selectedQuote.status}</span>
            </div>
            <div className="quote-metrics">
              <div><small>产品</small><strong>{selectedQuote.result?.product_code}</strong></div>
              <div><small>数量</small><strong>{selectedQuote.inputs?.first_order_tons} 吨 · {selectedQuote.result?.bag_count} 袋</strong></div>
              <div><small>月采购量</small><strong>{selectedQuote.result?.monthly_tons_high ? `${selectedQuote.result.monthly_tons}–${selectedQuote.result.monthly_tons_high} 吨` : `${selectedQuote.result?.monthly_tons} 吨`}</strong></div>
              <div><small>标准价</small><strong>{selectedQuote.result?.base_high_cny_kg && selectedQuote.result.base_high_cny_kg !== selectedQuote.result.base_cny_kg ? `${formatNumber(selectedQuote.result.base_cny_kg)}–${formatNumber(selectedQuote.result.base_high_cny_kg)}` : formatNumber(selectedQuote.result?.base_cny_kg)} 元/千克</strong></div>
              <div><small>行业参考区间</small><strong>{(selectedQuote.result?.industry_range_cny_kg || []).map((item: string) => formatNumber(item, 2)).join(' – ')} 元/千克</strong></div>
              <div><small>单价</small><strong>{selectedQuote.result?.unit_cny_kg ? `${formatNumber(selectedQuote.result.unit_cny_kg)} 元/千克` : '未定价'}</strong></div>
              <div><small>总价</small><strong>{selectedQuote.result?.amount_cny ? `${formatMoney(selectedQuote.result.amount_cny)} 元${selectedQuote.status === 'approved' ? '' : '（草稿口径，非正式报价）'}` : '—'}</strong></div>
              <div><small>有效期至</small><strong>{selectedQuote.valid_until || '待确认'}</strong></div>
            </div>
            {selectedQuote.pending_flags?.length > 0 && (
              <div className="flag-list">
                <small>待经理确认</small>
                {selectedQuote.pending_flags.map((flag: string) => <span className="chip" key={flag}>{flag}</span>)}
              </div>
            )}
            {selectedQuote.blockers?.length > 0 && (
              <div className="blocker-list">
                {selectedQuote.blockers.map((blocker: string) => <div className="blocker" key={blocker}><ShieldAlert size={16} />{blocker}</div>)}
              </div>
            )}
            {selectedQuote.recheck_required && <div className="blocker"><ShieldAlert size={16} />需求或证据已变更：{selectedQuote.recheck_reason}，须重新试算</div>}
            {selectedQuote.return_reason && <div className="blocker"><ShieldAlert size={16} />退回原因：{selectedQuote.return_reason}</div>}
            {selectedQuote.approved_by_name && <small>审批人 {selectedQuote.approved_by_name} · {formatDate(selectedQuote.approved_at)}</small>}
            <div className="button-row">
              {!isManager && selectedQuote.status === 'draft' && (
                <>
                  <button className="button primary" disabled={submit.isPending} onClick={() => submit.mutate(selectedQuote.id)}><Send size={16} />提交经理审批</button>
                  {selectedQuote.blockers?.length > 0 && <span className="submit-hint">还差 {selectedQuote.blockers.length} 项才能提交</span>}
                </>
              )}
              {selectedQuote.status === 'draft' && <button className="button secondary" disabled={deleteQuote.isPending} onClick={() => deleteQuote.mutate(selectedQuote.id)}><Trash2 size={16} />删除草稿</button>}
              {!isManager && selectedQuote.status === 'pending' && <button className="button secondary" disabled={withdraw.isPending} onClick={() => withdraw.mutate(selectedQuote.id)}><Undo2 size={16} />撤回</button>}
              {!isManager && selectedQuote.status === 'returned' && <button className="button secondary" disabled={revise.isPending} onClick={() => revise.mutate(selectedQuote)}>按当前条件修订</button>}
              {isManager && selectedQuote.status === 'pending' && (
                <>
                  <button className="button primary" disabled={approve.isPending} onClick={() => approve.mutate(selectedQuote.id)}><Check size={16} />批准</button>
                  <input className="inline-input" placeholder="退回原因" value={returnReason[selectedQuote.id] || ''} onChange={(event) => setReturnReason({ ...returnReason, [selectedQuote.id]: event.target.value })} />
                  <button className="button secondary" disabled={returnQuote.isPending} onClick={() => returnQuote.mutate(selectedQuote.id)}>退回</button>
                </>
              )}
              {selectedQuote.status === 'approved' && <button className="button secondary" onClick={() => download(`inquiries/${id}/export_quote/?quote_id=${selectedQuote.id}`, `正式报价-${selectedQuote.quote_number}.pdf`)}><Download size={16} />下载正式报价</button>}
            </div>
          </article>
            )}
            </div>
          </div>
        )}
      </section>

      {!isManager && (
        <section className="panel">
          <div className="panel-heading"><h2>客户回复</h2></div>
          <div className="reply-controls">
            <label className="field-label">类型
              <select value={replyKind} onChange={(event) => setReplyKind(event.target.value)}><option>追问</option><option>阶段性回复</option><option>正式报价回复</option></select>
            </label>
            <label className="field-label">语言
              <select value={replyLanguage} onChange={(event) => setReplyLanguage(event.target.value)}><option value="en">英文</option><option value="zh">中文</option></select>
            </label>
            <button className="button secondary" disabled={draft.isPending} onClick={() => draft.mutate({ kind: replyKind, language: replyLanguage, quote_id: replyKind === '正式报价回复' ? approved?.id : undefined, regenerate: reply?.edited })}>
              <Sparkles size={18} />{reply?.edited ? '重新生成' : '生成回复'}
            </button>
          </div>
          {reply && (
            <div className="reply-editor">
              <label className="field-label">邮件主题<input value={reply.subject} onChange={(event) => saveReply.mutate({ subject: event.target.value, body: reply.body })} /></label>
              <label className="field-label">邮件正文<textarea className="reply-text" value={reply.body} onChange={(event) => saveReply.mutate({ subject: reply.subject, body: event.target.value })} /></label>
              <div className="button-row">
                <button className="button secondary" onClick={() => copy(reply.subject)}>复制主题</button>
                <button className="button secondary" onClick={() => copy(reply.body)}>复制正文</button>
                <button className="button primary" onClick={() => copy(reply.subject + '\n\n' + reply.body)}>复制整封邮件</button>
              </div>
            </div>
          )}
          <div className="reply-controls">
            <label className="field-label">实际回复时间<input type="datetime-local" value={replyWhen} onChange={(event) => setReplyWhen(event.target.value)} /></label>
            <button className="button secondary" disabled={record.isPending} onClick={() => record.mutate({ actual_at: new Date(replyWhen).toISOString(), type: replyKind, quote_id: replyKind === '正式报价回复' ? approved?.id : undefined })}><Send size={16} />登记已回复</button>
          </div>
          <small className="hint">复制内容不会登记为已回复；实际发出后再登记时间。</small>
        </section>
      )}

      <section className="panel">
        <div className="panel-heading">
          <h2>客户订单与成交价</h2>
          {!isManager && (
            <select aria-label="关联客户档案" value={inquiry.customer || ''} onChange={(event) => event.target.value && linkCustomer.mutate(Number(event.target.value))}>
              <option value="">关联客户档案</option>
              {(customers.data || []).map((customer) => <option key={customer.id} value={customer.id}>{customer.name}</option>)}
            </select>
          )}
        </div>
        {history.data?.note && <div className="hint">{history.data.note}</div>}
        {history.data?.orders?.length > 0 && (
          <div className="table-wrap">
            <table>
              <thead><tr><th>订单编号</th><th>日期</th><th>产品</th><th>月采购量</th><th>成交价</th><th>条款</th><th>可比性</th></tr></thead>
              <tbody>
                {history.data.orders.map((order: any) => (
                  <tr key={order.order_number + order.product_code}>
                    <td>{order.order_number}</td>
                    <td>{order.ordered_at || '—'}</td>
                    <td>{order.product_code}</td>
                    <td>{order.monthly_tons ? `${formatNumber(order.monthly_tons, 2)} 吨` : '—'}</td>
                    <td>{order.unit_price_cny_kg === null ? '成交价未记录' : `${formatNumber(order.unit_price_cny_kg)} 元/千克`}</td>
                    <td>{order.trade_term || '—'}</td>
                    <td>{order.comparable ? '可比' : order.excluded_reason}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        {history.data?.stats?.count > 0 && <div className="hint">可比样本 {history.data.stats.count} 笔，中位数 {formatNumber(history.data.stats.median_cny_kg)} 元/千克，范围 {formatNumber(history.data.stats.min_cny_kg)}–{formatNumber(history.data.stats.max_cny_kg)} 元/千克。历史成交不能证明客户最高承受价。</div>}
      </section>
    </div>
  )
}
