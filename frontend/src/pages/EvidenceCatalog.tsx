import { useEffect, useMemo, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ChevronRight, Eye, Plus, ScanText, ShieldCheck, X } from 'lucide-react'
import { api, message, post, upload } from '../api'
import { useSession } from '../App'
import { formatNumber } from '../format'
import '../catalog.css'

const KIND_LABELS: Record<string, string> = {
  'GRS / RCS': '范围证书',
  'ISCC PLUS': 'ISCC PLUS',
  'OEKO-TEX ECO PASSPORT': '生态护照',
  LCA: '生命周期评价',
  ISO: '管理体系',
  TDS: '技术资料',
}

const CERT_KINDS = Object.keys(KIND_LABELS)

const LOW_CONFIDENCE = 0.75

const CERT_EMPTY: Record<string, string> = {
  title: '',
  kind: '',
  document_number: '',
  site: '',
  valid_from: '',
  valid_to: '',
  product_codes: '',
  issuer: '',
  issued_at: '',
  summary: '',
  language: 'zh',
}

const PRICE_EMPTY: Record<string, string> = {
  order_number: '',
  ordered_at: '',
  customer: '',
  monthly_tons: '',
  unit_price_cny_kg: '',
  trade_term: '',
  payment_terms: '',
  delivery_window: '',
  packaging: '',
  source: '',
}

const SPEC_EMPTY: Record<string, string> = {
  language: 'zh',
  item: '',
  unit: '',
  standard: '',
  test_method: '',
  page: '',
}

function noValidity(item: any) {
  if (typeof item.has_validity === 'boolean') return !item.has_validity
  return !item.valid_to
}

function pickFields(fields: any, allowed: Record<string, string>) {
  const result: Record<string, string> = {}
  Object.entries(fields || {}).forEach(([key, value]) => {
    if (!(key in allowed)) return
    if (Array.isArray(value)) result[key] = value.join(',')
    else if (value === null || value === undefined) result[key] = ''
    else result[key] = String(value)
  })
  return result
}

function Validity({ item }: { item: any }) {
  if (noValidity(item)) return <span className="tag warn">有效期未注明</span>
  const days = typeof item.days_to_expiry === 'number' ? item.days_to_expiry : null
  const expired = Boolean(item.expired) || (days !== null && days < 0)
  return (
    <div className="validity">
      <span className="validity-date">有效至 {item.valid_to}</span>
      {days !== null && (
        expired ? (
          <span className="tag danger">已过期 {Math.abs(days)} 天</span>
        ) : (
          <span className={item.expiring_soon ? 'tag warn' : 'tag ok'}>还剩 {days} 天</span>
        )
      )}
    </div>
  )
}

function FieldRow({
  label,
  value,
  onChange,
  placeholder,
  lowConfidence,
}: {
  label: string
  value: string
  onChange: (value: string) => void
  placeholder?: string
  lowConfidence?: boolean
}) {
  return (
    <label className="field-label">
      <span className="field-label-text">
        {label}
        {lowConfidence && <span className="tag warn">待核对</span>}
      </span>
      <input value={value} placeholder={placeholder} onChange={(event) => onChange(event.target.value)} />
    </label>
  )
}

