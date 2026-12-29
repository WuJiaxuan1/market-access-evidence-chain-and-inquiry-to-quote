import { useMemo, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ArrowLeft, Check, CircleAlert, X } from 'lucide-react'
import { api, message, post } from '../api'
import { specFieldLabels } from '../format'

const COMPARED_FIELDS = ['item', 'unit', 'standard', 'test_method']

const DIFF_KIND_LABELS: Record<string, string> = {
  mismatch: '内容不一致',
  missing_zh: '仅有中文',
  missing_en: '仅有英文',
  missing: '单边缺失',
  unit: '单位表述不同',
  method: '检测方法不同',
  standard: '指标不一致',
  item: '项目名称不一致',
}

function statusClass(status?: string) {
  if (status === '一致') return 'tag ok'
  if (status === '差异') return 'tag danger'
  return 'tag warn'
}

function splitPages(data: any) {
  const raw: string[] = Array.isArray(data?.pages) ? data.pages : []
  const explicitZh: string[] | null = Array.isArray(data?.pages_zh) ? data.pages_zh : null
  const explicitEn: string[] | null = Array.isArray(data?.pages_en) ? data.pages_en : null
  if (explicitZh || explicitEn) {
    return { zh: explicitZh || [], en: explicitEn || [] }
  }
  if (raw.length <= 1) return { zh: raw, en: [] }
  const middle = Math.ceil(raw.length / 2)
  return { zh: raw.slice(0, middle), en: raw.slice(middle) }
}

