import { Intake } from "./Intake";
import { useEffect, useRef, useState } from "react";
import {
    FolderGit2,
    Plus,
    RefreshCw,
    History,
    Users,
    GitBranch,
} from "lucide-react";
import "./projects.css";

type Project = {
    id: string;
    name: string;
    repos: string[];
    members: Record<string, string>;
    leader: string | null;
};
type Command =
    | MemberCommand
    | {
          action: "create" | "configure";
          project: string;
          name: string;
          repos: string[];
      };
type Change = {
    version: number;
    id: string;
    project: string;
    actor: string;
    time: string;
    action: Command["action"];
    before: Project | null;
    after: Project;
};
type Snapshot = {
    githubSources?: Record<string, string>;
    githubApp?:
        | { state: "absent" | "invalid" | "stale" }
        | {
              state: "observed";
              observed: number;
              repos: Record<string, "match" | "missing" | "review">;
          };
    accounts: Account[];
    projects: Project[];
    audit: Change[];
    version: number;
};
const verbs = {
    add: "添加成员",
    leader: "指定 Leader",
    remove: "移除成员",
    create: "创建项目",
    configure: "修改配置",
};
const url = "/api/registry";

async function read(signal?: AbortSignal): Promise<Snapshot> {
    const r = await fetch(url, {
        cache: "no-store",
        redirect: "error",
        signal,
    });
    if (!r.ok) throw Error();
    const data = await r.json();
    if (
        data.mode !== "isolated" ||
        !Array.isArray(data.projects) ||
        !Array.isArray(data.audit) ||
        !Number.isInteger(data.version)
    )
        throw Error();
    return data;
}

function summary(p: Project | null) {
    return p
        ? p.name +
              " · " +
              p.repos.join("、") +
              " · Leader " +
              (p.leader ?? "未指定") +
              " · 成员 " +
              (Object.entries(p.members)
                  .map(([id, a]) => id + " (" + a + ")")
                  .join("、") || "无")
        : "未创建";
}

type MemberCommand = { project: string; agent: string } & (
    { action: "add"; account: string } | { action: "leader" | "remove" }
);
type Account = {
    account_id: string;
    username: string;
    status: "active" | "suspending" | "suspended" | "removed";
    credential: "unknown";
};
const states = {
    active: "可用",
    suspending: "暂停中",
    suspended: "已暂停",
    removed: "已退役",
};

function AppCoverage({
    snapshot,
    repos,
}: {
    snapshot: Snapshot["githubApp"];
    repos: string[];
}) {
    const labels = {
        match: "符合权限清单",
        missing: "未列入快照",
        review: "权限需复核",
    };
    return (
        <details className="ws-info">
            <summary>GitHub App · 业务仓库授权核对</summary>
            <p>依据管理员提供的权限快照。仅核对清单，不代表实时授权。</p>
            {snapshot?.state === "observed" ? (
                <>
                    <small>
                        观测时间{" "}
                        {new Date(snapshot.observed * 1000).toISOString()} ·
                        刷新项目可重新核对
                    </small>
                    {repos.map((repo) => (
                        <div className="ac-line" key={repo}>
                            <b>{repo}</b>
                            <span>
                                {labels[snapshot.repos[repo] ?? "missing"]}
                            </span>
                        </div>
                    ))}
                </>
            ) : (
                <p>
                    {snapshot?.state === "invalid"
                        ? "快照不可读或格式不正确"
                        : snapshot?.state === "stale"
                          ? "快照已过期，请重新采集"
                          : "未提供权限快照"}
                </p>
            )}
        </details>
    );
}