function CertificateDialog({
  productCode,
  onClose,
  onAdded,
}: {
  productCode: string
  onClose: () => void
  onAdded: (title: string) => void
}) {
  const [file, setFile] = useState<File | null>(null)
  const [parsed, setParsed] = useState<any>(null)
  const [form, setForm] = useState<Record<string, string>>({ ...CERT_EMPTY, product_codes: productCode })
  const [error, setError] = useState('')
  const confidence: Record<string, number> = parsed?.confidence || {}
  const isLow = (key: string) => typeof confidence[key] === 'number' && confidence[key] < LOW_CONFIDENCE

  const parse = useMutation({
    mutationFn: (target: File) => {
      const payload = new FormData()
      payload.append('file', target)
      return upload('evidence/parse/', payload)
    },
    onSuccess: (data: any) => {
      setParsed(data)
      setForm((current) => ({ ...current, ...pickFields(data?.fields, CERT_EMPTY) }))
      setError('')
    },
    onError: (problem: unknown) => setError(message(problem)),
  })

  const archive = useMutation({
    mutationFn: () => {
      if (!file) throw new Error('请先选择要上传的 PDF 原件')
      const payload = new FormData()
      payload.append('file', file)
      Object.entries(form).forEach(([key, value]) => payload.append(key, value))
      return upload('evidence/archive/', payload)
    },
    onSuccess: () => onAdded(form.title || file?.name || '证书报告'),
    onError: (problem: unknown) => setError(message(problem)),
  })

  const setField = (key: string, value: string) => setForm((current) => ({ ...current, [key]: value }))
  const kindOptions = CERT_KINDS.includes(form.kind) || !form.kind ? CERT_KINDS : [form.kind, ...CERT_KINDS]
  const pages: string[] = Array.isArray(parsed?.pages) ? parsed.pages : []

  return (
    <div className="overlay" onClick={onClose}>
      <section className="dialog ocr-dialog" onClick={(event) => event.stopPropagation()}>
        <div className="panel-heading">
          <h2>添加证书报告</h2>
          <button className="icon-button" aria-label="关闭" onClick={onClose}><X size={20} /></button>
        </div>
        {error && <div className="error-banner">{error}</div>}
        <div className="ocr-layout">
          <div className="ocr-pages">
            <h3>原件预览</h3>
            {pages.length > 0
              ? pages.map((src, index) => <img key={index} src={src} alt={`识别页 ${index + 1}`} />)
              : <div className="empty-state">选择 PDF 并点击「识别」后，这里会显示原件页面。</div>}
          </div>
          <div className="ocr-form">
            <label className="field-label">
              <span className="field-label-text">PDF 原件</span>
              <input
                type="file"
                accept="application/pdf,.pdf"
                onChange={(event) => {
                  const target = event.target.files?.[0] || null
                  setFile(target)
                  setParsed(null)
                }}
              />
            </label>
            <div className="button-row">
              <button
                className="button secondary small"
                disabled={!file || parse.isPending}
                onClick={() => file && parse.mutate(file)}
              >
                <ScanText size={15} />
                {parse.isPending ? '正在识别证书内容…' : '识别'}
              </button>
              {parsed && <span className="panel-meta">已识别 {parsed.page_count || pages.length || 0} 页</span>}
            </div>
            {parsed?.sources === 'manual' && (
              <div className="hint ocr-hint">{parsed.message || '未能自动识别，请手工填写下面的字段。'}</div>
            )}
            <label className="field-label">
              <span className="field-label-text">
                资料类型
                {isLow('kind') && <span className="tag warn">待核对</span>}
              </span>
              <select value={form.kind} onChange={(event) => setField('kind', event.target.value)}>
                <option value="">请选择</option>
                {kindOptions.map((kind) => (
                  <option key={kind} value={kind}>{KIND_LABELS[kind] || kind}</option>
                ))}
              </select>
            </label>
            <FieldRow label="证书名称" value={form.title} onChange={(value) => setField('title', value)} lowConfidence={isLow('title')} />
            <FieldRow label="证书编号" value={form.document_number} onChange={(value) => setField('document_number', value)} lowConfidence={isLow('document_number')} />
            <FieldRow label="生产厂址" value={form.site} onChange={(value) => setField('site', value)} lowConfidence={isLow('site')} />
            <FieldRow label="生效日期" value={form.valid_from} onChange={(value) => setField('valid_from', value)} placeholder="YYYY-MM-DD" lowConfidence={isLow('valid_from')} />
            <FieldRow label="有效期至" value={form.valid_to} onChange={(value) => setField('valid_to', value)} placeholder="YYYY-MM-DD" lowConfidence={isLow('valid_to')} />
            <FieldRow label="适用产品牌号" value={form.product_codes} onChange={(value) => setField('product_codes', value)} placeholder="WT001,WT002" lowConfidence={isLow('product_codes')} />
            <FieldRow label="出证机构" value={form.issuer} onChange={(value) => setField('issuer', value)} lowConfidence={isLow('issuer')} />
            <FieldRow label="出证日期" value={form.issued_at} onChange={(value) => setField('issued_at', value)} placeholder="YYYY-MM-DD" lowConfidence={isLow('issued_at')} />
            <label className="field-label">
              <span className="field-label-text">资料语言</span>
              <select value={form.language} onChange={(event) => setField('language', event.target.value)}>
                <option value="zh">中文</option>
                <option value="en">英文</option>
              </select>
            </label>
            <label className="field-label">
              <span className="field-label-text">
                适用范围与限制
                {isLow('summary') && <span className="tag warn">待核对</span>}
              </span>
              <textarea value={form.summary} onChange={(event) => setField('summary', event.target.value)} />
            </label>
          </div>
        </div>
        <div className="dialog-foot">
          <button
            className="button primary"
            disabled={!file || !form.title.trim() || archive.isPending}
            onClick={() => archive.mutate()}
          >
            {archive.isPending ? '正在添加…' : '确认添加'}
          </button>
          <button className="button secondary" onClick={onClose}>取消</button>
        </div>
      </section>
    </div>
  )
}

