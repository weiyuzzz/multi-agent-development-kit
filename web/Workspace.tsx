import { GitHubSource, type PublicSnapshot } from "./GitHubSource";
import { useEffect, useState } from "react";
import {
    LogOut,
    RefreshCw,
    FolderGit2,
    ClipboardList,
    Users,
    Activity,
    History,
    ArrowRight,
} from "lucide-react";
import { AccountAdmin } from "./AccountAdmin";
import { ProjectAdmin } from "./ProjectAdmin";
import { Usage } from "./Usage";
import "./workspace.css";

type ProjectSummary = { id: string; name: string; memberCount: number };
export type Access = {
    role: "admin" | "leader" | "worker";
    projects: ProjectSummary[];
};
type TaskProject = {
    github?: PublicSnapshot | null;
    id: string;
    name: string;
    leader: string | null;
    available: boolean;
    state: "empty" | "imported" | "stale" | "unavailable";
    confirmed: string | null;
    issues: {
        ref: string;
        title: string;
        priority: string | null;
        suggestion: string | null;
        points: number | null;
        labels: string[];
    }[];
};
type RecordRow = {
    id: number;
    actor: string | null;
    operation: string;
    status: number;
    target: string | null;
    time: string;
};
const roles = {
    admin: "全局管理员",
    leader: "项目 Leader",
    worker: "项目 Worker",
};
const tabs = {
    accounts: ["账号", Users],
    projects: ["项目", FolderGit2],
    tasks: ["任务", ClipboardList],
    usage: ["占用与额度", Activity],
    audit: ["访问审计", History],
} as const;
type Tab = keyof typeof tabs;
const menus: Record<Access["role"], Tab[]> = {
    admin: ["accounts", "projects", "tasks", "usage", "audit"],
    leader: ["usage", "projects", "tasks"],
    worker: ["projects"],
};
const descriptions = {
    empty: "尚未导入",
    stale: "项目或清单已变更，请重新导入",
    unavailable: "无法核对来源",
    imported: "已导入",
};

function useRows<T>(path: string, field: string) {
    const [rows, update] = useState<T[]>();
    const [error, fail] = useState(false);
    const [revision, setRevision] = useState(0);
    useEffect(() => {
        const controller = new AbortController();
        update(undefined);
        fail(false);
        fetch(path, {
            cache: "no-store",
            redirect: "error",
            signal: controller.signal,
        })
            .then(async (r) => {
                if (!r.ok) throw Error();
                const data = await r.json();
                if (
                    !Array.isArray(data[field]) ||
                    (field === "projects" && data.mode !== "isolated")
                )
                    throw Error();
                if (!controller.signal.aborted) update(data[field]);
            })
            .catch(() => {
                if (!controller.signal.aborted) fail(true);
            });
        return () => controller.abort();
    }, [path, field, revision]);
    return {
        rows,
        refresh: (
            <button onClick={() => setRevision((v) => v + 1)}>
                <RefreshCw />
                刷新
            </button>
        ),
        notice: error ? (
            <p role="alert">读取失败，请核对授权和连接。</p>
        ) : !rows ? (
            <p>正在核对…</p>
        ) : rows.length === 0 ? (
            <p>暂无可见记录。</p>
        ) : null,
    };
}

function Tasks({
    open,
    selected,
    select,
}: {
    open?: (id: string) => void;
    selected: string;
    select: (id: string) => void;
}) {
    const { rows, refresh, notice } = useRows<TaskProject>(
        "/api/tasks",
        "projects",
    );
    const p = selected ? rows?.find((p) => p.id === selected) : rows?.[0];
    return (
        <section className="pr-main">
            <div className="ac-line">
                <h1>项目任务</h1>
                {refresh}
            </div>
            <p>
                演练记录仅对应当前清单，暂停 Leader
                不会删除记录。演练不会创建派单、预留或租约。
            </p>
            {notice}
            {selected && rows && !p && (
                <div className="ac-line">
                    <p>当前项目没有可见的任务清单。</p>
                    <button onClick={() => select("")}>返回任务列表</button>
                </div>
            )}
            {p && (
                <div className="ac-grid pr-grid">
                    <div className="ac-panel">
                        <div className="ac-line">
                            <h2>
                                <FolderGit2 />
                                项目列表
                            </h2>
                            <small>{rows?.length}</small>
                        </div>
                        {rows?.map((x) => (
                            <button
                                className="pr-item"
                                key={x.id}
                                aria-pressed={p.id === x.id}
                                onClick={() => select(x.id)}
                            >
                                {x.name}
                                <small>{x.id}</small>
                            </button>
                        ))}
                    </div>
                    <div className="ac-panel">
                        <div className="ac-line">
                            <div>
                                <h2>{p.name}</h2>
                                <small>
                                    {p.id} · Leader {p.leader ?? "未指定"}
                                    {p.leader && !p.available
                                        ? "（不可用）"
                                        : ""}
                                </small>
                            </div>
                            {open && (
                                <button onClick={() => open(p.id)}>
                                    成员与导入 <ArrowRight />
                                </button>
                            )}
                        </div>
                        <div className="ws-info">
                            {descriptions[p.state]}
                            {p.state === "imported"
                                ? " · " + p.issues.length + " 项"
                                : ""}
                        </div>
                        {p.github && <GitHubSource source={p.github} />}
                        {p.issues.map((i) => (
                            <div className="ws-row" key={i.ref}>
                                <div>
                                    <b>{i.title}</b>
                                    <small>{i.ref}</small>
                                    <small>{i.labels.join(" · ")}</small>
                                </div>
                                <div>
                                    {i.priority ?? "建议 " + i.suggestion}
                                    <small>
                                        {i.points === null
                                            ? "点数缺失"
                                            : i.points + " 点"}
                                    </small>
                                </div>
                                <span
                                    className={
                                        "ac-state " +
                                        (p.confirmed === i.ref ? "active" : "")
                                    }
                                >
                                    {p.confirmed === i.ref
                                        ? "已确认演练"
                                        : "未演练"}
                                </span>
                            </div>
                        ))}
                    </div>
                </div>
            )}
        </section>
    );
}