function Members({
    project: p,
    accounts,
    locked,
    submit,
}: {
    project: Project;
    accounts: Account[];
    locked: boolean;
    submit: (c: Command) => void;
}) {
    const dialog = useRef<HTMLDialogElement>(null);
    const [choice, setChoice] = useState<MemberCommand | null>();
    const available = accounts.filter((a) => a.status === "active");
    const members = Object.entries(p.members);
    function open(next: MemberCommand | null) {
        setChoice(next);
        dialog.current?.showModal();
    }
    function close() {
        dialog.current?.close();
        setChoice(undefined);
    }
    return (
        <div className="ac-panel">
            <div className="ac-line">
                <h2>
                    <Users />
                    项目成员 <small>{members.length}</small>
                </h2>
                <button
                    disabled={locked || !available.length}
                    onClick={() => open(null)}
                >
                    添加成员
                </button>
            </div>
            {!available.length && <p>请先登记可用的隔离账号。</p>}
            {!p.leader && (
                <p>尚未指定 Leader。请先添加成员，再指定一位负责人。</p>
            )}
            {members.map(([agent, id]) => {
                const a = accounts.find((x) => x.account_id === id);
                const leader = p.leader === agent;
                return (
                    <div key={agent} className="pr-member">
                        <div>
                            <b>{agent}</b>
                            <small>
                                {a?.username} · {id}
                            </small>
                        </div>
                        <div>
                            <span
                                className={
                                    leader ? "ac-state active" : "ac-state"
                                }
                            >
                                {leader ? "Leader" : "Worker"}
                            </span>
                            <small>
                                {a ? states[a.status] : "状态未知"} · 凭据未核验
                            </small>
                        </div>
                        {!leader ? (
                            <div className="ac-tools">
                                <button
                                    disabled={locked || a?.status !== "active"}
                                    onClick={() =>
                                        open({
                                            action: "leader",
                                            agent,
                                            project: p.id,
                                        })
                                    }
                                >
                                    {p.leader ? "交接 Leader" : "指定 Leader"}
                                </button>
                                <button
                                    disabled={locked}
                                    onClick={() =>
                                        open({
                                            action: "remove",
                                            agent,
                                            project: p.id,
                                        })
                                    }
                                >
                                    移除
                                </button>
                            </div>
                        ) : (
                            <small>移除前需先交接</small>
                        )}
                    </div>
                );
            })}
            <dialog
                ref={dialog}
                onCancel={close}
                aria-labelledby="member-title"
            >
                <h2 id="member-title">
                    {choice ? "确认" + verbs[choice.action] : "添加成员"}
                </h2>
                <p>
                    {p.name} · {p.id}
                </p>
                {choice ? (
                    <>
                        <p>成员　{choice.agent}</p>
                        <p>
                            账号　
                            {choice.action === "add"
                                ? choice.account
                                : p.members[choice.agent]}
                        </p>
                        <p>
                            {choice.action === "leader"
                                ? (p.leader
                                      ? p.leader + " 将转为 Worker，"
                                      : "") +
                                  choice.agent +
                                  " 将成为唯一 Leader。"
                                : choice.action === "remove"
                                  ? "仅移除该项目中的成员关系，保留全局账号。"
                                  : "以 Worker 身份加入项目，不授予执行权。"}
                        </p>
                    </>
                ) : (
                    <form
                        id="member-add"
                        onSubmit={(e) => {
                            e.preventDefault();
                            const form = new FormData(e.currentTarget);
                            setChoice({
                                action: "add",
                                project: p.id,
                                agent: String(form.get("agent")),
                                account: String(form.get("account")),
                            });
                        }}
                    >
                        <label>
                            关联账号
                            <select name="account" required>
                                {available.map((a) => (
                                    <option
                                        key={a.account_id}
                                        value={a.account_id}
                                    >
                                        {a.username} · {a.account_id}
                                    </option>
                                ))}
                            </select>
                        </label>
                        <label>
                            成员 ID
                            <input
                                required
                                name="agent"
                                pattern="[A-Za-z0-9][A-Za-z0-9_.\-]{0,63}"
                                maxLength={64}
                                placeholder="项目内唯一，如 cloud-01"
                            />
                        </label>
                    </form>
                )}
                <div className="ac-tools">
                    <button onClick={close}>取消</button>
                    {choice ? (
                        <button
                            className="ac-primary"
                            disabled={locked}
                            onClick={() => {
                                close();
                                submit(choice);
                            }}
                        >
                            确认变更
                        </button>
                    ) : (
                        <button
                            className="ac-primary"
                            form="member-add"
                            type="submit"
                        >
                            核对成员
                        </button>
                    )}
                </div>
            </dialog>
        </div>
    );
}

