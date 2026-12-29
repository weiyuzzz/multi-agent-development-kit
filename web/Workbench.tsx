import {
    reviewNote,
    leaseLabel,
    validEvidence,
    type Evidence,
} from "./evidence";
import { label, issueUrl } from "./recordLabels";
import { SessionTrace, validTrace, type SessionFlow } from "./SessionTrace";
import { RecordDrawer, RecordRow, type RecordTarget } from "./RecordDrawer";
import { Controls, LeaseReview, type Management } from "./Management";
import { BusinessView, validBusiness, type Business } from "./Business";
import { ActivityChart } from "./ActivityChart";
import { useEffect, useRef, useState } from "react";
import { usePair } from "./ProgressPair";
import "./workbench.css";
import { OutcomeView, validOutcomes, type Outcomes } from "./OutcomeView";

type Worker = {
    agent_id: string;
    membership: string;
    availability: string;
    heartbeat_observed_at?: string | null;
    heartbeat_at?: string | null;
    stale_after_seconds?: number;
    heartbeat_source?: "synced" | "local";
    freshness: string;
    quota?: {
        state: string;
        hint: string;
        reset_at?: string;
        observed_at?: string;
    };
    quota_remaining_percent: number | "unknown";
};
type Task = {
    agent_id: string;
    assignment_id: string;
    issue_ref: string;
    status: string;
    session_id: string | null;
    lease_status: string;
    evidence?: Evidence;
};
type Session = {
    agent_id: string;
    session_id: string;
    status: string;
    status_at?: string | null;
    control_status: string;
    freshness: string;
};
export type Project = {
    trace?: SessionFlow;
    outcomes?: Outcomes;
    management?: Management;
    project_id: string;
    revision: string;
    checked_at: string;
    event_count: number;
    activity?: number[];
    paused?: boolean | null;
    leader?: string;
    recent?: { time: string; type: string }[];
    business?: Business | null;
    workers: Worker[];
    assignments: Task[];
    sessions: Session[];
};
function valid(p: Project) {
    const scoped = (row: object) =>
        !("project_id" in row) || row.project_id === p.project_id;
    return (
        p &&
        (p.outcomes === undefined || validOutcomes(p.outcomes)) &&
        typeof p.project_id === "string" &&
        p.project_id.length > 0 &&
        /^[0-9a-f]{40}$/.test(p.revision) &&
        Number.isFinite(Date.parse(p.checked_at)) &&
        Number.isInteger(p.event_count) &&
        (p.leader === undefined || typeof p.leader === "string") &&
        (p.paused == null || typeof p.paused === "boolean") &&
        (p.recent === undefined ||
            (Array.isArray(p.recent) &&
                p.recent.every(
                    (e) =>
                        typeof e.type === "string" &&
                        Number.isFinite(Date.parse(e.time)),
                ))) &&
        (p.business == null || validBusiness(p.business)) &&
        (p.activity === undefined ||
            (Array.isArray(p.activity) &&
                p.activity.length === 60 &&
                p.activity.every((n) => Number.isSafeInteger(n) && n >= 0))) &&
        Array.isArray(p.workers) &&
        p.workers.every(scoped) &&
        p.workers.every(
            (w) =>
                (w.heartbeat_observed_at == null ||
                    (typeof w.heartbeat_observed_at === "string" &&
                        Number.isFinite(
                            Date.parse(w.heartbeat_observed_at),
                        ))) &&
                [w.agent_id, w.membership, w.availability, w.freshness].every(
                    (x) => typeof x === "string",
                ) &&
                (w.quota_remaining_percent === "unknown" ||
                    (Number.isFinite(w.quota_remaining_percent) &&
                        w.quota_remaining_percent >= 0 &&
                        w.quota_remaining_percent <= 100)),
        ) &&
        Array.isArray(p.assignments) &&
        p.assignments.every(scoped) &&
        p.assignments.every(
            (t) =>
                [
                    t.agent_id,
                    t.assignment_id,
                    t.issue_ref,
                    t.status,
                    t.lease_status,
                ].every((x) => typeof x === "string") &&
                (t.session_id === null || typeof t.session_id === "string") &&
                (t.evidence === undefined || validEvidence(t.evidence)),
        ) &&
        Array.isArray(p.sessions) &&
        p.sessions.every(scoped) &&
        p.sessions.every(
            (s) =>
                (s.status_at == null ||
                    (typeof s.status_at === "string" &&
                        Number.isFinite(Date.parse(s.status_at)))) &&
                [
                    s.agent_id,
                    s.session_id,
                    s.status,
                    s.control_status,
                    s.freshness,
                ].every((x) => typeof x === "string"),
        ) &&
        validTrace(p)
    );
}

