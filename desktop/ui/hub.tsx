import { Radio, ShieldCheck, Cable } from 'lucide-react'
type Device = {
    id: number
    updatedAt: number | null
    receivedAt: number | null
    stale: boolean
    today: number | null
}
type WindowRow = {
    pool: number | null
    source: number | null
    minutes: number
    observedAt: number | null
    freshUntil: number
    remaining: number | null
    conflict: boolean
}
export type Hub = {
    status: 'disabled' | 'connecting' | 'ready' | 'offline' | 'rejected'
    last?: {
        devices: Device[]
        windows: WindowRow[]
        receivedAt: number
        inventory: number
        today: number | null
        historyDays: number | null
        asOf: number | null
    }
}
const time = (t: number | null) =>
    t ? new Date(t).toLocaleString('zh-CN', { hour12: false }) : '未知'
const count = (n: number | null) => (n == null ? '未知' : n.toLocaleString('zh-CN'))
const label = {
    disabled: '已停用',
    connecting: '同步中',
    ready: '已连接',
    offline: '连接中断，等待重试',
    rejected: '权限或版本不符，已停止',
}
export function HubView({
    hub,
    now,
    run,
}: {
    hub: Hub
    now: number
    run: (method: () => Promise<string | undefined>) => void
}) {
    const { status, last } = hub
    const online = status === 'ready'
    const enabled = status !== 'disabled' && status !== 'rejected'
    return (
        <>
            <div className="heading">
                <div>
                    <div className="overline">
                        <Radio />
                        跨设备 · 只读
                    </div>
                    <h1>私有 Hub</h1>
                </div>
                <div className="actions">
                    <em className={online ? 'live' : ''}>{label[status]}</em>
                    <button
                        onClick={() =>
                            run(() => window.madk.hub(enabled ? 'disconnect' : 'connect'))
                        }
                    >
                        <Cable />
                        {enabled ? '停用 Hub' : '连接 Hub'}
                    </button>
                </div>
            </div>
            <p>
                仅显示当前 Hub 的统计。与本机 Codex 分开核对，不跨来源累加。托盘与小窗仍显示本机。
            </p>
            {last ? (
                <>
                    {!online && (
                        <p className="warning">历史快照 · 已标旧，请勿作为当前可用额度。</p>
                    )}
                    <section>
                        <div className="line">
                            <h2>今日 {count(last.today)} Tokens</h2>
                            <em>活跃天数 {count(last.historyDays)}</em>
                        </div>
                        <small>
                            统计于 {time(last.asOf)} · 接收于 {time(last.receivedAt)} · 连接时登记{' '}
                            {last.inventory} 台
                        </small>
                    </section>
                    <details open className="history">
                        <summary>Codex 额度窗口 · {last.windows.length}</summary>
                        {!last.windows.length ? (
                            <p>未收到可识别的窗口。不会从用量推算额度。</p>
                        ) : (
                            <table>
                                <thead>
                                    <tr>
                                        <th>池</th>
                                        <th>来源设备</th>
                                        <th>周期</th>
                                        <th>剩余</th>
                                        <th>平台观测</th>
                                    </tr>
                                </thead>
                                <tbody>
                                    {last.windows.map((w, i) => {
                                        const fresh =
                                            online &&
                                            w.observedAt != null &&
                                            now >= w.observedAt &&
                                            now < w.freshUntil
                                        return (
                                            <tr key={i}>
                                                <td>{w.pool ?? '未核对'}</td>
                                                <td>{w.source ?? '未知'}</td>
                                                <td>
                                                    {w.minutes === 10080
                                                        ? '每周'
                                                        : w.minutes === 300
                                                          ? '5 小时'
                                                          : w.minutes + ' 分钟'}
                                                </td>
                                                <td>
                                                    {w.conflict
                                                        ? '冲突'
                                                        : w.remaining == null
                                                          ? '待核对'
                                                          : (fresh ? '' : '历史 ') +
                                                            w.remaining +
                                                            '%'}
                                                </td>
                                                <td>{time(w.observedAt)}</td>
                                            </tr>
                                        )
                                    })}
                                </tbody>
                            </table>
                        )}
                    </details>
                    <details open className="history">
                        <summary>设备 · {last.devices.length}</summary>
                        <table>
                            <thead>
                                <tr>
                                    <th>设备</th>
                                    <th>状态</th>
                                    <th>今日 Tokens</th>
                                    <th>更新</th>
                                    <th>Hub 接收</th>
                                </tr>
                            </thead>
                            <tbody>
                                {last.devices.map((d) => (
                                    <tr key={d.id}>
                                        <td>{d.id}</td>
                                        <td>{!online || d.stale ? '已标旧' : '已上报'}</td>
                                        <td>{count(d.today)}</td>
                                        <td>{time(d.updatedAt)}</td>
                                        <td>{time(d.receivedAt)}</td>
                                    </tr>
                                ))}
                            </tbody>
                        </table>
                    </details>
                </>
            ) : (
                <section>
                    <ShieldCheck />
                    <h2>由你决定何时连接</h2>
                    <p>
                        仅向启动时配置的私有 Hub
                        发送只读请求。此处显示临时编号与汇总，不展示账号、设备名称或会话。断开后最近的快照留在内存，退出工作台即清除。
                    </p>
                </section>
            )}
        </>
    )
}
