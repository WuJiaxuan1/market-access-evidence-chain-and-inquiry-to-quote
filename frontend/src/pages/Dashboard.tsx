import { Link, useNavigate } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import { ArrowUpRight, Plus, ShieldAlert } from 'lucide-react'
import { api } from '../api'
import { formatDate, quoteStatusLabels } from '../format'

export default function Dashboard() {
  const navigate = useNavigate()
  const { data, isLoading, error } = useQuery<any>({ queryKey: ['dashboard'], queryFn: () => api('dashboard/') })
  const knowledge = useQuery<any[]>({ queryKey: ['knowledge'], queryFn: () => api('knowledge/') })
  const rows: any[] = data?.urgent || []
  const waiting = rows.filter((row) => row.open_messages > 0)
  const overdue = rows.filter((row) => row.late)
  const pending = rows.filter((row) => row.pending_approval > 0)
  const reviewTarget = (rows.find((row) => row.open_checks > 0) || rows[0])?.id
  const boundary = (knowledge.data || []).find((entry: any) => entry.slug === 'grs-rcs-scope')
  return (
    <>
      <div className="page-heading">
        <h1>工作台</h1>
        <Link className="button primary" to="/inquiries/new">
          <Plus size={18} />新建询盘
        </Link>
      </div>
      <div className="summary-row">
        <button className="summary-item clickable" onClick={() => navigate('/inquiries')}><span>待回复</span><strong>{waiting.length}</strong></button>
        <button className="summary-item clickable" onClick={() => navigate(overdue.length ? '/inquiries/' + overdue[0].id : '/inquiries')}><span>已超过期限</span><strong>{overdue.length}</strong></button>
        <button className="summary-item clickable" onClick={() => navigate(reviewTarget ? '/inquiries/' + reviewTarget : '/inquiries')}><span>待复核事项</span><strong>{data?.review_count ?? '—'}</strong></button>
        <button className="summary-item clickable" onClick={() => navigate('/products')}><span>180 天内到期证书</span><strong>{data?.expiring_evidence?.length ?? '—'}</strong></button>
      </div>
      <section className="panel">
        <div className="panel-heading">
          <h2>待处理事项</h2>
          <Link className="text-link" to="/inquiries">全部询盘<ArrowUpRight size={16} /></Link>
        </div>
        {isLoading && <div className="loading-row">正在载入…</div>}
        {error && <div className="error-banner">无法连接业务服务</div>}
        {!isLoading && !error && rows.length > 0 && (
          <div className="table-wrap">
            <table>
              <thead>
                <tr><th>询盘编号</th><th>客户 / 询盘</th><th>产品</th><th>待回复</th><th>响应期限</th><th>报价</th><th>负责人</th><th /></tr>
              </thead>
              <tbody>
                {rows.map((row) => (
                  <tr key={row.id} onClick={() => navigate('/inquiries/' + row.id)}>
                    <td className="nowrap"><span className="code-chip">{row.reference || '待编号'}</span></td>
                    <td><strong>{row.customer_name}</strong><small>{row.subject || '新询盘'}</small></td>
                    <td>{(row.products || []).join('、') || '待识别'}</td>
                    <td>{row.open_messages ? `${row.open_messages} 封` : '—'}</td>
                    <td>{row.due_at ? formatDate(row.due_at) : '时间待确认'}</td>
                    <td>
                      {row.pending_approval > 0 ? `待审批 ${row.pending_approval} 个版本` : row.latest_quote_status ? quoteStatusLabels[row.latest_quote_status] || row.latest_quote_status : '未试算'}
                    </td>
                    <td className="nowrap">{row.owner_name || '待分配'}</td>
                    <td><ArrowUpRight size={18} className="row-arrow" /></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        {!isLoading && !error && rows.length === 0 && <div className="empty-state">当前没有待处理询盘</div>}
      </section>
      {pending.length > 0 && (
        <section className="panel">
          <div className="panel-heading"><h2>待审批报价</h2></div>
          <div className="table-wrap">
            <table>
              <thead><tr><th>客户</th><th>待审版本</th><th /></tr></thead>
              <tbody>
                {pending.map((row) => (
                  <tr key={row.id} onClick={() => navigate('/inquiries/' + row.id)}>
                    <td><strong>{row.customer_name}</strong><small>{row.subject}</small></td>
                    <td>{row.pending_approval} 个版本</td>
                    <td><ArrowUpRight size={18} className="row-arrow" /></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}
      {boundary && (
        <section className="panel boundary-panel">
          <div className="panel-heading"><h2>准入边界</h2><span className="panel-meta">{boundary.owner_role}</span></div>
          <div className="boundary-body">
            <ShieldAlert size={20} />
            <p>{boundary.body}</p>
          </div>
        </section>
      )}
      <section className="panel">
        <div className="panel-heading">
          <h2>证书有效期</h2>
          <Link className="text-link" to="/products">产品与证据<ArrowUpRight size={16} /></Link>
        </div>
        {(data?.expiring_evidence || []).map((item: any) => (
          <button className="evidence-line clickable" key={item.id} onClick={() => navigate('/products')}>
            <div><strong>{item.title}</strong><small>{item.document_number || item.kind}</small></div>
            <span>{item.valid_to}</span>
          </button>
        ))}
        {!data?.expiring_evidence?.length && !isLoading && <div className="empty-state">180 天内没有到期证书</div>}
      </section>
    </>
  )
}
