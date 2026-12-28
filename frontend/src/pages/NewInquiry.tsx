import { useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { Plus } from 'lucide-react'
import { api, message, post } from '../api'

export default function NewInquiry() {
  const navigate = useNavigate()
  const cache = useQueryClient()
  const [body, setBody] = useState('')
  const [subject, setSubject] = useState('')
  const [receivedAt, setReceivedAt] = useState('')
  const create = useMutation({
    mutationFn: async () => {
      const inquiry = await post<any>('inquiries/', { customer_name: '待确认客户', subject })
      if (body.trim()) {
        await post(`inquiries/${inquiry.id}/messages/`, { body, subject, received_at: receivedAt ? new Date(receivedAt).toISOString() : undefined })
      }
      return inquiry
    },
    onSuccess: async (inquiry: any) => {
      await cache.invalidateQueries()
      navigate('/inquiries/' + inquiry.id)
    },
  })
  return (
    <>
      <div className="page-heading">
        <div>
          <div className="back-link"><Link to="/inquiries">询盘与报价</Link><span>/</span>新建</div>
          <h1>新建询盘</h1>
        </div>
        <button className="button primary" onClick={() => create.mutate()} disabled={!body.trim() || create.isPending}><Plus size={18} />创建询盘</button>
      </div>
      <section className="panel form-panel">
        <label className="field-label">邮件主题<input value={subject} onChange={(event) => setSubject(event.target.value)} placeholder="可留空，保存后补充" /></label>
        <label className="field-label">收到时间<input type="datetime-local" value={receivedAt} onChange={(event) => setReceivedAt(event.target.value)} /></label>
        <label className="field-label">邮件正文<textarea className="mail-paste" value={body} onChange={(event) => setBody(event.target.value)} placeholder="粘贴客户邮件正文，保留原始换行" /></label>
        {create.error && <div className="error-banner">{message(create.error)}</div>}
      </section>
    </>
  )
}
