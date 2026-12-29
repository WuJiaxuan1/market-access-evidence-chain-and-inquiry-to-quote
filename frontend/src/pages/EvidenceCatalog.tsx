import { useEffect, useMemo, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Eye, ShieldCheck, X } from 'lucide-react'
import { api, message, post } from '../api'
import { useSession } from '../App'
import { formatNumber } from '../format'

const KIND_LABELS: Record<string, string> = {
  'GRS / RCS': '范围证书',
  'ISCC PLUS': 'ISCC PLUS',
  'OEKO-TEX ECO PASSPORT': '生态护照',
  LCA: '生命周期评价',
  ISO: '管理体系',
  TDS: '技术资料',
}

function validityTag(item: any) {
  if (!item.valid_to) return <span className="tag">有效期未注明</span>
  const days = Math.round((new Date(item.valid_to).getTime() - Date.now()) / 86400000)
  if (days < 0) return <span className="tag danger">已过期 {item.valid_to}</span>
  if (days <= 180) return <span className="tag warn">{days} 天后到期</span>
  return <span className="tag ok">有效至 {item.valid_to}</span>
}

export default function EvidenceCatalog() {
  const cache = useQueryClient()
  const { data: session } = useSession()
  const canReview = session?.role === 'manager'
  const [productCode, setProductCode] = useState('')
  const [preview, setPreview] = useState<any>(null)
  const [page, setPage] = useState(1)
  const [review, setReview] = useState<{ id: number; title: string; conclusion: string } | null>(null)
  const [notice, setNotice] = useState('')
  const products = useQuery<any[]>({ queryKey: ['products'], queryFn: () => api('products/') })
  const evidence = useQuery<any[]>({ queryKey: ['evidence'], queryFn: () => api('evidence/') })
  const specifications = useQuery<any>({ queryKey: ['specifications', productCode], queryFn: () => api(`products/${productCode}/specifications/`) })
  const priceHistory = useQuery<any>({ queryKey: ['price_history', productCode], queryFn: () => api(`products/${productCode}/price_history/`) })
  const rows = useMemo(() => (evidence.data || []).filter((item) => !item.product_codes.length || item.product_codes.includes(productCode)), [evidence.data, productCode])
  const open = useMutation({
    mutationFn: ({ id, page: nextPage }: { id: number; page: number }) => api(`evidence/${id}/preview/?page=${nextPage}`),
    onSuccess: setPreview,
    onError: (problem: unknown) => setNotice(message(problem)),
  })
  const markReviewed = useMutation({
    mutationFn: () => post(`evidence/${review?.id}/mark_reviewed/`, { conclusion: review?.conclusion }),
    onSuccess: () => {
      setReview(null)
      setNotice('核验结论已登记')
      cache.invalidateQueries({ queryKey: ['evidence'] })
    },
    onError: (problem: unknown) => setNotice(message(problem)),
  })
  const specRows: any[] = specifications.data?.rows || []
  useEffect(() => {
    const codes = (products.data || []).map((item: any) => item.code).filter(Boolean)
    if (codes.length && !codes.includes(productCode)) setProductCode(codes[0])
  }, [products.data])
  const show = (id: number, nextPage = 1) => {
    setPage(nextPage)
    open.mutate({ id, page: nextPage })
  }
  return (
    <>
      <div className="page-heading"><h1>产品规格</h1></div>
      {notice && <div className="notice-banner">{notice}<button className="icon-button" aria-label="关闭提示" onClick={() => setNotice('')}><X size={16} /></button></div>}
      <div className="tab-row">
        {(products.data || []).map((product) => (
          <button key={product.code} className={productCode === product.code ? 'tab active' : 'tab'} onClick={() => setProductCode(product.code)}>
            <strong>{product.code}</strong><span>{product.name}</span>
          </button>
        ))}
      </div>
      <section className="panel">
        <div className="panel-heading"><h2>技术指标</h2><span className="panel-meta">{specRows.length} 项</span></div>
        {specifications.isLoading && <div className="loading-row">正在载入…</div>}
        {specRows.length > 0 && (
          <div className="table-wrap">
            <table>
              <thead><tr><th>项目</th><th>单位</th><th>产品指标</th><th>检测方法</th><th>中英对照</th><th>原页</th></tr></thead>
              <tbody>
                {specRows.map((row, index) => (
                  <tr key={index}>
                    <td><strong>{row.item}</strong>{row.item_en && row.item_en !== row.item && <small>{row.item_en}</small>}</td>
                    <td>{row.unit || '—'}{row.unit_en && <small>英文：{row.unit_en}</small>}</td>
                    <td>{row.standard}{row.standard_en && <small>英文：{row.standard_en}</small>}</td>
                    <td>{row.test_method}{row.test_method_en && <small>英文：{row.test_method_en}</small>}</td>
                    <td><span className={row.status === '一致' ? 'tag ok' : row.status === '差异' ? 'tag danger' : 'tag warn'}>{row.status_label}</span></td>
                    <td>
                      <div className="row-actions">
                        {row.evidence_id_zh && <button className="text-link" onClick={() => show(row.evidence_id_zh, row.page)}><Eye size={15} />中文第 {row.page} 页</button>}
                        {row.evidence_id_en && <button className="text-link" onClick={() => show(row.evidence_id_en, row.page)}><Eye size={15} />英文第 {row.page} 页</button>}
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        {!specifications.isLoading && specRows.length === 0 && <div className="empty-state">该产品暂无技术资料</div>}
      </section>
      <section className="panel">
        <div className="panel-heading"><h2>证书与报告</h2><span className="panel-meta">{rows.length} 份</span></div>
        {evidence.isLoading && <div className="loading-row">正在载入…</div>}
        {rows.length > 0 && (
          <div className="table-wrap">
            <table>
              <thead><tr><th>资料</th><th>编号</th><th>厂址</th><th>有效期</th><th>核验</th><th>原页</th></tr></thead>
              <tbody>
                {rows.map((item) => (
                  <tr key={item.id}>
                    <td><strong>{item.title}</strong><small>{KIND_LABELS[item.kind] || item.kind}</small></td>
                    <td>{item.document_number || '无编号'}</td>
                    <td>{item.site || '待核实'}</td>
                    <td>{validityTag(item)}</td>
                    <td>{item.reviewed ? <span className="tag ok">已核验</span> : <span className="tag warn">待核验</span>}</td>
                    <td>
                      <div className="row-actions">
                        <button className="text-link" onClick={() => show(item.id)}><Eye size={15} />查看</button>
                        {canReview && <button className="text-link" onClick={() => setReview({ id: item.id, title: item.title, conclusion: item.review_conclusion || '' })}><ShieldCheck size={15} />{item.reviewed ? '更新' : '核验'}</button>}
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        {!evidence.isLoading && rows.length === 0 && <div className="empty-state">该产品暂无登记资料</div>}
      </section>
      <section className="panel">
        <div className="panel-heading"><h2>历史成交价</h2><span className="panel-meta">{(priceHistory.data?.orders || []).length} 笔</span></div>
        {priceHistory.isLoading && <div className="loading-row">正在载入…</div>}
        {priceHistory.data?.orders?.length > 0 && (
          <div className="table-wrap">
            <table>
              <thead><tr><th>订单编号</th><th>日期</th><th>客户</th><th>月采购量</th><th>成交价</th><th>条款</th><th>可比性</th><th>出处</th></tr></thead>
              <tbody>
                {priceHistory.data.orders.map((order: any) => (
                  <tr key={order.order_number + order.product_code}>
                    <td className="nowrap">{order.order_number}</td>
                    <td className="nowrap">{order.ordered_at || '—'}</td>
                    <td>{order.customer || '—'}</td>
                    <td className="nowrap">{order.monthly_tons ? `${formatNumber(order.monthly_tons, 2)} 吨` : '—'}</td>
                    <td className="nowrap">{order.unit_price_cny_kg === null ? '成交价未记录' : `${formatNumber(order.unit_price_cny_kg)} 元/千克`}</td>
                    <td className="nowrap">{order.trade_term || '—'}</td>
                    <td>{order.comparable ? <span className="tag ok">可比</span> : <span className="tag warn" title={order.excluded_reason}>{order.excluded_reason || '仅作原值对照'}</span>}</td>
                    <td className="nowrap">{order.source}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        {!priceHistory.isLoading && !priceHistory.data?.orders?.length && <div className="empty-state">该产品暂无历史成交记录</div>}
        {priceHistory.data?.stats?.count > 0 && (
          <div className="hint">可比样本 {priceHistory.data.stats.count} 笔，中位数 {formatNumber(priceHistory.data.stats.median_cny_kg)} 元/千克，范围 {formatNumber(priceHistory.data.stats.min_cny_kg)}–{formatNumber(priceHistory.data.stats.max_cny_kg)} 元/千克。历史成交不能证明客户最高承受价，正式报价以受控价表试算并经经理批准为准。</div>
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
              <button className="button secondary small" disabled={page <= 1} onClick={() => show(preview.id, Math.max(page - 1, 1))}>上一页</button>
              <span>第 {preview.first_page}–{preview.last_page} 页</span>
              <button className="button secondary small" disabled={preview.last_page >= preview.page_count} onClick={() => show(preview.id, page + 1)}>下一页</button>
            </div>
            {preview.pages?.map((image: string, index: number) => <img className="scan-page" key={index} src={image} alt={`第 ${preview.first_page + index} 页`} />)}
          </section>
        </div>
      )}
      {review && (
        <div className="overlay" onClick={() => setReview(null)}>
          <section className="dialog narrow" onClick={(event) => event.stopPropagation()}>
            <div className="panel-heading"><h2>核验登记 · {review.title}</h2></div>
            <label className="field-label">核验结论与依据
              <textarea value={review.conclusion} onChange={(event) => setReview({ ...review, conclusion: event.target.value })} placeholder="记录查看的范围、厂址、有效期或适用限制" />
            </label>
            <div className="button-row">
              <button className="button primary" disabled={review.conclusion.trim().length < 8 || markReviewed.isPending} onClick={() => markReviewed.mutate()}>保存结论</button>
              <button className="button secondary" onClick={() => setReview(null)}>取消</button>
            </div>
          </section>
        </div>
      )}
    </>
  )
}
