export const fieldLabels: Record<string, string> = {
  products: '产品牌号',
  product_preference: '牌号选择',
  first_order_tons: '首批数量',
  monthly_tons: '月采购量',
  annual_tons: '年采购量',
  containers: '货柜数量',
  packaging: '包装规格',
  trade_term: '贸易条款',
  origin_port: '起运港',
  destination_port: '目的港',
  shipping_schedule: '船期',
  delivery_window: '交付时间',
  delivery_date: '交付日期',
  payment_terms: '付款条件',
  currency: '币种',
  industry: '所属行业',
  end_use: '最终用途',
  market: '目标市场',
  brand_requirement: '品牌要求',
  certification_and_documents: '认证与资料',
  certification_hard: '认证是否硬性',
  alternative_accepted: '是否接受替代',
  production_site: '生产厂址',
  samples: '样品',
  attachments: '附件',
  attachment_yarn_list: '纱线清单',
  lot_number_question: '批号问题',
  questions: '客户提问',
}

export const quoteStatusLabels: Record<string, string> = {
  draft: '草稿',
  pending: '待经理审批',
  approved: '已批准',
  returned: '已退回',
  superseded: '已替代',
}

export const claimStatusLabels: Record<string, string> = {
  unverified: '待核实',
  consistent: '与归档一致',
  conflict: '与归档不一致',
}

export const checkStatusLabels: Record<string, string> = {
  已匹配: '已匹配',
  部分匹配: '部分匹配',
  不匹配: '不匹配',
  缺件: '缺件',
  未生效: '未生效',
  过期: '过期',
  待核实: '待核实',
}

export const requirementStatusLabels: Record<string, string> = {
  needs_confirmation: '待确认',
  confirmed: '已确认',
  confirmed_fact: '已确认',
  missing_attachment: '缺附件',
}

export const QUOTE_PENDING_FLAGS = ['特殊折扣', '信用额度', '账期', '海运费', '实时汇率', '关税', '历史成交价口径']

export const EXPIRY_WARNING_DAYS = 90

export const specStatusLabels: Record<string, string> = {
  一致: '中英一致',
  差异: '中英有差异',
  单边: '仅有单边',
}

export const specFieldLabels: Record<string, string> = {
  item: '项目',
  unit: '单位',
  standard: '产品指标',
  test_method: '检测方法',
}

export const todoKindLabels: Record<string, string> = {
  需求: '需求',
  准入: '准入',
  邮件: '邮件',
  待办: '待办',
}

export function isConfirmed(status?: string) {
  return status === 'confirmed' || status === 'confirmed_fact'
}

export function expiryText(validTo?: string | null, daysToExpiry?: number | null) {
  if (!validTo) return ''
  if (daysToExpiry === null || daysToExpiry === undefined) return `有效至 ${validTo}`
  if (daysToExpiry < 0) return `有效至 ${validTo}（已过期 ${Math.abs(daysToExpiry)} 天）`
  return `有效至 ${validTo}（剩余 ${daysToExpiry} 天）`
}

export function evidenceSummary(checks: any[]) {
  const counts = { matched: 0, pending: 0, partial: 0, mismatch: 0, missing: 0, expiring: 0, expired: 0, total: checks.length }
  for (const check of checks) {
    if (check.status === '已匹配') counts.matched += 1
    if (check.status === '待核实') counts.pending += 1
    if (check.status === '部分匹配') counts.partial += 1
    if (check.status === '不匹配') counts.mismatch += 1
    if (check.status === '缺件') counts.missing += 1
    if (check.expired) counts.expired += 1
    else if (check.expiring_soon) counts.expiring += 1
  }
  return counts
}

export function formatValue(key: string, value: any): string {
  if (value === null || value === undefined || value === '') return '—'
  if (key === 'product_preference' && typeof value === 'object' && !Array.isArray(value)) {
    const parts: string[] = []
    if (value.primary) parts.push('首选 ' + value.primary)
    if (value.backup) parts.push('备选 ' + value.backup)
    return parts.join('　') || '—'
  }
  if (key === 'questions' && Array.isArray(value)) return value.map((item: any) => (item.number ? `${item.number}. ` : '') + item.text).join('\n')
  if (Array.isArray(value)) {
    if (key === 'monthly_tons' && value.length === 2) return `${value[0]}–${value[1]} 吨`
    return value.join('、')
  }
  if (typeof value === 'boolean') return value ? '是' : '否'
  if (key === 'first_order_tons' || key === 'annual_tons') return `${value} 吨`
  if (key === 'containers') return `${value} FCL`
  if (typeof value === 'object') return JSON.stringify(value)
  return String(value)
}

export function parseInput(key: string, text: string): any {
  const value = text.trim()
  if (key === 'products') return value.split(/[、,，\s]+/).filter(Boolean)
  if (key === 'certification_and_documents') return value.split(/[、,，]+/).map((part) => part.trim()).filter(Boolean)
  if (key === 'product_preference') {
    const primary = value.match(/首选\s*(WT\d{3})/)?.[1]
    const backup = value.match(/备选\s*(WT\d{3})/)?.[1]
    if (!primary && !backup) return null
    const result: Record<string, string> = {}
    if (primary) result.primary = primary
    if (backup) result.backup = backup
    return result
  }
  if (key === 'monthly_tons') {
    const parts = value.split(/[-–至~]+/).map((part) => part.trim()).filter(Boolean)
    return parts.length > 1 ? parts : value
  }
  if (key === 'containers') return Number(value)
  if (key === 'certification_hard' || key === 'alternative_accepted') return value === '是'
  return value
}

export function toInput(key: string, value: any): string {
  if (value === null || value === undefined) return ''
  if (key === 'product_preference' && typeof value === 'object' && !Array.isArray(value)) {
    return [value.primary ? `首选 ${value.primary}` : '', value.backup ? `备选 ${value.backup}` : ''].filter(Boolean).join(' ')
  }
  if (Array.isArray(value)) return value.join(key === 'monthly_tons' && value.length === 2 ? '-' : '、')
  if (typeof value === 'boolean') return value ? '是' : '否'
  if (typeof value === 'object') return ''
  return String(value)
}

export function formatDate(value?: string | null, withTime = true): string {
  if (!value) return '—'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return String(value)
  return date.toLocaleString('zh-CN', withTime ? { year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit' } : { year: 'numeric', month: '2-digit', day: '2-digit' })
}

export function formatMoney(value?: string | number | null): string {
  if (value === null || value === undefined || value === '') return '—'
  const number = Number(value)
  return Number.isNaN(number) ? String(value) : number.toLocaleString('zh-CN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
}

export function formatNumber(value?: string | number | null, digits = 4): string {
  if (value === null || value === undefined || value === '') return '—'
  const number = Number(value)
  return Number.isNaN(number) ? String(value) : number.toLocaleString('zh-CN', { minimumFractionDigits: 0, maximumFractionDigits: digits })
}