function PriceDialog({
  productCode,
  onClose,
  onAdded,
}: {
  productCode: string
  onClose: () => void
  onAdded: () => void
}) {
  const [form, setForm] = useState<Record<string, string>>({ ...PRICE_EMPTY })
  const [error, setError] = useState('')
  const setField = (key: string, value: string) => setForm((current) => ({ ...current, [key]: value }))

  const save = useMutation({
    mutationFn: () => {
      const payload = {
        order_number: form.order_number.trim(),
        ordered_at: form.ordered_at.trim(),
        customer: form.customer.trim(),
        monthly_tons: form.monthly_tons.trim() === '' ? null : Number(form.monthly_tons),
        unit_price_cny_kg: form.unit_price_cny_kg.trim() === '' ? null : Number(form.unit_price_cny_kg),
        trade_term: form.trade_term.trim(),
        payment_terms: form.payment_terms.trim(),
        delivery_window: form.delivery_window.trim(),
        packaging: form.packaging.trim(),
        source: form.source.trim(),
      }
      return post(`products/${productCode}/price_history/`, payload)
    },
    onSuccess: onAdded,
    onError: (problem: unknown) => setError(message(problem)),
  })

  return (
    <div className="overlay" onClick={onClose}>
      <section className="dialog narrow" onClick={(event) => event.stopPropagation()}>
        <div className="panel-heading">
          <h2>添加历史成交价</h2>
          <button className="icon-button" aria-label="关闭" onClick={onClose}><X size={20} /></button>
        </div>
        {error && <div className="error-banner">{error}</div>}
        <FieldRow label="订单编号" value={form.order_number} onChange={(value) => setField('order_number', value)} />
        <FieldRow label="成交日期" value={form.ordered_at} onChange={(value) => setField('ordered_at', value)} placeholder="YYYY-MM-DD" />
        <FieldRow label="客户" value={form.customer} onChange={(value) => setField('customer', value)} />
        <FieldRow label="月采购量（吨）" value={form.monthly_tons} onChange={(value) => setField('monthly_tons', value)} />
        <FieldRow label="成交价（元/千克）" value={form.unit_price_cny_kg} onChange={(value) => setField('unit_price_cny_kg', value)} />
        <FieldRow label="贸易条款" value={form.trade_term} onChange={(value) => setField('trade_term', value)} />
        <FieldRow label="付款条件" value={form.payment_terms} onChange={(value) => setField('payment_terms', value)} />
        <FieldRow label="交付时间" value={form.delivery_window} onChange={(value) => setField('delivery_window', value)} />
        <FieldRow label="包装规格" value={form.packaging} onChange={(value) => setField('packaging', value)} />
        <FieldRow label="出处" value={form.source} onChange={(value) => setField('source', value)} />
        <div className="button-row">
          <button
            className="button primary"
            disabled={!form.order_number.trim() || save.isPending}
            onClick={() => save.mutate()}
          >
            {save.isPending ? '正在添加…' : '确认添加'}
          </button>
          <button className="button secondary" onClick={onClose}>取消</button>
        </div>
      </section>
    </div>
  )
}