function Editor({
    project,
    close,
    submit,
}: {
    project?: Project;
    close: () => void;
    submit: (c: Command) => void;
}) {
    const ref = useRef<HTMLDialogElement>(null);
    const [draft, setDraft] = useState<Exclude<Command, MemberCommand>>();
    const [error, setError] = useState("");
    useEffect(() => {
        ref.current?.showModal();
    }, []);
    return (
        <dialog ref={ref} onCancel={close} aria-labelledby="pr-edit">
            <h2 id="pr-edit">
                {draft ? "确认变更" : project ? "修改配置" : "创建项目"}
            </h2>
            {draft ? (
                <>
                    <p>项目 ID　{draft.project}</p>
                    <small>变更前</small>
                    <p>
                        {project
                            ? project.name + " · " + project.repos.join("、")
                            : "未创建"}
                    </p>
                    <small>变更后</small>
                    <p>
                        {draft.name} · {draft.repos.join("、")}
                    </p>
                </>
            ) : null}
            <form
                id="pr-config"
                hidden={!!draft}
                onSubmit={(e) => {
                    e.preventDefault();
                    const form = new FormData(e.currentTarget);
                    const repos = String(form.get("repos"))
                        .trim()
                        .split(/\s+/)
                        .map((r) => r.toLowerCase());
                    const name = String(form.get("name")).trim();
                    if (
                        !name ||
                        repos.length > 4 ||
                        new Set(repos).size !== repos.length ||
                        repos.some(
                            (r) =>
                                !/^[a-z0-9][a-z0-9-]{0,38}\/[a-z0-9_][a-z0-9_.-]{0,99}$/.test(
                                    r,
                                ),
                        )
                    ) {
                        setError("请填写名称和 1 至 4 个不同的 owner/repo。");
                        return;
                    }
                    setError("");
                    setDraft({
                        action: project ? "configure" : "create",
                        project: String(form.get("id")),
                        name,
                        repos,
                    });
                }}
            >
                <label>
                    项目 ID
                    <input
                        name="id"
                        required
                        readOnly={!!project}
                        defaultValue={project?.id}
                        maxLength={64}
                        pattern="[A-Za-z0-9][A-Za-z0-9_.\-]{0,63}"
                        placeholder="如 atlas"
                    />
                </label>
                <label>
                    项目名称
                    <input
                        name="name"
                        required
                        maxLength={80}
                        defaultValue={project?.name}
                    />
                </label>
                <label>
                    业务仓库
                    <textarea
                        name="repos"
                        required
                        rows={4}
                        placeholder="team/web"
                        defaultValue={project?.repos.join("\n")}
                    />
                </label>
                <small>每行一个 owner/repo，最多 4 个。</small>
                {error && <p role="alert">{error}</p>}
            </form>
            <div className="ac-tools">
                <button onClick={close}>取消</button>
                {draft ? (
                    <>
                        <button onClick={() => setDraft(undefined)}>
                            返回编辑
                        </button>
                        <button
                            className="ac-primary"
                            onClick={() => submit(draft)}
                        >
                            确认保存
                        </button>
                    </>
                ) : (
                    <button
                        form="pr-config"
                        type="submit"
                        className="ac-primary"
                    >
                        核对配置
                    </button>
                )}
            </div>
        </dialog>
    );
}

