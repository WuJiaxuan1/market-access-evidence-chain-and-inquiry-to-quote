import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { X } from 'lucide-react'
import { api, download, message, post } from '../api'
import { formatDate, formatNumber } from '../format'
import { useSession } from '../App'

export default function Settings() {
  const { data: session } = useSession()
  const cache = useQueryClient()
  const [notice, setNotice] = useState('')
  const [form, setForm] = useState({ name: '', kind: '运费', provider: '', currency: 'CNY', unit: '元/整票', value: '', scope_term: '', scope_port: '', scope_containers: '', valid_until: '', override_reason: '', includes: '' })
  const ai = useQuery<any>({ queryKey: ['ai-status'], queryFn: () => api('ai/status/') })
  const check = useMutation({ mutationFn: () => post('ai/check/'), onSuccess: (data: any) => setNotice(data.message), onError: (problem: unknown) => setNotice(message(problem)) })
  const versions = useQuery<any[]>({ queryKey: ['price-versions'], queryFn: () => api('prices/versions/') })
  const market = useQuery<any[]>({ queryKey: ['market'], queryFn: () => api('market/') })
  const issues = useQuery<any[]>({ queryKey: ['issues'], queryFn: () => api('issues/') })
  if (session && session.role !== 'manager') {
    return (
      <>
        <div className="page-heading"><h1>系统管理</h1></div>
        <section className="panel"><div className="empty-state">系统管理仅对销售经理开放</div></section>
      </>
    )
  }
  const confirmVersion = useMutation({ mutationFn: (year: number) => post('prices/confirm_version/', { year }), onSuccess: () => { setNotice('价表已确认生效'); cache.invalidateQueries() }, onError: (problem: unknown) => setNotice(message(problem)) })
  const createSnapshot = useMutation({
    mutationFn: () => post('market/', { key: form.name, kind: form.kind, provider: form.provider, currency: form.currency, unit: form.unit, value: form.value, valid_until: form.valid_until ? new Date(form.valid_until).toISOString() : null, scope: { term: form.scope_term, destination_port: form.scope_port, containers: form.scope_containers }, includes: form.includes.split(/[、,，]/).map((item) => item.trim()).filter(Boolean), override_reason: form.override_reason }),
    onSuccess: () => { setNotice('市场数据已录入'); cache.invalidateQueries({ queryKey: ['market'] }) },
    onError: (problem: unknown) => setNotice(message(problem)),
  })
  return (
    <>
      <div className="page-heading"><h1>系统管理</h1></div>
      {notice && <div className="notice-banner">{notice}<button className="icon-button" aria-label="关闭提示" onClick={() => setNotice('')}><X size={16} /></button></div>}
      <section className="panel">
        <div className="panel-heading"><h2>销售助手</h2></div>
        <div className="setting-row"><div><strong>模型服务</strong><small>密钥只在后端环境配置中读取，不会返回浏览器</small></div><span>{ai.data?.configured ? ai.data.model : '未配置'}</span></div>
        <div className="setting-row"><div><strong>连接检查</strong><small>用无业务信息的短请求验证设置</small></div><button className="button secondary" disabled={check.isPending} onClick={() => check.mutate()}>检查连接</button></div>
      </section>
      <section className="panel">
        <div className="panel-heading"><h2>价表版本</h2><span className="panel-meta">原始价表只登记了 2027、2029、2030 三个年份，没有 2028 年</span></div>
        {(versions.data || []).map((version) => (
          <div className="setting-row" key={version.id}>
            <div><strong>{version.year} 年价表</strong><small>{version.note}</small><small>{version.status === 'active' ? `已生效 · ${version.confirmed_by_name} · ${formatDate(version.confirmed_at)}` : '待确认生效；未确认前不能据此出价'}</small></div>
            <div className="row-actions">
              <button className="text-link" onClick={() => download(`prices/source/?year=${version.year}`, `标准售价-${version.year}.xlsx`)}>查看原始文件</button>
              {version.status !== 'active' && <button className="button primary" onClick={() => confirmVersion.mutate(version.year)}>确认生效</button>}
            </div>
          </div>
        ))}
      </section>
      <section className="panel">
        <div className="panel-heading"><h2>市场数据手工录入</h2><span className="panel-meta">汇率、运价等外部数据在此登记；每条记录都要写明适用范围</span></div>
        <div className="quote-form">
          <label className="field-label">数据名称<input value={form.name} onChange={(event) => setForm({ ...form, name: event.target.value })} placeholder="如 美元兑人民币汇率" /></label>
          <label className="field-label">数据类别
            <select value={form.kind} onChange={(event) => setForm({ ...form, kind: event.target.value })}><option>运费</option><option>汇率</option><option>保险</option><option>关税</option></select>
          </label>
          <label className="field-label">数据来源<input value={form.provider} onChange={(event) => setForm({ ...form, provider: event.target.value })} placeholder="如 货代报价单、欧洲央行" /></label>
          <label className="field-label">币种<input value={form.currency} onChange={(event) => setForm({ ...form, currency: event.target.value })} placeholder="CNY / USD" /></label>
          <label className="field-label">计价单位<input value={form.unit} onChange={(event) => setForm({ ...form, unit: event.target.value })} placeholder="如 元/整票、元/千克" /></label>
          <label className="field-label">数值<input value={form.value} onChange={(event) => setForm({ ...form, value: event.target.value })} /></label>
          <label className="field-label">适用贸易条款<input value={form.scope_term} onChange={(event) => setForm({ ...form, scope_term: event.target.value })} placeholder="如 CFR Santos" /></label>
          <label className="field-label">适用目的港<input value={form.scope_port} onChange={(event) => setForm({ ...form, scope_port: event.target.value })} placeholder="如 Santos" /></label>
          <label className="field-label">适用柜数<input value={form.scope_containers} onChange={(event) => setForm({ ...form, scope_containers: event.target.value })} placeholder="如 1" /></label>
          <label className="field-label">有效期至<input type="datetime-local" value={form.valid_until} onChange={(event) => setForm({ ...form, valid_until: event.target.value })} /></label>
          <label className="field-label">费用包含项<input value={form.includes} onChange={(event) => setForm({ ...form, includes: event.target.value })} placeholder="如 主运、港杂" /></label>
          <label className="field-label">录入原因<input value={form.override_reason} onChange={(event) => setForm({ ...form, override_reason: event.target.value })} placeholder="如 货代书面报价" /></label>
          <button className="button primary" disabled={createSnapshot.isPending || !form.name.trim() || !form.value.trim()} onClick={() => createSnapshot.mutate()}>保存记录</button>
        </div>
        {(market.data || []).length > 0 && (
          <div className="table-wrap">
            <table>
              <thead><tr><th>标识</th><th>类型</th><th>来源</th><th>数值</th><th>适用范围</th><th>有效期至</th><th>状态</th></tr></thead>
              <tbody>
                {(market.data || []).map((item) => (
                  <tr key={item.id}>
                    <td>{item.key}</td>
                    <td>{item.kind}</td>
                    <td>{item.provider}</td>
                    <td>{item.value === null ? '未知' : `${formatNumber(item.value, 6)} ${item.currency} / ${item.unit}`}</td>
                    <td>{[item.scope?.term, item.scope?.destination_port, item.scope?.containers].filter(Boolean).join(' · ') || '—'}</td>
                    <td>{item.valid_until ? formatDate(item.valid_until) : '—'}</td>
                    <td>{item.status}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
      <section className="panel">
        <div className="panel-heading"><h2>数据质量</h2><span className="panel-meta">{(issues.data || []).filter((item) => item.status === 'open').length} 项待处理</span></div>
        {(issues.data || []).map((issue) => (
          <div className="task-row" key={issue.id}>
            <div><strong>{issue.title}</strong><small>{issue.severity} · 责任岗位 {issue.owner_role} · 结论：{issue.conclusion || '待处理'}</small>{issue.basis && <small>{issue.basis}</small>}</div>
          </div>
        ))}
        {!issues.data?.length && <div className="empty-state">没有数据质量问题</div>}
      </section>
    </>
  )
}
