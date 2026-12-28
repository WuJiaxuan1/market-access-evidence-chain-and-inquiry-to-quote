import { useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import { Plus, Search } from 'lucide-react'
import { api } from '../api'
import { formatDate, quoteStatusLabels } from '../format'

export default function Inquiries() {
  const navigate = useNavigate()
  const [query, setQuery] = useState('')
  const [status, setStatus] = useState('')
  const { data, isLoading } = useQuery<any[]>({ queryKey: ['inquiries', query, status], queryFn: () => api(`inquiries/?q=${encodeURIComponent(query)}&status=${status}`) })
  const rows = data || []
  return (
    <>
      <div className="page-heading">
        <h1>询盘与报价</h1>
        <Link className="button primary" to="/inquiries/new"><Plus size={18} />新建询盘</Link>
      </div>
      <section className="panel">
        <div className="filter-bar">
          <div className="search-field">
            <Search size={18} />
            <input value={query} onChange={(event) => setQuery(event.target.value)} placeholder="搜索客户、编号、主题或产品" />
          </div>
          <select value={status} onChange={(event) => setStatus(event.target.value)} aria-label="报价状态">
            <option value="">全部状态</option>
            <option value="pending">有待审报价</option>
            <option value="approved">有已批准报价</option>
            <option value="returned">有退回报价</option>
          </select>
          <span className="filter-spacer" />
          <span className="result-count">{rows.length} 条询盘</span>
        </div>
        {isLoading && <div className="loading-row">正在载入…</div>}
        {!isLoading && rows.length > 0 && (
          <div className="table-wrap">
            <table>
              <thead><tr><th>询盘编号</th><th>客户 / 主题</th><th>产品</th><th>准入核验</th><th>报价</th><th>负责人</th><th>响应期限</th><th>最近更新</th></tr></thead>
              <tbody>
                {rows.map((row) => {
                  const checks: any[] = row.checks || []
                  const open = checks.filter((item) => item.status !== '已匹配')
                  const quotes: any[] = row.quotes || []
                  const latest = quotes[quotes.length - 1]
                  return (
                    <tr key={row.id} onClick={() => navigate('/inquiries/' + row.id)}>
                      <td className="nowrap"><span className="code-chip">{row.reference || '待编号'}</span></td>
                      <td><strong>{row.customer_name}</strong><small>{row.subject || '产品需求待整理'}</small></td>
                      <td>{(row.requirements?.products?.value || []).join('、') || '待识别'}</td>
                      <td>{checks.length === 0 ? '未核验' : open.length === 0 ? `${checks.length} 项已匹配` : `${open.length} 项待确认`}</td>
                      <td>{latest ? `第 ${latest.revision} 版 · ${quoteStatusLabels[latest.status] || latest.status}` : '未试算'}</td>
                      <td className="nowrap">{row.owner_name || '待分配'}</td>
                      <td>{row.due_at ? formatDate(row.due_at) : '时间待确认'}</td>
                      <td>{formatDate(row.updated_at)}</td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        )}
        {!isLoading && rows.length === 0 && <div className="empty-state">没有匹配的询盘</div>}
      </section>
    </>
  )
}