export function ProjectAdmin({
    onWriting,
    selected,
    select,
    csrf,
    leaving,
}: {
    selected: string;
    select: (id: string) => void;
    onWriting: (value: boolean) => void;
    csrf: string;
    leaving: boolean;
}) {
    const [data, setData] = useState<Snapshot>();
    const [message, setMessage] = useState("");
    const [refresh, setRefresh] = useState(0);
    const [busy, setBusy] = useState(true);
    const [edit, setEdit] = useState<Project | null>();

    const current =
        data?.projects.find((p) => p.id === selected) ?? data?.projects[0];
    useEffect(() => {
        const controller = new AbortController();
        const alive = () => !controller.signal.aborted;
        setBusy(true);
        setMessage("");
        setData(undefined);
        read(controller.signal)
            .then((d) => {
                if (alive()) setData(d);
            })
            .catch(() => {
                if (alive()) setMessage("无法读取项目，请核对权限和连接。");
            })
            .finally(() => {
                if (alive()) setBusy(false);
            });
        return () => controller.abort();
    }, [refresh]);
    const [syncing, setSyncing] = useState("");
    const [generation, setGeneration] = useState(0);
    async function sync(project: string) {
        if (!data || busy || leaving) return;
        setBusy(true);
        setSyncing(project);
        onWriting(true);
        setMessage("");
        try {
            const response = await fetch(
                "/api/github-import/" + encodeURIComponent(project),
                {
                    method: "POST",
                    redirect: "error",
                    headers: {
                        "Content-Type": "application/json",
                        "X-MADK-CSRF": csrf,
                    },
                    body: JSON.stringify(data.version),
                },
            );
            const next = await read();
            setData(next);
            setGeneration((n) => n + 1);
            if (response.status === 409) {
                setMessage("项目已变更，请核对仓库绑定后重试。");
                return;
            }
            if (!response.ok || !next.projects.some((p) => p.id === project))
                throw Error();
            const result = await response.json();
            select(project);
            setMessage(
                project +
                    " · 已读取 " +
                    result.issues +
                    " 条 Issue、" +
                    result.pulls +
                    " 条 PR。请在下方预览清单，确认变更后导入。",
            );
        } catch {
            setMessage(
                "读取未确认，请检查 GitHub App 安装授权、仓库绑定和网络。旧快照不代表最新数据。",
            );
        } finally {
            setSyncing("");
            setBusy(false);
            onWriting(false);
        }
    }
    async function apply(c: Command) {
        if (!data || busy || leaving) return;
        setEdit(undefined);
        onWriting(true);
        setBusy(true);
        setMessage("");
        try {
            const r = await fetch(url, {
                method: "POST",
                redirect: "error",
                headers: {
                    "Content-Type": "application/json",
                    "X-MADK-CSRF": csrf,
                },
                body: JSON.stringify({ ...c, version: data.version }),
            });
            if (!r.ok && r.status !== 409) throw Error();
            const receipt = await r.json();
            const next = await read();
            setData(next);
            select(c.project);
            if (r.status === 409) {
                setMessage(
                    "版本或状态冲突，已重新读取。请核对最新记录后再操作。",
                );
                return;
            }
            const verified =
                receipt.version === data.version + 1 &&
                next.version >= receipt.version &&
                next.audit.some(
                    (a) =>
                        a.version === receipt.version &&
                        a.id === receipt.event &&
                        a.action === c.action &&
                        a.project === c.project,
                );
            setMessage(
                verified
                    ? "已核实" + verbs[c.action] + " · v" + receipt.version
                    : "未找到对应记录，请核对日志。",
            );
        } catch {
            setData(undefined);
            setMessage("结果未确认，请重新读取并核对审计，避免重复提交。");
        } finally {
            onWriting(false);
            setBusy(false);
        }
    }
    const locked = busy || leaving;
    return (
        <section className="pr-main">
            <div className="ac-line">
                <h1>项目管理</h1>
                <div className="ac-tools">
                    <button
                        disabled={locked}
                        onClick={() => setRefresh((n) => n + 1)}
                    >
                        <RefreshCw />
                        重新读取
                    </button>
                    <button
                        className="ac-primary"
                        disabled={locked || !data}
                        onClick={() => setEdit(null)}
                    >
                        <Plus />
                        创建项目
                    </button>
                </div>
            </div>
            {data?.githubSources ? (
                <section className="pr-sources" aria-label="GitHub App 仓库">
                    <h2>从 GitHub 导入</h2>
                    <p>
                        每次读取时核验授权。仅保存到本机，不回写仓库，不启动派单。
                    </p>
                    {Object.entries(data.githubSources).map(([id, repo]) => (
                        <div key={id} className="ac-line">
                            <span>{repo}</span>
                            <button
                                disabled={locked}
                                onClick={() => sync(id)}
                                aria-label={"读取 " + repo}
                            >
                                {syncing === id
                                    ? "读取中…"
                                    : data.projects.some((p) => p.id === id)
                                      ? "刷新清单"
                                      : "创建项目并读取"}
                            </button>
                        </div>
                    ))}
                </section>
            ) : (
                <p>仅修改隔离目录，不连接业务仓库或启动派单。</p>
            )}
            <div role="status">
                {busy
                    ? syncing
                        ? "正在核验 GitHub 授权并读取开放条目…"
                        : "正在核对记录…"
                    : message}
            </div>
            {data && (
                <div className="ac-grid pr-grid">
                    <div className="ac-panel">
                        <div className="ac-line">
                            <h2>
                                <FolderGit2 />
                                项目列表
                            </h2>
                            <small>{data.projects.length}</small>
                        </div>
                        {data.projects.map((p) => (
                            <button
                                className="pr-item"
                                disabled={locked}
                                key={p.id}
                                aria-pressed={current?.id === p.id}
                                onClick={() => select(p.id)}
                            >
                                {p.name}
                                <small>{p.id}</small>
                            </button>
                        ))}
                        {!current && <p>创建项目后即可配置仓库。</p>}
                    </div>
                    {current && (
                        <div className="pr-detail">
                            <div className="ac-panel">
                                <div className="ac-line">
                                    <div>
                                        <h2>{current.name}</h2>
                                        <small>{current.id}</small>
                                    </div>
                                    <button
                                        disabled={locked}
                                        onClick={() => setEdit(current)}
                                    >
                                        修改配置
                                    </button>
                                </div>
                                {current.repos.map((r) => (
                                    <div key={r} className="pr-repo">
                                        <GitBranch />
                                        {r}
                                    </div>
                                ))}
                            </div>
                            {!data.githubSources?.[current.id] && (
                                <AppCoverage
                                    key={"coverage:" + current.id}
                                    snapshot={data.githubApp}
                                    repos={current.repos}
                                />
                            )}
                            <Intake
                                onWriting={onWriting}
                                key={
                                    current.id +
                                    "-" +
                                    data.version +
                                    "-" +
                                    generation
                                }
                                project={current.id}
                                locked={locked}
                                csrf={csrf}
                            />
                            <Members
                                key={current.id}
                                project={current}
                                accounts={data.accounts}
                                locked={locked}
                                submit={apply}
                            />
                            <div className="ac-panel">
                                <div className="ac-line">
                                    <h2>
                                        <History />
                                        最近变更
                                    </h2>
                                    <small>全局 v{data.version}</small>
                                </div>
                                {data.audit
                                    .filter((a) => a.project === current.id)
                                    .map((a) => (
                                        <details key={a.id}>
                                            <summary>
                                                {verbs[a.action] ?? "成员变更"}{" "}
                                                · v{a.version}　{a.actor}
                                                <small>
                                                    {new Date(
                                                        a.time,
                                                    ).toLocaleString("zh-CN")}
                                                </small>
                                            </summary>
                                            <p>变更前　{summary(a.before)}</p>
                                            <p>变更后　{summary(a.after)}</p>
                                            <small>事件 ID　{a.id}</small>
                                        </details>
                                    ))}
                                {!data.audit.some(
                                    (a) => a.project === current.id,
                                ) && <p>最近 20 条记录中没有本项目的变更。</p>}
                            </div>
                        </div>
                    )}
                </div>
            )}
            {edit !== undefined && (
                <Editor
                    project={edit ?? undefined}
                    close={() => setEdit(undefined)}
                    submit={apply}
                />
            )}
        </section>
    );
}