export function useProject() {
    const pair = usePair();
    const [data, set] = useState<Project | null>(null),
        [error, message] = useState(""),
        [busy, working] = useState(false);
    const pairedProject = useRef<string | null>(null);
    const pending = useRef<AbortController | null>(null);
    function clear() {
        pending.current?.abort();
        pairedProject.current = null;
        set(null);
        message("");
    }
    async function refresh() {
        const key = pair.key();
        if (!key || pending.current) return;
        const controller = new AbortController();
        pending.current = controller;
        working(true);
        const timeout = setTimeout(() => controller.abort(), 120000);
        try {
            const res = await fetch("/v1/workbench", {
                headers: { "X-MADK-Session": key },
                mode: "same-origin",
                credentials: "omit",
                cache: "no-store",
                redirect: "error",
                referrerPolicy: "no-referrer",
                signal: controller.signal,
            });
            if (key !== pair.key()) return;
            if (res.status === 403 || res.status === 401) {
                clear();
                if (pair.code === "active") pair.rejected();
                message("尚未获授权或授权已过期，请在终端核对。");
                return;
            }
            if (!res.ok) throw Error();
            const next = await res.json();
            if (!valid(next)) throw Error();
            if (key !== pair.key() || controller.signal.aborted) return;
            if (
                pairedProject.current &&
                pairedProject.current !== next.project_id
            ) {
                clear();
                pair.rejected();
                message("项目标识已变化，已清空记录，请重新配对。");
                return;
            }
            pairedProject.current = next.project_id;
            set(next);
            message("");
            pair.confirmed();
        } catch {
            if (key === pair.key())
                message(
                    "无法同步项目，请检查网络和仓库权限。显示的历史记录可能已过期。",
                );
        } finally {
            clearTimeout(timeout);
            pending.current = null;
            working(false);
        }
    }
    useEffect(() => {
        window.addEventListener("pagehide", clear);
        return () => {
            window.removeEventListener("pagehide", clear);
            pending.current?.abort();
        };
    }, []);
    useEffect(() => {
        if (pair.code !== "active") return;
        const timer = setInterval(refresh, 30000);
        const expiry = setTimeout(() => {
            clear();
            void pair.logout();
        }, 15 * 60000);
        return () => {
            clearInterval(timer);
            clearTimeout(expiry);
        };
    }, [pair.code]);
    return {
        data,
        error,
        busy,
        refresh,
        pair,
        logout: () => {
            clear();
            void pair.logout();
        },
    };
}

export function ProjectPanel({
    source,
    page,
    navigate,
}: {
    source: ReturnType<typeof useProject>;
    page: number;
    navigate: (n: number) => void;
}) {
    const { data, pair, error, busy } = source;
    return (
        <div className="wb">
            {!data && (
                <section className="wbConnect">
                    <h2>连接 GitHub 项目</h2>
                    <p>
                        用本机启动器指定项目仓库，在私人终端输入{" "}
                        <code>pair</code> 后申请配对。
                    </p>
                    {!pair.code ? (
                        <button
                            className="primary"
                            disabled={pair.working}
                            onClick={pair.request}
                        >
                            申请工作台配对
                        </button>
                    ) : (
                        <>
                            <p>
                                请在终端输入 <code>confirm-workbench</code>
                                ，核对项目和八位码 <strong>
                                    {pair.code}
                                </strong>{" "}
                                后读取。配对有效期 15 分钟，写入须在终端确认。
                            </p>
                            <button disabled={busy} onClick={source.refresh}>
                                读取项目
                            </button>
                        </>
                    )}
                </section>
            )}
            {pair.notice && (
                <p className="toast" role="status">
                    {pair.notice}
                </p>
            )}
            {error && <p role="alert">{error}</p>}
            <div className="wbLine">
                {data && (
                    <small>
                        上次核对 {new Date(data.checked_at).toLocaleString()} ·{" "}
                        {data.revision.slice(0, 12)} · {data.event_count} 条事件
                        · 每 30 秒同步
                    </small>
                )}
                {pair.code && <button onClick={source.logout}>断开连接</button>}
            </div>
            {data && (
                <Controls
                    key={data.project_id}
                    project={data}
                    page={page}
                    session={pair.key}
                    refresh={source.refresh}
                    disabled={busy || !!error}
                >
                    <Records
                        key={JSON.stringify([data.project_id, page])}
                        stale={!!error}
                        project={data}
                        page={page}
                        navigate={navigate}
                    />
                </Controls>
            )}
        </div>
    );
}