function SpecDialog({
  productCode,
  onClose,
  onAdded,
}: {
  productCode: string
  onClose: () => void
  onAdded: () => void
}) {
  const [form, setForm] = useState<Record<string, string>>({ ...SPEC_EMPTY })
  const [error, setError] = useState('')
  const setField = (key: string, value: string) => setForm((current) => ({ ...current, [key]: value }))

  const save = useMutation({
    mutationFn: () => {
      const payload = {
        language: form.language,
        item: form.item.trim(),
        unit: form.unit.trim(),
        standard: form.standard.trim(),
        test_method: form.test_method.trim(),
        page: form.page.trim() === '' ? null : Number(form.page),
      }
      return post(`products/${productCode}/specifications/`, payload)
    },
    onSuccess: onAdded,
    onError: (problem: unknown) => setError(message(problem)),
  })

  return (
    <div className="overlay" onClick={onClose}>
      <section className="dialog narrow" onClick={(event) => event.stopPropagation()}>
        <div className="panel-heading">
          <h2>添加技术指标</h2>
          <button className="icon-button" aria-label="关闭" onClick={onClose}><X size={20} /></button>
        </div>
        {error && <div className="error-banner">{error}</div>}
        <label className="field-label">
          <span className="field-label-text">语言</span>
          <select value={form.language} onChange={(event) => setField('language', event.target.value)}>
            <option value="zh">中文</option>
            <option value="en">英文</option>
          </select>
        </label>
        <FieldRow label="项目" value={form.item} onChange={(value) => setField('item', value)} />
        <FieldRow label="单位" value={form.unit} onChange={(value) => setField('unit', value)} />
        <FieldRow label="产品指标" value={form.standard} onChange={(value) => setField('standard', value)} />
        <FieldRow label="检测方法" value={form.test_method} onChange={(value) => setField('test_method', value)} />
        <FieldRow label="页码" value={form.page} onChange={(value) => setField('page', value)} />
        <div className="button-row">
          <button
            className="button primary"
            disabled={!form.item.trim() || save.isPending}
            onClick={() => save.mutate()}
          >
            {save.isPending ? '正在添加…' : '确认添加'}
          </button>
          <button className="button secondary" onClick={onClose}>取消</button>
        </div>
      </section>
    </div>
  )
}

