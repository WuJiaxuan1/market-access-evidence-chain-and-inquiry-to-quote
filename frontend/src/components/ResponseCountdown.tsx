import { useEffect, useState } from 'react'
import { Clock3 } from 'lucide-react'

function remaining(dueAt?: string | null) {
  if (!dueAt) return null
  const diff = new Date(dueAt).getTime() - Date.now()
  return diff
}

export default function ResponseCountdown({ dueAt, receivedAt }: { dueAt?: string | null; receivedAt?: string | null }) {
  const [, setTick] = useState(0)
  useEffect(() => {
    const timer = window.setInterval(() => setTick((value) => value + 1), 1000)
    return () => window.clearInterval(timer)
  }, [])
  if (!dueAt) {
    return <span className="countdown muted">客户邮件收件时间待确认，未开始计算响应期限</span>
  }
  const diff = remaining(dueAt)
  if (diff === null) return null
  const overdue = diff < 0
  const total = Math.abs(diff)
  const hours = Math.floor(total / 3600000)
  const minutes = Math.floor((total % 3600000) / 60000)
  const seconds = Math.floor((total % 60000) / 1000)
  const deadline = new Date(dueAt).toLocaleString('zh-CN', { month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit' })
  const started = receivedAt ? new Date(receivedAt).toLocaleString('zh-CN', { month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit' }) : ''
  return (
    <span className={overdue ? 'countdown overdue' : 'countdown'}>
      <Clock3 size={18} />
      {overdue ? `已超期 ${hours} 小时 ${minutes} 分钟 ${seconds} 秒` : `还剩 ${hours} 小时 ${minutes} 分钟 ${seconds} 秒`}
      <small>
        {started && `${started} 收到 · `}截止 {deadline}
      </small>
    </span>
  )
}