const actions: Record<string, string> = {
    accounts_api: "账号管理",
    catalogue: "项目与成员",
    access_log: "访问审计",
    intake: "任务导入与演练",
    revoke: "撤销访问",
    restore: "恢复访问",
    blocked_login: "登录已禁用",
    authorization_changed: "授权变化",
    usage: "占用与额度",
    tasks: "任务清单",
    project: "项目摘要",
    access: "访问范围",
};
type AuditProps = {
    csrf: string;
    locked: boolean;
    onWriting: (value: boolean) => void;
};
type Target = { actor: string; revoked: boolean };
function Audit({ csrf, locked, onWriting }: AuditProps) {
    const [pending, confirmTarget] = useState<Target>();
    const [message, setMessage] = useState("");
    const [version, reload] = useState(0);
    const [snapshot, setSnapshot] = useState<{
        records: RecordRow[];
        targets: Target[];
    }>();
    const [failed, setFailed] = useState(false);
    useEffect(() => {
        const controller = new AbortController();
        setSnapshot(undefined);
        setFailed(false);
        confirmTarget(undefined);
        fetch("/api/access-log", {
            cache: "no-store",
            redirect: "error",
            signal: controller.signal,
        })
            .then(async (response) => {
                if (!response.ok) throw Error();
                const data = await response.json();
                if (
                    !Array.isArray(data.records) ||
                    !Array.isArray(data.targets ?? [])
                )
                    throw Error();
                if (!controller.signal.aborted) setSnapshot(data);
            })
            .catch(() => {
                if (!controller.signal.aborted) setFailed(true);
            });
        return () => controller.abort();
    }, [version]);
    async function apply(target: Target) {
        onWriting(true);
        confirmTarget(undefined);
        setMessage("");
        try {
            const response = await fetch("/api/access-log", {
                method: "POST",
                redirect: "error",
                headers: {
                    "Content-Type": "application/json",
                    "X-MADK-CSRF": csrf,
                },
                body: JSON.stringify({
                    action: target.revoked ? "restore" : "revoke",
                    target: target.actor,
                }),
            });
            if (response.status === 409) {
                setMessage("状态已变化，请核对最新记录。");
                return;
            }
            if (!response.ok) throw Error();
            const { event } = await response.json();
            if (!Number.isSafeInteger(event)) throw Error();
            setMessage("已提交变更，审计记录 #" + event + "。");
        } catch {
            setMessage("无法确认结果，请先核对访问状态和审计记录。");
        } finally {
            setSnapshot(undefined);
            reload((v) => v + 1);
            onWriting(false);
        }
    }
    const rows = snapshot?.records;
    return (
        <section>
            <div className="ac-line">
                <h1>访问审计</h1>
                <button disabled={locked} onClick={() => reload((v) => v + 1)}>
                    <RefreshCw />
                    刷新
                </button>
            </div>
            {message && <p role="status">{message}</p>}
            {failed ? (
                <p role="alert">读取失败，请核对授权和连接。</p>
            ) : (
                !snapshot && <p>正在核对…</p>
            )}
            {!!snapshot?.targets?.length && (
                <div className="ac-panel">
                    <h2>私网访问控制</h2>
                    <p>仅影响本工作台。恢复后仍需重新登录并通过策略检查。</p>
                    {snapshot.targets.map((t) => (
                        <div className="ws-row" key={t.actor}>
                            <b>{t.actor}</b>
                            <span>{t.revoked ? "已撤销" : "未撤销"}</span>
                            <button
                                disabled={locked || !!pending}
                                onClick={() => confirmTarget(t)}
                            >
                                {t.revoked ? "恢复访问" : "撤销访问"}
                            </button>
                        </div>
                    ))}
                    {pending && (
                        <div className="ws-info">
                            <p>
                                {pending.revoked ? "确认恢复" : "确认撤销"}{" "}
                                {pending.actor}{" "}
                                的访问？该成员的所有工作台会话将结束。
                            </p>
                            <div className="ac-line">
                                <button
                                    disabled={locked}
                                    onClick={() => confirmTarget(undefined)}
                                >
                                    取消
                                </button>
                                <button
                                    disabled={locked}
                                    onClick={() => apply(pending)}
                                >
                                    确认变更
                                </button>
                            </div>
                        </div>
                    )}
                </div>
            )}
            <p>最近 100 条操作与拒绝记录 · 时间为 UTC</p>
            {rows?.length === 0 && <p>暂无可见记录。</p>}
            {!!rows?.length && (
                <div className="ac-panel">
                    {rows.map((r) => (
                        <div key={r.id} className="ws-row">
                            <div>
                                <b>{actions[r.operation] ?? r.operation}</b>
                                <small>
                                    #{r.id} · {r.time}
                                </small>
                            </div>
                            <div>
                                {r.actor ?? "身份未确认"}
                                {r.target && <small>目标 {r.target}</small>}
                            </div>
                            <span
                                className={
                                    "ac-state " +
                                    (r.status < 400 ? "active" : "suspending")
                                }
                            >
                                {r.status}{" "}
                                {r.status < 400
                                    ? "成功"
                                    : r.status === 409
                                      ? "冲突"
                                      : r.status === 403 || r.status === 401
                                        ? "拒绝"
                                        : "未完成"}
                            </span>
                        </div>
                    ))}
                </div>
            )}
        </section>
    );
}