export default function EvidenceCatalog() {
  const cache = useQueryClient()
  const navigate = useNavigate()
  const { data: session } = useSession()
  const canReview = session?.role === 'manager'
  const [productCode, setProductCode] = useState('')
  const [notice, setNotice] = useState('')
  const [preview, setPreview] = useState<any>(null)
  const [previewPage, setPreviewPage] = useState(1)
  const [review, setReview] = useState<{ id: number; title: string; conclusion: string } | null>(null)
  const [dialog, setDialog] = useState<'' | 'certificate' | 'price' | 'spec'>('')

  const products = useQuery<any[]>({ queryKey: ['products'], queryFn: () => api('products/') })
  const evidence = useQuery<any[]>({ queryKey: ['evidence'], queryFn: () => api('evidence/') })
  const specifications = useQuery<any>({
    queryKey: ['specifications', productCode],
    queryFn: () => api(`products/${productCode}/specifications/`),
    enabled: Boolean(productCode),
  })
  const priceHistory = useQuery<any>({
    queryKey: ['price_history', productCode],
    queryFn: () => api(`products/${productCode}/price_history/`),
    enabled: Boolean(productCode),
  })

  const specRows: any[] = specifications.data?.rows || []
  const orders: any[] = priceHistory.data?.orders || []

  const rows = useMemo(() => {
    const list = (evidence.data || []).filter(
      (item) => !item.product_codes?.length || item.product_codes.includes(productCode),
    )
    return [...list].sort((left, right) => {
      const leftMissing = noValidity(left)
      const rightMissing = noValidity(right)
      if (leftMissing !== rightMissing) return leftMissing ? -1 : 1
      const leftDate = left.valid_to || '9999-12-31'
      const rightDate = right.valid_to || '9999-12-31'
      if (leftDate !== rightDate) return leftDate < rightDate ? -1 : 1
      return String(left.title || '').localeCompare(String(right.title || ''), 'zh-Hans-CN')
    })
  }, [evidence.data, productCode])

  const diffRowCount = useMemo(
    () => specRows.filter((row) => (row.has_diff === undefined ? row.status !== '一致' : Boolean(row.has_diff))).length,
    [specRows],
  )

  useEffect(() => {
    const codes = (products.data || []).map((item: any) => item.code).filter(Boolean)
    if (codes.length && !codes.includes(productCode)) setProductCode(codes[0])
  }, [products.data])

  const open = useMutation({
    mutationFn: ({ id, page }: { id: number; page: number }) => api(`evidence/${id}/preview/?page=${page}`),
    onSuccess: (data: any) => {
      setPreview(data)
      setPreviewPage(data?.first_page || 1)
    },
    onError: (problem: unknown) => setNotice(message(problem)),
  })
  const show = (id: number, nextPage = 1) => {
    setPreviewPage(nextPage)
    open.mutate({ id, page: nextPage })
  }

  const markReviewed = useMutation({
    mutationFn: ({ id, reviewed, conclusion }: { id: number; reviewed: boolean; conclusion: string }) =>
      post(`evidence/${id}/mark_reviewed/`, { reviewed, conclusion }),
    onSuccess: (_data: any, variables: any) => {
      setReview(null)
      setNotice(variables.reviewed ? '已登记为已核验' : '已退回待核验')
      cache.invalidateQueries({ queryKey: ['evidence'] })
    },
    onError: (problem: unknown) => setNotice(message(problem)),
  })

  return (
    <>
      <div className="page-heading">
        <h1>资质和历史成交价</h1>
      </div>
      {notice && (
        <div className="notice-banner">
          <span>{notice}</span>
          <button className="icon-button" aria-label="关闭提示" onClick={() => setNotice('')}><X size={16} /></button>
        </div>
      )}

      <div className="tab-row">
        {(products.data || []).map((product: any) => (
          <button
            key={product.code}
            className={productCode === product.code ? 'tab active' : 'tab'}
            onClick={() => setProductCode(product.code)}
          >
            <strong>{product.code}</strong><span>{product.name}</span>
          </button>
        ))}
      </div>

      <section className="panel">
        <div className="panel-heading">
          <h2>证书报告</h2>
          <div className="heading-actions">
            <span className="panel-meta">{rows.length} 份</span>
            <button className="button small secondary" onClick={() => setDialog('certificate')}>
              <Plus size={15} />添加
            </button>
          </div>
        </div>
        {evidence.isLoading && <div className="loading-row">正在载入…</div>}
        {rows.length > 0 && (
          <div className="table-wrap">
            <table className="cat-table cert-table">
              <colgroup>
                <col className="col-title" />
                <col className="col-number" />
                <col className="col-site" />
                <col className="col-validity" />
                <col className="col-review" />
                <col className="col-page" />
              </colgroup>
              <thead>
                <tr>
                  <th>资料</th>
                  <th>编号</th>
                  <th>厂址</th>
                  <th>有效期</th>
                  <th>核验</th>
                  <th>原页</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((item: any) => (
                  <tr
                    key={item.id}
                    className={noValidity(item) ? 'no-validity' : ''}
                    onClick={() => show(item.id)}
                  >
                    <td>
                      <div className="cell-clip">
                        <strong className="clip-text" title={item.title}>{item.title || '未命名资料'}</strong>
                        <small className="clip-text" title={KIND_LABELS[item.kind] || item.kind}>
                          {KIND_LABELS[item.kind] || item.kind || '证书'}
                        </small>
                      </div>
                    </td>
                    <td>
                      <div className="cell-clip">
                        <span className="clip-text" title={item.document_number}>{item.document_number || '无编号'}</span>
                      </div>
                    </td>
                    <td>
                      <div className="cell-clip">
                        <span className="clip-text" title={item.site}>{item.site || '待核实'}</span>
                      </div>
                    </td>
                    <td>
                      <div className="cell-clip"><Validity item={item} /></div>
                    </td>
                    <td>
                      <div className="cell-clip">
                        {item.reviewed ? <span className="tag ok">已核验</span> : <span className="tag warn">待核验</span>}
                        {canReview && (
                          <select
                            className={item.reviewed ? 'cat-select is-reviewed' : 'cat-select is-pending'}
                            title="切换核验状态"
                            value={item.reviewed ? 'reviewed' : 'pending'}
                            onClick={(event) => event.stopPropagation()}
                            onChange={(event) =>
                              markReviewed.mutate({
                                id: item.id,
                                reviewed: event.target.value === 'reviewed',
                                conclusion: item.review_conclusion || '已核对原件，与归档资料一致',
                              })
                            }
                          >
                            <option value="pending">改为待核验</option>
                            <option value="reviewed">改为已核验</option>
                          </select>
                        )}
                      </div>
                    </td>
                    <td>
                      <div className="cell-clip">
                        <div className="page-links" onClick={(event) => event.stopPropagation()}>
                          <button className="text-link" onClick={() => show(item.id)}><Eye size={15} />查看</button>
                          {canReview && (
                            <button
                              className="text-link"
                              onClick={() =>
                                setReview({ id: item.id, title: item.title, conclusion: item.review_conclusion || '' })
                              }
                            >
                              <ShieldCheck size={15} />{item.reviewed ? '更新' : '核验'}
                            </button>
                          )}
                        </div>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        {!evidence.isLoading && rows.length === 0 && <div className="empty-state">该产品暂无登记资料</div>}
        {rows.some((item: any) => noValidity(item)) && (
          <div className="hint">标黄的资料没有注明有效期，请向出证机构索取最新版本后再对外报价。</div>
        )}
      </section>

      <section className="panel">
        <div className="panel-heading">
          <h2>历史成交价</h2>
          <div className="heading-actions">
            <span className="panel-meta">{orders.length} 笔</span>
            <button className="button small secondary" onClick={() => setDialog('price')}>
              <Plus size={15} />添加
            </button>
          </div>
        </div>
        {priceHistory.isLoading && <div className="loading-row">正在载入…</div>}
        {orders.length > 0 && (
          <div className="table-wrap">
            <table className="cat-table price-table">
              <colgroup>
                <col className="col-order" />
                <col className="col-date" />
                <col className="col-customer" />
                <col className="col-tons" />
                <col className="col-price" />
                <col className="col-term" />
                <col className="col-comparable" />
                <col className="col-source" />
              </colgroup>
              <thead>
                <tr>
                  <th>订单编号</th>
                  <th>日期</th>
                  <th>客户</th>
                  <th>月采购量</th>
                  <th>成交价</th>
                  <th>条款</th>
                  <th>可比性</th>
                  <th>出处</th>
                </tr>
              </thead>
              <tbody>
                {orders.map((order: any) => (
                  <tr key={order.order_number + order.product_code}>
                    <td>
                      <div className="cell-clip">
                        <span className="clip-text" title={order.order_number}>{order.order_number}</span>
                      </div>
                    </td>
                    <td>
                      <div className="cell-clip">
                        <span className="clip-text" title={order.ordered_at}>{order.ordered_at || '—'}</span>
                      </div>
                    </td>
                    <td>
                      <div className="cell-clip">
                        <span className="clip-text" title={order.customer}>{order.customer || '—'}</span>
                      </div>
                    </td>
                    <td>
                      <div className="cell-clip">
                        <span className="clip-text">
                          {order.monthly_tons ? `${formatNumber(order.monthly_tons, 2)} 吨` : '—'}
                        </span>
                      </div>
                    </td>
                    <td>
                      <div className="cell-clip">
                        <span className="clip-text">
                          {order.unit_price_cny_kg === null
                            ? '成交价未记录'
                            : `${formatNumber(order.unit_price_cny_kg)} 元/千克`}
                        </span>
                      </div>
                    </td>
                    <td>
                      <div className="cell-clip">
                        <span className="clip-text" title={order.trade_term}>{order.trade_term || '—'}</span>
                      </div>
                    </td>
                    <td>
                      <div className="cell-clip">
                        {order.comparable ? (
                          <span className="tag ok">可比</span>
                        ) : (
                          <span className="tag warn" title={order.excluded_reason}>
                            {order.excluded_reason || '仅作原值对照'}
                          </span>
                        )}
                      </div>
                    </td>
                    <td>
                      <div className="cell-clip">
                        <span className="clip-text" title={order.source}>{order.source}</span>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        {!priceHistory.isLoading && orders.length === 0 && <div className="empty-state">该产品暂无历史成交记录</div>}
        {priceHistory.data?.stats?.count > 0 && (
          <div className="hint">
            可比样本 {priceHistory.data.stats.count} 笔，中位数 {formatNumber(priceHistory.data.stats.median_cny_kg)} 元/千克，范围 {formatNumber(priceHistory.data.stats.min_cny_kg)}–{formatNumber(priceHistory.data.stats.max_cny_kg)} 元/千克。历史成交不能证明客户最高承受价，正式报价以受控价表试算并经经理批准为准。
          </div>
        )}
      </section>

      <section className="panel">
        <div className="panel-heading">
          <h2>技术指标</h2>
          <div className="heading-actions">
            <span className="panel-meta">{specRows.length} 项</span>
            <button className="button small secondary" onClick={() => setDialog('spec')}>
              <Plus size={15} />添加
            </button>
          </div>
        </div>
        {specifications.isLoading && <div className="loading-row">正在载入…</div>}
        {specRows.length > 0 && (
          <div className="table-wrap">
            <table className="cat-table spec-table">
              <colgroup>
                <col className="col-item" />
                <col className="col-unit" />
                <col className="col-standard" />
                <col className="col-method" />
                <col className="col-status" />
                <col className="col-page" />
              </colgroup>
              <thead>
                <tr>
                  <th>项目</th>
                  <th>单位</th>
                  <th>产品指标</th>
                  <th>检测方法</th>
                  <th>中英对照</th>
                  <th>原页</th>
                </tr>
              </thead>
              <tbody>
                {specRows.map((row: any, index: number) => {
                  const hasDiff = row.has_diff === undefined ? row.status !== '一致' : Boolean(row.has_diff)
                  const diffFields: string[] = Array.isArray(row.diff_fields) ? row.diff_fields : []
                  const clickable = hasDiff && row.spec_id !== undefined && row.spec_id !== null
                  const detailPath = `/products/${productCode}/specifications/${row.spec_id}`
                  const itemEn = row.item_en && row.item_en !== row.item ? row.item_en : ''
                  const unitEn = row.unit_en && row.unit_en !== row.unit ? row.unit_en : ''
                  const statusTag = row.status === '一致' ? 'tag ok' : row.status === '差异' ? 'tag danger' : 'tag warn'
                  return (
                    <tr
                      key={row.spec_id ?? index}
                      className={hasDiff ? 'diff-row' : ''}
                      onClick={clickable ? () => navigate(detailPath) : undefined}
                    >
                      <td>
                        <div className="cell-clip">
                          <strong className="clip-text" title={row.item}>{row.item || '—'}</strong>
                          {itemEn && <small className="clip-text" title={itemEn}>{itemEn}</small>}
                        </div>
                      </td>
                      <td>
                        <div className="cell-clip">
                          <span className="clip-text" title={row.unit}>{row.unit || '—'}</span>
                          {unitEn && <small className="clip-text" title={unitEn}>{unitEn}</small>}
                        </div>
                      </td>
                      <td>
                        <div className="cell-clip">
                          <span className="clip-text" title={row.standard}>{row.standard || '—'}</span>
                          {row.standard_en && (
                            <small className="clip-text" title={row.standard_en}>{row.standard_en}</small>
                          )}
                        </div>
                      </td>
                      <td>
                        <div className="cell-clip">
                          <span className="clip-text" title={row.test_method}>{row.test_method || '—'}</span>
                          {row.test_method_en && (
                            <small className="clip-text" title={row.test_method_en}>{row.test_method_en}</small>
                          )}
                        </div>
                      </td>
                      <td>
                        <div className="cell-clip">
                          <div className="spec-status">
                            {clickable ? (
                              <Link className={`${statusTag} tag-link`} to={detailPath}>{row.status_label}</Link>
                            ) : (
                              <span className={statusTag}>{row.status_label}</span>
                            )}
                            {clickable && <ChevronRight size={16} className="row-chevron" />}
                          </div>
                          {hasDiff && diffFields.length > 0 && (
                            <small className="diff-count">{diffFields.length} 处差异</small>
                          )}
                        </div>
                      </td>
                      <td>
                        <div className="cell-clip">
                          <div className="page-links" onClick={(event) => event.stopPropagation()}>
                            {row.evidence_id_zh && (
                              <button className="text-link" onClick={() => show(row.evidence_id_zh, row.page)}>
                                <Eye size={15} />{row.page ? `中文第 ${row.page} 页` : '中文原件'}
                              </button>
                            )}
                            {row.evidence_id_en && (
                              <button className="text-link" onClick={() => show(row.evidence_id_en, row.page)}>
                                <Eye size={15} />{row.page ? `英文第 ${row.page} 页` : '英文原件'}
                              </button>
                            )}
                          </div>
                        </div>
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        )}
        {!specifications.isLoading && specRows.length === 0 && <div className="empty-state">该产品暂无技术资料</div>}
        {diffRowCount > 0 && (
          <div className="hint">
            「中英对照」列标记为差异的条目可以点击，进入二级页面查看问题所在并逐项改写为中英文一致。
          </div>
        )}
      </section>

      {preview && (
        <div className="overlay" onClick={() => setPreview(null)}>
          <section className="dialog" onClick={(event) => event.stopPropagation()}>
            <div className="panel-heading">
              <h2>{preview.title} · {preview.document_number || '无编号'} · 共 {preview.page_count} 页</h2>
              <button className="icon-button" aria-label="关闭" onClick={() => setPreview(null)}><X size={20} /></button>
            </div>
            <div className="pager">
              <button
                className="button secondary small"
                disabled={previewPage <= 1}
                onClick={() => show(preview.id, Math.max(previewPage - 1, 1))}
              >
                上一页
              </button>
              <span>第 {preview.first_page}–{preview.last_page} 页</span>
              <button
                className="button secondary small"
                disabled={preview.last_page >= preview.page_count}
                onClick={() => show(preview.id, previewPage + 1)}
              >
                下一页
              </button>
            </div>
            {preview.pages?.map((image: string, index: number) => (
              <img className="scan-page" key={index} src={image} alt={`第 ${preview.first_page + index} 页`} />
            ))}
          </section>
        </div>
      )}

      {review && (
        <div className="overlay" onClick={() => setReview(null)}>
          <section className="dialog narrow" onClick={(event) => event.stopPropagation()}>
            <div className="panel-heading">
              <h2>核验登记 · {review.title}</h2>
              <button className="icon-button" aria-label="关闭" onClick={() => setReview(null)}><X size={20} /></button>
            </div>
            <label className="field-label">
              核验结论与依据
              <textarea
                value={review.conclusion}
                onChange={(event) => setReview({ ...review, conclusion: event.target.value })}
                placeholder="记录查看的范围、厂址、有效期或适用限制"
              />
            </label>
            <div className="button-row">
              <button
                className="button primary"
                disabled={review.conclusion.trim().length < 8 || markReviewed.isPending}
                onClick={() =>
                  markReviewed.mutate({ id: review.id, reviewed: true, conclusion: review.conclusion.trim() })
                }
              >
                保存结论
              </button>
              <button className="button secondary" onClick={() => setReview(null)}>取消</button>
            </div>
          </section>
        </div>
      )}

      {dialog === 'certificate' && (
        <CertificateDialog
          productCode={productCode}
          onClose={() => setDialog('')}
          onAdded={(title) => {
            setDialog('')
            setNotice(`已添加 ${title}`)
            cache.invalidateQueries({ queryKey: ['evidence'] })
          }}
        />
      )}
      {dialog === 'price' && (
        <PriceDialog
          productCode={productCode}
          onClose={() => setDialog('')}
          onAdded={() => {
            setDialog('')
            setNotice('已添加成交记录')
            cache.invalidateQueries({ queryKey: ['price_history', productCode] })
          }}
        />
      )}
      {dialog === 'spec' && (
        <SpecDialog
          productCode={productCode}
          onClose={() => setDialog('')}
          onAdded={() => {
            setDialog('')
            setNotice('已添加技术指标')
            cache.invalidateQueries({ queryKey: ['specifications', productCode] })
          }}
        />
      )}
    </>
  )
}
