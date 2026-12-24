import { useEffect, useState } from "react";
import { RefreshCw, Activity } from "lucide-react";
import "./accounts.css";
import "./projects.css";
import "./usage.css";
const ages = {
    fresh: "近期",
    missing: "缺失",
    future: "时间异常",
    stale: "已过期",
};
const sync = {
    offline: "离线",
    gap: "同步有缺口",
    current: "已同步",
    unseen: "未同步",
};
const levels = {
    measured: "实测",
    estimated: "估算",
    reported: "上报",
    unknown: "未知",
};
type Quota = {
    confidence: keyof typeof levels | null;
    source: string | null;
    observed_at: string | null;
    freshness: keyof typeof ages;
    state: string;
    unit: string | null;
    value: number | null;
};
type Account = {
    id: string;
    leases: {
        lease_id: string;
        agent_id: string;
        last_synced_at: string;
        acquired_at: string;
    }[];
    quotas: Quota[];
};
type Project = {
    project: string;
    time: string | null;
    status: keyof typeof sync;
    freshness: keyof typeof ages;
    accounts: Account[];
};
function stamp(s: string | null) {
    return s ? new Date(s).toLocaleString("zh-CN", { hour12: false }) : "缺失";
}
type Device = {
    status: "online" | "lost" | "unconnected" | "unknown";
    heartbeat: number | null;
    execution: "active" | "completed" | "aborted" | "unknown";
    checked: number | null;
    windows: Record<string, { remaining: number; reset: number }>;
    device?: string;
    identity?: string;
    account?: string;
    otherAccounts?: string[];
    remote?: Device[];
    unconnected?: string[];
};
function localTime(seconds: number | null) {
    return seconds
        ? new Date(seconds * 1000).toLocaleString("zh-CN", {
              month: "numeric",
              day: "numeric",
              hour: "2-digit",
              minute: "2-digit",
              second: "2-digit",
              hour12: false,
          })
        : "暂无";
}
function LocalDevice({ device: d }: { device: Device }) {
    const status = {
        online: "在线",
        lost: "心跳中断",
        unconnected: "未接入",
        unknown: "未知",
    };
    const activity = {
        active: "任务进行中",
        completed: "上次任务已完成",
        aborted: "上次任务已中止",
        unknown: "未知",
    };
    return (
        <div className="device-row">
            <h3>
                {d.device ?? "本机 · local"} ·{" "}
                {d.account
                    ? "账号 " + d.account
                    : d.identity
                      ? "待关联账号"
                      : "未识别账号"}
            </h3>
            {d.identity && (
                <small>
                    登录标识 {d.identity} · {d.device ? "签名上报" : "本机实测"}
                </small>
            )}
            {d.otherAccounts?.length ? (
                <p>
                    当前登录与 {d.otherAccounts.join("、")}{" "}
                    不同，这些账号的额度未知。
                </p>
            ) : null}
            <div className="local-stats">
                <div>
                    设备<strong>{status[d.status]}</strong>
                    <small>心跳 {localTime(d.heartbeat)}</small>
                </div>
                <div>
                    观测会话<strong>{activity[d.execution]}</strong>
                    <small>仅当前接入的会话</small>
                </div>
                {["300", "10080"].map((k) => {
                    const q = d.windows[k];
                    return (
                        <div key={k}>
                            {k === "300" ? "5 小时" : "每周"}剩余
                            <strong>{q ? q.remaining + "%" : "未知"}</strong>
                            <small>
                                {q
                                    ? "重置 " + localTime(q.reset)
                                    : "暂无有效读数"}
                            </small>
                        </div>
                    );
                })}
            </div>
            <p>
                Codex CLI · 最近读取 {localTime(d.checked)} · 约每 3
                分钟更新额度。
                {d.identity && !d.account
                    ? "请在账号页的“设备与额度”中确认关联。"
                    : ""}
            </p>
        </div>
    );
}
function Fleet({ device }: { device: Device }) {
    return (
        <section className="local-device" aria-label="设备与 Codex">
            <h2>设备与 Codex</h2>
            <p>
                登录标识按采集实例区分。会话状态与 CLI
                额度独立采集，不参与派单。
            </p>
            <LocalDevice device={device} />
            {device.remote?.map((row) => (
                <LocalDevice key={row.device} device={row} />
            ))}
            {device.unconnected?.length ? (
                <p>其他设备（{device.unconnected.join("、")}） · 未接入</p>
            ) : !device.remote?.length ? (
                <p>其他设备 · 未接入</p>
            ) : null}
        </section>
    );
}
export function Usage() {
    const [device, setDevice] = useState<Device>();
    const [projects, setProjects] = useState<Project[]>();
    const [filter, setFilter] = useState("");
    const [refresh, reload] = useState(0);
    const [error, setError] = useState(false);
    useEffect(() => {
        const controller = new AbortController();
        let timer: number;
        let disposed = false;
        const resume = () => {
            if (!document.hidden) reload((v) => v + 1);
            else {
                setDevice(undefined);
                controller.abort();
            }
        };
        document.addEventListener("visibilitychange", resume);
        const read = () => {
            if (document.hidden) return;
            const timeout = window.setTimeout(() => controller.abort(), 10000);
            fetch("/api/usage", {
                signal: controller.signal,
                cache: "no-store",
                redirect: "error",
            })
                .then(async (r) => {
                    if (!r.ok) throw Error();
                    const data = await r.json();
                    if (
                        data.mode !== "isolated" ||
                        !Array.isArray(data.projects)
                    )
                        throw Error();
                    if (!controller.signal.aborted) {
                        setDevice(data.devices);
                        setProjects(data.projects);
                        setError(false);
                    }
                })
                .catch(() => {
                    if (!disposed) {
                        setDevice(undefined);
                        setProjects(undefined);
                        setError(true);
                    }
                })
                .finally(() => {
                    window.clearTimeout(timeout);
                    if (!disposed)
                        timer = window.setTimeout(
                            () => reload((v) => v + 1),
                            15000,
                        );
                });
        };
        read();
        return () => {
            disposed = true;
            document.removeEventListener("visibilitychange", resume);
            window.clearTimeout(timer);
            controller.abort();
        };
    }, [refresh]);
    const ids = Array.from(
        new Set(projects?.flatMap((p) => p.accounts.map((a) => a.id))),
    ).sort();
    const selected = ids.includes(filter) ? filter : "";
    return (
        <section className="pr-main usage">
            <div className="ac-line">
                <h1>占用与额度</h1>
                <button onClick={() => reload((v) => v + 1)}>
                    <RefreshCw />
                    刷新记录
                </button>
            </div>
            {device && <Fleet device={device} />}
            <p>
                仅显示授权项目的隔离记录。超过 15
                分钟标为过期，缺少记录不能证明租约已释放。共享额度请勿相加。
            </p>
            {error ? (
                <p role="alert">无法核对记录，请检查授权与同步进度。</p>
            ) : !projects ? (
                <p>正在读取…</p>
            ) : (
                <>
                    <label>
                        按账号核对
                        <select
                            value={selected}
                            onChange={(e) => setFilter(e.target.value)}
                        >
                            <option value="">全部账号</option>
                            {ids.map((id) => (
                                <option key={id}>{id}</option>
                            ))}
                        </select>
                    </label>
                    {!projects.length && (
                        <p>暂无授权项目，请核对私网授权范围。</p>
                    )}
                    {projects.map((p) => (
                        <article className="ac-panel" key={p.project}>
                            <div className="ac-line">
                                <h2>
                                    <Activity />
                                    {p.project}
                                </h2>
                                <small>
                                    {sync[p.status]} · {ages[p.freshness]} ·
                                    同步时间 {stamp(p.time)}
                                </small>
                            </div>
                            {!p.accounts.length && <p>缺少成员或占用记录</p>}
                            {!!p.accounts.length &&
                                selected &&
                                !p.accounts.some((a) => a.id === selected) && (
                                    <p>该账号在此项目没有记录</p>
                                )}
                            {p.accounts
                                .filter((a) => !selected || a.id === selected)
                                .map((a) => (
                                    <div key={a.id} className="usage-row">
                                        <div>
                                            <b>{a.id}</b>
                                            {!a.leases.length && (
                                                <small>未见持有租约记录</small>
                                            )}
                                            {a.leases.map((l) => (
                                                <div key={l.lease_id}>
                                                    租约 {l.lease_id} ·{" "}
                                                    {l.agent_id}
                                                    <small>
                                                        取得{" "}
                                                        {stamp(l.acquired_at)}
                                                    </small>
                                                    <small>
                                                        租约同步{" "}
                                                        {stamp(
                                                            l.last_synced_at,
                                                        )}
                                                    </small>
                                                </div>
                                            ))}
                                        </div>
                                        <div>
                                            {a.quotas.map((q) => (
                                                <div key={q.unit ?? ""}>
                                                    <b>
                                                        {q.state === "conflict"
                                                            ? "观测冲突"
                                                            : q.value === null
                                                              ? "额度未知"
                                                              : q.value}{" "}
                                                        {q.unit === "percent"
                                                            ? "%"
                                                            : q.unit}
                                                    </b>
                                                    　{ages[q.freshness]}
                                                    <small>
                                                        来源{" "}
                                                        {q.source ?? "缺失"} ·
                                                        置信度{" "}
                                                        {
                                                            levels[
                                                                q.confidence ??
                                                                    "unknown"
                                                            ]
                                                        }
                                                    </small>
                                                    <small>
                                                        观测{" "}
                                                        {stamp(q.observed_at)}
                                                    </small>
                                                </div>
                                            ))}
                                        </div>
                                    </div>
                                ))}
                        </article>
                    ))}
                </>
            )}
        </section>
    );
}
