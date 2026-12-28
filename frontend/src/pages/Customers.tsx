import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import { Search } from 'lucide-react'
import { api } from '../api'

export default function Customers() {
  const navigate = useNavigate()
  const [query, setQuery] = useState('')
  const { data, isLoading } = useQuery<any[]>({ queryKey: ['customers', query], queryFn: () => api('customers/?q=' + encodeURIComponent(query)) })
  const rows = data || []
  return (
    <>
      <div className="page-heading"><h1>客户与订单</h1></div>
      <section className="panel">
        <div className="filter-bar">
          <div className="search-field"><Search size={18} /><input value={query} onChange={(event) => setQuery(event.target.value)} placeholder="搜索客户、行业或市场" /></div>
          <span className="filter-spacer" />
          <span className="result-count">{rows.length} 家客户</span>
        </div>
        {isLoading && <div className="loading-row">正在载入…</div>}
        {!isLoading && rows.length > 0 && (
          <div className="table-wrap">
            <table>
              <thead><tr><th>客户</th><th>联系人</th><th>行业</th><th>市场</th><th>订单</th><th>有成交价</th><th>最近成交</th></tr></thead>
              <tbody>
                {rows.map((customer) => {
                  const orders: any[] = customer.orders || []
                  const priced = orders.reduce((sum, order) => sum + order.lines.filter((line: any) => line.unit_price_cny_kg !== null).length, 0)
                  return (
                    <tr key={customer.id} onClick={() => navigate('/customers/' + customer.id)}>
                      <td><strong>{customer.name}</strong></td>
                      <td>{(customer.contacts || []).map((contact: any) => contact.name).join('、') || '—'}</td>
                      <td>{customer.industry || '待核实'}</td>
                      <td>{customer.market || '—'}</td>
                      <td>{orders.length}</td>
                      <td>{priced}</td>
                      <td>{orders[0]?.ordered_at || '—'}</td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        )}
        {!isLoading && rows.length === 0 && <div className="empty-state">没有匹配的客户</div>}
      </section>
    </>
  )
}
