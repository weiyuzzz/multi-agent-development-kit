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
export function Usage() {
    const [projects, setProjects] = useState<Project[]>();
    const [filter, setFilter] = useState("");
    const [refresh, reload] = useState(0);
    const [error, setError] = useState(false);
    useEffect(() => {
        const controller = new AbortController();
        setProjects(undefined);
        setError(false);
        fetch("/api/usage", {
            signal: controller.signal,
            cache: "no-store",
            redirect: "error",
        })
            .then(async (r) => {
                if (!r.ok) throw Error();
                const data = await r.json();
                if (data.mode !== "isolated" || !Array.isArray(data.projects))
                    throw Error();
                if (!controller.signal.aborted) setProjects(data.projects);
            })
            .catch(() => {
                if (!controller.signal.aborted) setError(true);
            });
        return () => controller.abort();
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