function Records({
    project: p,
    stale,
    page,
    navigate,
}: {
    project: Project;
    stale: boolean;
    page: number;
    navigate: (n: number) => void;
}) {
    const [query, search] = useState(""),
        [filter, select] = useState("");
    const [target, inspect] = useState<RecordTarget | null>(null);
    const match = (...values: string[]) =>
        values.join(" ").toLowerCase().includes(query.trim().toLowerCase());
    const [now, tick] = useState(Date.now);
    useEffect(() => {
        if (!p.trace && !p.workers.some((w) => w.heartbeat_at || w.quota))
            return;
        const timer = setInterval(() => tick(Date.now()), 1000);
        return () => clearInterval(timer);
    }, [p.workers, p.trace]);
    const workers = p.workers.map((record) => {
        const w =
            record.quota?.reset_at &&
            Date.parse(record.quota.reset_at) <= Date.now()
                ? {
                      ...record,
                      quota_remaining_percent: "unknown" as const,
                      quota: {
                          ...record.quota,
                          state: "expired",
                          hint: "verify",
                      },
                  }
                : record;
        if (!w.heartbeat_source) return w;
        const age =
            Math.max(now, Date.now()) - Date.parse(w.heartbeat_at ?? "");
        if (
            !Number.isFinite(age) ||
            age < 0 ||
            typeof w.stale_after_seconds !== "number" ||
            w.stale_after_seconds <= 0
        )
            return { ...w, availability: "unknown", freshness: "unknown" };
        if (age > w.stale_after_seconds * 1000)
            return { ...w, availability: "unknown", freshness: "stale" };
        return w;
    });
    const tasks = p.assignments;
    const titles = new Map(
        p.business?.issues?.rows.map((i) => [
            (p.business!.repository + "#" + i.number).toLowerCase(),
            i.title,
        ]),
    );
    const title = (t: Task) => titles.get(t.issue_ref.toLowerCase()) ?? "";
    const isActive = (t: Task) =>
        t.status === "active" && t.lease_status !== "released";
    const active = tasks.filter(isActive);
    const handoffs = tasks.filter(
        (t) =>
            ["handed_off", "in_review"].includes(t.status) ||
            t.evidence?.kind === "delivery",
    );
    const list = (page === 7 ? handoffs : tasks)
        .filter(
            (t) =>
                (filter === "active"
                    ? isActive(t)
                    : !filter || filter === t.status) &&
                match(
                    title(t),
                    t.issue_ref,
                    t.agent_id,
                    t.assignment_id,
                    t.session_id ?? "",
                    t.evidence?.handoff_id ?? "",
                    page === 7 ? reviewNote(t, p) : "",
                    t.evidence?.checkpoint ?? "",
                    t.evidence?.pull ? "#" + t.evidence.pull : "",
                ),
        )
        .sort(
            (a, b) =>
                Number(isActive(b)) - Number(isActive(a)) ||
                b.issue_ref.localeCompare(a.issue_ref, "en", { numeric: true }),
        );
    const people = workers.filter((w) => match(w.agent_id));
    const sessions = p.sessions.filter((s) => match(s.session_id, s.agent_id));
    const drawer = target && (
        <RecordDrawer
            initial={target}
            readOnly={target.kind === "worker" || [7, 8, 9].includes(page)}
            project={p}
            workers={workers}
            stale={stale}
            title={title}
            dismiss={() => inspect(null)}
        />
    );
    const inspectTask = (id: string) => inspect({ kind: "task", id });
    if (page === 9)
        return (
            <>
                <LeaseReview project={p} inspectTask={inspectTask} />
                {drawer}
            </>
        );
    if (page === 8)
        return (
            <>
                <BusinessView
                    inspectTask={inspectTask}
                    business={p.business}
                    tasks={tasks.map((t) => ({
                        ...t,
                        status: label(t.status),
                    }))}
                />
                {drawer}
            </>
        );
    if (page === 5)
        return (
            <section>
                <h2>最近项目事件</h2>
                <p>最多 30 条，按事件写入顺序倒排。仅显示时间和类型。</p>
                {!p.recent?.length && <p>暂无可显示事件</p>}
                {p.recent?.map((e, i) => (
                    <div className="wbLine" key={i}>
                        <time>{new Date(e.time).toLocaleString()}</time>
                        <code>{e.type}</code>
                    </div>
                ))}
            </section>
        );
    const counts = [
        p.workers.length,
        tasks.length,
        active.length,
        handoffs.length,
        p.sessions.length,
    ];
    return (
        <>
            {drawer}
            {page === 0 && (
                <div className="summary">
                    {[
                        "登记成员",
                        "全部派单",
                        "活跃派单",
                        "交接与评审",
                        "登记会话",
                    ].map((name, i) => (
                        <button
                            key={name}
                            onClick={() => {
                                if (i === 2) {
                                    search("");
                                    select("active");
                                    return;
                                }
                                navigate([2, 3, 3, 7, 4][i]);
                            }}
                        >
                            {name}
                            <b>{counts[i]}</b>
                        </button>
                    ))}
                </div>
            )}
            {page === 0 && (
                <div className="wbLine wbStatus">
                    <span>Leader · {p.leader ?? "未知"}</span>
                    <span>
                        派单 ·{" "}
                        {p.paused == null
                            ? "未知"
                            : p.paused
                              ? "暂停"
                              : "已开启"}
                    </span>
                    <button onClick={() => navigate(8)}>
                        开放 PR {p.business?.pulls?.rows.length ?? "—"}
                        {p.business?.pulls?.limited ? "+" : ""} · CI 失败{" "}
                        {p.business?.pulls?.rows.filter(
                            (r) => r.ci === "failure",
                        ).length ?? "—"}
                    </button>
                </div>
            )}
            {page === 0 && p.outcomes && <OutcomeView report={p.outcomes} />}
            {page === 0 && !stale && p.trace && (
                <SessionTrace
                    key={p.revision}
                    project={p}
                    trace={p.trace}
                    now={now}
                />
            )}
            {page === 0 && p.activity && (
                <ActivityChart values={p.activity} end={p.checked_at} />
            )}
            {page === 1 ? (
                <section>
                    <h2>{p.project_id}</h2>
                    <p>项目版本 {p.revision}</p>
                    <p>
                        事件 {p.event_count} · 派单 {tasks.length} · 会话{" "}
                        {p.sessions.length}
                    </p>
                    <button onClick={() => navigate(3)}>查看任务看板</button>
                </section>
            ) : (
                <>
                    <div className="tools">
                        <input
                            aria-label="搜索记录"
                            placeholder={
                                page === 7
                                    ? "搜索成员、SHA、PR 或待核实事项"
                                    : "搜索 Worker、Issue 或编号"
                            }
                            value={query}
                            onChange={(e) => search(e.target.value)}
                        />
                        {[0, 3, 7].includes(page) && (
                            <select
                                aria-label="派单状态"
                                value={filter}
                                onChange={(e) => select(e.target.value)}
                            >
                                <option value="">全部状态</option>
                                {Array.from(
                                    new Set(
                                        (page === 7 ? handoffs : tasks).map(
                                            (t) => t.status,
                                        ),
                                    ),
                                ).map((s) => (
                                    <option key={s} value={s}>
                                        {label(s)}
                                    </option>
                                ))}
                            </select>
                        )}
                    </div>
                    <div className={page === 0 ? "wbColumns" : ""}>
                        {[0, 3, 7].includes(page) && (
                            <section>
                                <h2>
                                    {page === 7 ? "交接与评审" : "派单队列"} ·{" "}
                                    {list.length}
                                </h2>
                                {!list.length && <p>暂无匹配派单</p>}
                                {list.map((t) => (
                                    <RecordRow
                                        key={t.assignment_id}
                                        name={"任务详情 " + t.assignment_id}
                                        open={() =>
                                            inspect({
                                                kind: "task",
                                                id: t.assignment_id,
                                            })
                                        }
                                    >
                                        <summary>
                                            <span>
                                                {t.issue_ref}
                                                {title(t) && (
                                                    <bdi className="wbTaskTitle">
                                                        {title(t)}
                                                    </bdi>
                                                )}
                                                {page === 7 && (
                                                    <bdi className="wbTaskTitle">
                                                        {reviewNote(t, p)}
                                                    </bdi>
                                                )}
                                            </span>
                                            <small>{t.agent_id}</small>
                                            <span
                                                className={
                                                    "tag " +
                                                    (t.status === "blocked"
                                                        ? "red"
                                                        : t.status === "active"
                                                          ? "orange"
                                                          : "")
                                                }
                                            >
                                                {label(t.status)}
                                            </span>
                                        </summary>
                                        <p>派单 {t.assignment_id}</p>
                                        {t.agent_id === p.leader &&
                                            isActive(t) && (
                                                <p role="alert">
                                                    当前 Leader
                                                    名下仍有活跃派单，请核对角色变更。
                                                </p>
                                            )}
                                        {workers
                                            .filter(
                                                (w) =>
                                                    w.agent_id === t.agent_id,
                                            )
                                            .map((w) => (
                                                <p key={w.agent_id}>
                                                    成员 {label(w.membership)} ·
                                                    Host {label(w.availability)}
                                                </p>
                                            ))}
                                        {p.sessions
                                            .filter(
                                                (s) =>
                                                    s.session_id ===
                                                        t.session_id &&
                                                    s.agent_id === t.agent_id,
                                            )
                                            .map((s) => (
                                                <p key={s.session_id}>
                                                    会话状态 {label(s.status)} ·
                                                    心跳 {label(s.freshness)}
                                                </p>
                                            ))}
                                        {issueUrl(t.issue_ref) && (
                                            <a
                                                href={issueUrl(t.issue_ref)}
                                                target="_blank"
                                                rel="noopener noreferrer"
                                            >
                                                在 GitHub 查看 Issue ↗
                                            </a>
                                        )}
                                        <p>
                                            会话 {t.session_id ?? "未绑定"} ·
                                            租约 {leaseLabel(t)}
                                        </p>
                                    </RecordRow>
                                ))}
                            </section>
                        )}
                        {[0, 2, 6].includes(page) && (
                            <section>
                                <h2>Worker 状态 · {people.length}</h2>
                                <p>
                                    最近观测到{" "}
                                    {
                                        people.filter(
                                            (w) => w.availability === "online",
                                        ).length
                                    }{" "}
                                    位在线，
                                    {
                                        people.filter(
                                            (w) => w.availability === "unknown",
                                        ).length
                                    }{" "}
                                    位未知。Host 心跳不代表任务正在执行。
                                </p>
                                {!people.length && <p>暂无 Worker</p>}
                                {people.map((w) => {
                                    const held = active.filter(
                                        (t) => t.agent_id === w.agent_id,
                                    );
                                    return (
                                        <RecordRow
                                            key={w.agent_id}
                                            name={"成员详情 " + w.agent_id}
                                            open={() =>
                                                inspect({
                                                    kind: "worker",
                                                    id: w.agent_id,
                                                })
                                            }
                                        >
                                            <summary>
                                                <b>{w.agent_id}</b>
                                                <small>
                                                    {label(w.membership)}
                                                </small>
                                                <span className="tag">
                                                    {page === 6
                                                        ? w.quota_remaining_percent ===
                                                          "unknown"
                                                            ? "额度未知"
                                                            : w.quota_remaining_percent +
                                                              "%"
                                                        : label(w.availability)}
                                                </span>
                                            </summary>
                                            <p>
                                                {w.heartbeat_source === "synced"
                                                    ? "跨设备"
                                                    : w.heartbeat_source ===
                                                        "local"
                                                      ? "本机"
                                                      : ""}
                                                心跳 {label(w.freshness)}{" "}
                                                {w.heartbeat_at &&
                                                typeof w.heartbeat_at ===
                                                    "string"
                                                    ? new Date(
                                                          w.heartbeat_at,
                                                      ).toLocaleString()
                                                    : ""}{" "}
                                                · 剩余额度{" "}
                                                {w.quota_remaining_percent ===
                                                "unknown"
                                                    ? "未知"
                                                    : w.quota_remaining_percent +
                                                      "%"}
                                            </p>
                                            <p>
                                                登记会话{" "}
                                                {
                                                    p.sessions.filter(
                                                        (s) =>
                                                            s.agent_id ===
                                                            w.agent_id,
                                                    ).length
                                                }{" "}
                                                · 活跃派单 {held.length}
                                            </p>
                                            {w.quota?.reset_at && (
                                                <p>
                                                    重置时间{" "}
                                                    {new Date(
                                                        w.quota.reset_at,
                                                    ).toLocaleString()}
                                                </p>
                                            )}
                                            {w.quota?.hint === "pause" && (
                                                <p role="alert">
                                                    剩余额度不高于
                                                    15%，建议暂停派单
                                                </p>
                                            )}
                                            {w.quota?.hint === "verify" && (
                                                <p>
                                                    额度需要核实 ·{" "}
                                                    {w.quota.state}
                                                </p>
                                            )}
                                            {held.map((t) => (
                                                <p key={t.assignment_id}>
                                                    {t.issue_ref} ·{" "}
                                                    {t.assignment_id}
                                                </p>
                                            ))}
                                        </RecordRow>
                                    );
                                })}
                                {people
                                    .filter(
                                        (w) =>
                                            active.filter(
                                                (t) =>
                                                    t.agent_id === w.agent_id,
                                            ).length > 1,
                                    )
                                    .map((w) => (
                                        <p key={w.agent_id} role="alert">
                                            {w.agent_id} 有多条活跃派单，需核对
                                        </p>
                                    ))}
                            </section>
                        )}
                        {page === 4 && (
                            <section>
                                <h2>会话记录 · {sessions.length}</h2>
                                {p.management?.control === null && (
                                    <p>
                                        本机控制未就绪。请核对绑定、派单和 Codex
                                        运行状态。
                                    </p>
                                )}
                                {!sessions.length && <p>暂无匹配会话</p>}
                                {sessions.map((s) => (
                                    <RecordRow
                                        key={s.session_id}
                                        name={"会话详情 " + s.session_id}
                                        open={() =>
                                            inspect({
                                                kind: "session",
                                                id: s.session_id,
                                                agent: s.agent_id,
                                            })
                                        }
                                    >
                                        <summary>
                                            <span>
                                                {s.session_id}
                                                {p.management?.control
                                                    ?.session ===
                                                    s.session_id &&
                                                    p.management.control
                                                        .agent ===
                                                        s.agent_id && (
                                                        <bdi className="wbTaskTitle">
                                                            本机控制 ·{" "}
                                                            {p.management
                                                                .control.paused
                                                                ? "已中断"
                                                                : "运行中"}
                                                        </bdi>
                                                    )}
                                            </span>
                                            <small>{s.agent_id}</small>
                                            <span className="tag">
                                                {label(s.status)}
                                            </span>
                                        </summary>
                                        <p>
                                            心跳 {label(s.freshness)} · 控制状态{" "}
                                            {label(s.control_status)}
                                        </p>
                                        {tasks
                                            .filter(
                                                (t) =>
                                                    t.session_id ===
                                                        s.session_id &&
                                                    t.agent_id === s.agent_id,
                                            )
                                            .map((t) => (
                                                <p key={t.assignment_id}>
                                                    {t.issue_ref} ·{" "}
                                                    {t.assignment_id} · 租约{" "}
                                                    {leaseLabel(t)}
                                                </p>
                                            ))}
                                    </RecordRow>
                                ))}
                            </section>
                        )}
                    </div>
                </>
            )}
        </>
    );
}
