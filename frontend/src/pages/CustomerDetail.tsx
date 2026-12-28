import { Link, useParams } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import { api } from '../api'
import { formatDate, formatNumber, quoteStatusLabels } from '../format'

export default function CustomerDetail() {
  const { id = '' } = useParams()
  const { data, isLoading, error } = useQuery<any>({ queryKey: ['customer', id], queryFn: () => api(`customers/${id}/profile/`) })
  if (isLoading) return <div className="loading-row">正在载入客户档案…</div>
  if (error || !data) return <div className="error-banner">无法载入客户档案</div>
  const customer = data.customer
  const inquiries: any[] = data.inquiries || []
  const orders: any[] = customer.orders || []
  const attributes = [
    { label: '行业', value: customer.industry || '待核实' },
    { label: '市场', value: customer.market || '待核实' },
    { label: '联系人', value: (customer.contacts || []).map((contact: any) => contact.name).join('、') || '待补充' },
    { label: '订单', value: `${orders.length} 笔` },
  ]
  return (
    <>
      <div className="page-heading">
        <div>
          <div className="back-link"><Link to="/customers">客户与订单</Link><span>/</span>{customer.name}</div>
          <h1>{customer.name}</h1>
        </div>
      </div>
      <div className="attribute-row">
        {attributes.map((item) => (
          <span className="attribute-tag" key={item.label}>
            <span className="attribute-label">{item.label}</span>
            {item.value}
          </span>
        ))}
      </div>
      <section className="panel">
        <div className="panel-heading"><h2>历史询盘与报价</h2><span className="panel-meta">{inquiries.length} 条</span></div>
        {inquiries.length > 0 && (
          <div className="table-wrap">
            <table>
              <thead><tr><th>主题</th><th>产品</th><th>报价</th><th>最近更新</th></tr></thead>
              <tbody>
                {inquiries.map((inquiry) => (
                  <tr key={inquiry.id}>
                    <td><Link className="table-link" to={'/inquiries/' + inquiry.id}><strong>{inquiry.subject || '产品需求待整理'}</strong></Link></td>
                    <td>{(inquiry.products || []).join('、') || '待识别'}</td>
                    <td>{inquiry.latest_quote ? `${inquiry.latest_quote.quote_number} · ${quoteStatusLabels[inquiry.latest_quote.status] || inquiry.latest_quote.status}` : '未试算'}</td>
                    <td>{formatDate(inquiry.updated_at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        {inquiries.length === 0 && <div className="empty-state">该客户还没有询盘记录</div>}
      </section>
      <section className="panel">
        <div className="panel-heading"><h2>订单与成交价</h2><span className="panel-meta">{orders.length} 笔</span></div>
        {orders.length > 0 && (
          <div className="table-wrap">
            <table>
              <thead><tr><th>订单编号</th><th>日期</th><th>产品</th><th>月采购量</th><th>成交价</th><th>条款</th><th>目的港</th><th>账期</th><th>认证要求</th></tr></thead>
              <tbody>
                {orders.flatMap((order) => order.lines.map((line: any) => (
                  <tr key={order.number + line.product_code}>
                    <td className="nowrap">{order.number}</td>
                    <td className="nowrap">{order.ordered_at || '—'}</td>
                    <td className="nowrap">{line.product_code}</td>
                    <td className="nowrap">{order.monthly_tons ? `${formatNumber(order.monthly_tons, 2)} 吨` : '—'}</td>
                    <td className="nowrap">{line.unit_price_cny_kg === null ? '成交价未记录' : `${formatNumber(line.unit_price_cny_kg)} 元/千克`}</td>
                    <td className="nowrap">{order.trade_term || '—'}</td>
                    <td className="nowrap">{order.destination_port || '—'}</td>
                    <td className="nowrap">{order.payment_terms || '—'}</td>
                    <td>{(line.certification_requirements || []).join('、') || '—'}</td>
                  </tr>
                )))}
              </tbody>
            </table>
          </div>
        )}
        {orders.length === 0 && <div className="empty-state">该客户没有订单记录</div>}
      </section>
    </>
  )
}
