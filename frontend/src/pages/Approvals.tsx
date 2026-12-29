import { Link } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import { api } from '../api'
import { formatDate, formatMoney, formatNumber } from '../format'

export default function Approvals() {
  const { data, isLoading } = useQuery<any[]>({ queryKey: ['approval-inquiries'], queryFn: () => api('inquiries/') })
  const rows = (data || []).flatMap((inquiry) => (inquiry.quotes || []).filter((quote: any) => quote.status === 'pending').map((quote: any) => ({ inquiry, quote })))
  return (
    <>
      <div className="page-heading"><h1>待审报价</h1></div>
      <section className="panel">
        {isLoading && <div className="loading-row">正在载入…</div>}
        {!isLoading && rows.length > 0 && (
          <div className="table-wrap">
            <table>
              <thead><tr><th>客户</th><th>报价编号</th><th>产品</th><th>首批数量</th><th>单价</th><th>总价</th><th>有效至</th><th>待确认事项</th></tr></thead>
              <tbody>
                {rows.map(({ inquiry, quote }) => (
                  <tr key={quote.id}>
                    <td><Link className="table-link" to={'/inquiries/' + inquiry.id}><strong>{inquiry.customer_name}</strong><small>{inquiry.subject}</small></Link></td>
                    <td>{quote.quote_number}</td>
                    <td>{quote.result?.product_code}</td>
                    <td>{quote.inputs?.first_order_tons} 吨</td>
                    <td>{quote.result?.unit_cny_kg ? `${formatNumber(quote.result.unit_cny_kg)} 元/千克` : '未定价'}</td>
                    <td>{quote.result?.amount_cny ? `${formatMoney(quote.result.amount_cny)} 元` : '—'}</td>
                    <td>{quote.valid_until || '待确认'}</td>
                    <td>{quote.blockers?.length ? `${quote.blockers.length} 项` : '无'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        {!isLoading && rows.length === 0 && <div className="empty-state">当前没有待审批报价</div>}
      </section>
    </>
  )
}