export function Workspace({
    access,
    name,
    csrf,
    leaving,
    logout,
    error,
}: {
    access: Access;
    name: string;
    csrf: string;
    leaving: boolean;
    logout: () => void;
    error: string;
}) {
    const [writing, onWriting] = useState(false);
    const menu = menus[access.role];
    const [tab, setTab] = useState<Tab>(menu[0]);
    const [selected, select] = useState("");
    const admin = access.role === "admin";
    function open(id: string) {
        select(id);
        setTab("projects");
    }
    return (
        <div className="ac-page">
            <div className="ac-bar">
                <div className="ac-line">
                    <div className="ac-brand">
                        <img
                            src={
                                new URL("./mark.svg?no-inline", import.meta.url)
                                    .href
                            }
                            alt=""
                            width="28"
                        />
                        MADK <span>隔离试点</span>
                    </div>
                    <div className="ac-tools">
                        <div>
                            <b>{name}</b>
                            <small>{roles[access.role]}</small>
                        </div>
                        <button disabled={leaving || writing} onClick={logout}>
                            <LogOut />
                            退出 MADK
                        </button>
                    </div>
                </div>
            </div>
            <div className="ac-wrap">
                <div
                    role="navigation"
                    aria-label="工作台"
                    className="pr-nav ws-nav"
                >
                    {menu.map((t) => {
                        const [label, Icon] = tabs[t];
                        return (
                            <button
                                key={t}
                                disabled={leaving || writing}
                                onClick={() => setTab(t)}
                                aria-pressed={tab === t}
                            >
                                <Icon />
                                {label}
                            </button>
                        );
                    })}
                </div>
                {error && <p role="alert">{error}</p>}
                {tab === "accounts" && admin && (
                    <AccountAdmin
                        csrf={csrf}
                        leaving={leaving || writing}
                        onWriting={onWriting}
                    />
                )}
                {tab === "projects" &&
                    (admin ? (
                        <ProjectAdmin
                            selected={selected}
                            select={select}
                            csrf={csrf}
                            leaving={leaving || writing}
                            onWriting={onWriting}
                        />
                    ) : (
                        <section>
                            <h1>我的项目</h1>
                            <p>
                                只读范围由私网授权、项目角色和账号状态共同决定。
                            </p>
                            {!access.projects.length && <p>暂无可见项目。</p>}
                            {access.projects.map((p) => (
                                <div className="ac-panel" key={p.id}>
                                    <div className="ac-line">
                                        <div>
                                            <h2>{p.name}</h2>
                                            <small>
                                                {p.id} · {p.memberCount} 名成员
                                            </small>
                                        </div>
                                        {access.role === "leader" && (
                                            <button
                                                onClick={() => {
                                                    select(p.id);
                                                    setTab("tasks");
                                                }}
                                            >
                                                查看任务
                                            </button>
                                        )}
                                    </div>
                                </div>
                            ))}
                        </section>
                    ))}
                {tab === "usage" && <Usage />}
                {tab === "tasks" && (
                    <Tasks
                        open={admin ? open : undefined}
                        selected={selected}
                        select={select}
                    />
                )}
                {tab === "audit" && admin && (
                    <Audit
                        csrf={csrf}
                        locked={writing || leaving}
                        onWriting={onWriting}
                    />
                )}
            </div>
        </div>
    );
}
