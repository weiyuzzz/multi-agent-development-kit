import { useEffect, useRef, useState } from "react";
import { FolderGit2, Plus, RefreshCw, History, GitBranch } from "lucide-react";
import "./projects.css";

type Project = { id: string; name: string; repos: string[] };
type Command = {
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
type Snapshot = { projects: Project[]; audit: Change[]; version: number };
const verbs = { create: "创建项目", configure: "修改配置" };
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
    return p ? p.name + " · " + p.repos.join("、") : "未创建";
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
    const [draft, setDraft] = useState<Command>();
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
                    <p>{summary(project ?? null)}</p>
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
    csrf,
    leaving,
}: {
    csrf: string;
    leaving: boolean;
}) {
    const [data, setData] = useState<Snapshot>();
    const [message, setMessage] = useState("");
    const [refresh, setRefresh] = useState(0);
    const [busy, setBusy] = useState(true);
    const [edit, setEdit] = useState<Project | null>();
    const [selected, select] = useState("");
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
    async function apply(c: Command) {
        if (!data || busy || leaving) return;
        setEdit(undefined);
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
            <p>仅修改隔离目录，不连接业务仓库或启动派单。</p>
            <div role="status">{busy ? "正在核对记录…" : message}</div>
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