export default function SpecificationDetail() {
  const { code = '', specId = '' } = useParams()
  const cache = useQueryClient()
  const [notice, setNotice] = useState('')
  const [error, setError] = useState('')
  const detail = useQuery<any>({
    queryKey: ['specification', code, specId],
    queryFn: () => api(`products/${code}/specifications/${specId}/`),
    enabled: Boolean(code && specId),
  })
  const align = useMutation({
    mutationFn: ({ fields, source }: { fields: string[]; source: 'en' | 'zh' }) =>
      post(`products/${code}/specifications/${specId}/align/`, { fields, source }),
    onSuccess: async (result: any) => {
      setError('')
      await Promise.all([
        cache.invalidateQueries({ queryKey: ['specification', code, specId] }),
        cache.invalidateQueries({ queryKey: ['specifications', code] }),
      ])
      const aligned = result?.status === '一致' || result?.status_label === '中英一致'
      setNotice(aligned ? '已按所选内容更新，中英文现已一致' : '已更新，仍有差异需要继续处理')
    },
    onError: (problem: unknown) => {
      setNotice('')
      setError(message(problem))
    },
  })

  const data = detail.data
  const zh = data?.zh || {}
  const en = data?.en || {}
  const diffs: any[] = Array.isArray(data?.diffs) ? data.diffs : []
  const diffKeys = useMemo(() => new Set(diffs.map((item) => item.field)), [diffs])
  const pages = useMemo(() => splitPages(data), [data])

  if (detail.isLoading) return <div className="loading-row">正在载入中英文对照…</div>
  if (detail.error || !data) return <div className="error-banner">无法载入该条技术指标的中英文对照。</div>

  const title = zh.item || en.item || '技术指标'
  const status = data.status || ''
  const statusLabel = data.status_label || '待核对'
  const alignFields = (fields: string[], source: 'en' | 'zh') => align.mutate({ fields, source })
  const allDiffFields = diffs.map((item) => item.field).filter(Boolean)

  return (
    <>
      <div className="page-heading">
        <div>
          <div className="back-link">
            <Link to="/products"><ArrowLeft size={15} />返回 资质和历史成交价</Link>
          </div>
          <h1>
            {title}
            <span className="code-chip">{data.product_code || code}</span>
          </h1>
          {en.item && en.item !== zh.item && <p>{en.item}</p>}
        </div>
        <div className="heading-actions">
          <span className={statusClass(status)}>{statusLabel}</span>
        </div>
      </div>

      {notice && (
        <div className="notice-banner">
          <span>{notice}</span>
          <button className="icon-button" aria-label="关闭提示" onClick={() => setNotice('')}><X size={16} /></button>
        </div>
      )}
      {error && <div className="error-banner">{error}</div>}

      <section className="panel">
        <div className="panel-heading">
          <h2>中英文逐项对照</h2>
          <span className="panel-meta">{diffs.length} 处差异</span>
        </div>
        <div className="table-wrap">
          <table className="diff-table">
            <colgroup>
              <col className="col-field" />
              <col className="col-zh" />
              <col className="col-en" />
              <col className="col-actions" />
            </colgroup>
            <thead>
              <tr>
                <th>字段</th>
                <th>中文原件</th>
                <th>英文原件</th>
                <th>处理方式</th>
              </tr>
            </thead>
            <tbody>
              {COMPARED_FIELDS.map((field) => {
                const differing = diffKeys.has(field)
                const zhValue = zh[field] || ''
                const enValue = en[field] || ''
                return (
                  <tr key={field} className={differing ? 'diff-row' : ''}>
                    <td>
                      <div className="diff-field">
                        <strong>{specFieldLabels[field] || field}</strong>
                        {differing && <span className="tag danger">不一致</span>}
                      </div>
                    </td>
                    <td className={differing ? 'diff-cell' : ''} title={zhValue}>{zhValue || '—'}</td>
                    <td className={differing ? 'diff-cell' : ''} title={enValue}>{enValue || '—'}</td>
                    <td>
                      {differing && (
                        <div className="diff-actions">
                          <button
                            className="button small secondary"
                            disabled={align.isPending}
                            onClick={() => alignFields([field], 'en')}
                          >
                            以英文为准
                          </button>
                          <button
                            className="button small secondary"
                            disabled={align.isPending}
                            onClick={() => alignFields([field], 'zh')}
                          >
                            以中文为准
                          </button>
                        </div>
                      )}
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
      </section>

      <section className="panel">
        <div className="panel-heading">
          <h2>具体问题与修改建议</h2>
          <div className="heading-actions">
            <span className="panel-meta">{diffs.length} 处差异</span>
            {allDiffFields.length > 0 && (
              <button
                className="button small primary"
                disabled={align.isPending}
                onClick={() => alignFields(allDiffFields, 'en')}
              >
                <Check size={15} />全部以英文为准
              </button>
            )}
          </div>
        </div>
        {diffs.length === 0 ? (
          <div className="empty-state with-icon">
            <Check size={18} /> 中英文内容一致，无需修改。
          </div>
        ) : (
          <ul className="diff-list">
            {diffs.map((diff, index) => (
              <li className="diff-item" key={`${diff.field}-${index}`}>
                <div className="diff-item-head">
                  <span className="tag danger">{diff.label || specFieldLabels[diff.field] || diff.field}</span>
                  {diff.kind && DIFF_KIND_LABELS[diff.kind] && <span className="panel-meta">{DIFF_KIND_LABELS[diff.kind]}</span>}
                </div>
                <p>{diff.note || '该字段的中英文内容不一致，请按原件核对后统一。'}</p>
                {diff.suggestion && (
                  <p className="diff-suggestion"><CircleAlert size={15} /><span>{diff.suggestion}</span></p>
                )}
              </li>
            ))}
          </ul>
        )}
      </section>

      <section className="panel">
        <div className="panel-heading">
          <h2>原件对照</h2>
          <span className="panel-meta">
            中文第 {zh.page ?? data.page ?? '—'} 页 · 英文第 {en.page ?? data.page ?? '—'} 页
          </span>
        </div>
        <div className="source-grid">
          <div className="source-col">
            <h3>中文原件{zh.evidence_title ? ` · ${zh.evidence_title}` : ''}</h3>
            <div className="source-pages">
              {pages.zh.length > 0
                ? pages.zh.map((src, index) => <img key={index} src={src} alt={`中文原件 第 ${index + 1} 张`} />)
                : <div className="empty-state">该条目没有中文原件。</div>}
            </div>
          </div>
          <div className="source-col">
            <h3>英文原件{en.evidence_title ? ` · ${en.evidence_title}` : ''}</h3>
            <div className="source-pages">
              {pages.en.length > 0
                ? pages.en.map((src, index) => <img key={index} src={src} alt={`英文原件 第 ${index + 1} 张`} />)
                : <div className="empty-state">该条目没有英文原件。</div>}
            </div>
          </div>
        </div>
      </section>
    </>
  )
}
