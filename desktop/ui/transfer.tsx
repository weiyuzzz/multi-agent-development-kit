import { useEffect, useState } from 'react'
import { ArrowRight, CheckCircle2, GitBranch, RefreshCw, ShieldCheck } from 'lucide-react'
import './transfer.css'

const labels = {
    awaiting_stop_confirmation: '等待独立停工与释放',
    preview: '等待人工确认',
    repair: '部分写入，待核对修复',
    published: '已发布并回读',
}
const guidance = {
    unavailable: '未取得有效预演。请在 Leader 终端核对身份、计划、检查点、网络和候选资格。',
    unknown: '无法确认写入结果。请先回读同一交接，不要另发新单。',
    cancelled: '已取消本次确认。继续前请重新预演。',
}
type Review = {
    status: keyof typeof labels
    issue: string
    project: string
    previous: string
    assignment_id: string
    worker: string
    branch: string
    checkpoint: string
    revision: string
    from_session: string
    handoff: string
    completed: string[]
    tests: string[]
    remaining: string[]
    blockers: string[]
    items: { text: string; passed: boolean }[]
    expires: number
    ticket?: string
}
export type Reply = Review | { status: keyof typeof guidance }
function Evidence({ title, rows }: { title: string; rows: string[] }) {
    return <div><h3>{title}</h3>{rows.length ?
        <ul>{rows.map((row, i) => <li key={i}>{row}</li>)}</ul> : <p>未列出</p>}</div>
}
export function Transfer({ now, issue }: { now: number; issue: string }) {
    const [result, set] = useState<Reply>()
    const [busy, wait] = useState(false)
    useEffect(() => () => { void window.madk.transfer('clear') }, [])
    async function request(ticket?: string) {
        wait(true)
        set(undefined)
        try {
            set(await window.madk.transfer(ticket ? 'confirm' : 'preview', ticket))
        } catch {
            set({ status: ticket ? 'unknown' : 'unavailable' })
        } finally {
            wait(false)
        }
    }
    const view = result && 'issue' in result ? result : undefined
    const left = view ? Math.max(0, view.expires - Math.floor(now / 1000)) : 0
    const published = view?.status === 'published'
    const awaiting = view?.status === 'awaiting_stop_confirmation'
    return (
        <div className="transfer">
            <div className="heading">
                <div>
                    <div className="overline"><GitBranch /> LEADER · 交接核对</div>
                    <h1>{issue}</h1>
                </div>
                <button disabled={busy} onClick={() => request()}>
                    <RefreshCw />{busy ? '正在核对…' : result ? '重新预演与回读' : '只读预演'}
                </button>
            </div>
            <p role="status">{result && !('issue' in result) ? guidance[result.status] :
                busy ? '正在从管理仓读取证据，请等待结果。' :
                '仅处理启动时指定的交接。预演不会写入，发布不会启动 Worker。'}</p>
            {view && <div className="columns">
                <section>
                    <div className="line">
                        <h2>验收清单</h2>
                        <span>原尝试 → 新尝试全部待复验</span>
                    </div>
                    <ol>{view.items.map((item, i) =>
                        <li key={i}><span>{item.passed ? '原已通过' : '原待验收'}</span>{item.text}</li>)}</ol>
                    <Evidence title="已完成" rows={view.completed} />
                    <Evidence title="测试记录" rows={view.tests} />
                    <Evidence title="剩余" rows={view.remaining} />
                    <Evidence title="阻塞" rows={view.blockers} />
                </section>
                <section>
                    <div className="overline">{published ? <CheckCircle2 /> : <ShieldCheck />}
                        {labels[view.status]}</div>
                    <h2>接手人 <ArrowRight /> {view.worker}</h2>
                    <p>{awaiting ? '尚未释放。请先在独立流程核对原会话已经停工，并完成释放。' :
                        published ? '已核对交接后的派单记录。Worker 仍需独立认领和验证。' :
                        '已独立释放，候选在线且有可用额度。确认时将重新检查资格与远端版本。'}</p>
                    <dl>
                        <dt>管理仓</dt><dd>{view.project}</dd>
                        <dt>版本</dt><dd>{view.revision}</dd>
                        <dt>交接</dt><dd>{view.handoff}</dd>
                        <dt>原会话</dt><dd>{view.from_session}</dd>
                        <dt>原尝试</dt><dd>{view.previous}</dd>
                        <dt>新尝试</dt><dd>{view.assignment_id}</dd>
                        <dt>分支</dt><dd>{view.branch}</dd>
                        <dt>远端提交</dt><dd>{view.checkpoint}</dd>
                    </dl>
                    {view.ticket && <>
                        <p className="warning">{left ? '确认剩余 ' + left + ' 秒' : '已过期，请重新预演'}</p>
                        <button className="primary" disabled={!left || busy} onClick={() => request(view.ticket)}>
                            {view.status === 'repair' ? '核对并修复本次发布' : '核对并发布交接'}
                        </button>
                    </>}
                </section>
            </div>}
        </div>
    )
}
