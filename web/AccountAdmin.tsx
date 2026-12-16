import { Usage } from "./Usage";
import { ProjectAdmin } from "./ProjectAdmin";
import { useEffect, useRef, useState } from "react";
import {
    Activity,
    Plus,
    RefreshCw,
    LogOut,
    Users,
    Search,
    X,
    ShieldCheck,
} from "lucide-react";
import "./accounts.css";

const statusNames = {
    active: "可用",
    suspending: "暂停中",
    suspended: "已暂停",
    removed: "已退役",
};
const verbs = {
    register: "登记",
    suspend: "暂停",
    finalize: "完成暂停",
    restore: "恢复",
    retire: "退役",
};
const impact = {
    register: "登记后可用于隔离测试，不会授予项目访问权限。",
    suspend: "阻止新工作，保留执行中的租约。需要核实所有项目后才能完成暂停。",
    finalize: "需独立对账记录确认所有项目均无未释放的租约。",
    restore: "重新允许新工作。不会自动恢复旧任务。",
    retire: "需确认所有项目均无租约和成员关系。退役后不可恢复，历史记录继续保留。",
};
type Action = keyof typeof verbs;
type Account = {
    account_id: string;
    platform: string;
    platform_account_id: string;
    username: string;
    status: keyof typeof statusNames;
};
type Audit = {
    id: string;
    version: number;
    action: Action;
    account_id: string;
    time: string;
    actor: string;
};
type Snapshot = {
    version: number;
    mode: "isolated";
    accounts: Account[];
    audit: Audit[];
};
type Choice = { action: Action; row: Omit<Account, "status"> };
type Props = {
    name: string;
    csrf: string;
    logout: () => void;
    leaving: boolean;
    error: string;
};
const actions: Record<Account["status"], Action[]> = {
    active: ["suspend"],
    suspending: ["finalize"],
    suspended: ["restore", "retire"],
    removed: [],
};
const endpoint = "/api/accounts";

function Editor({
    row,
    close,
    stage,
    submit,
}: {
    submit: () => void;
    row?: Choice;
    close: () => void;
    stage: (choice: Choice) => void;
}) {
    const ref = useRef<HTMLDialogElement>(null);
    useEffect(() => {
        ref.current?.showModal();
    }, []);
    return (
        <dialog ref={ref} aria-labelledby="account-action" onCancel={close}>
            <div className="ac-line">
                <h2 id="account-action">
                    {row ? "确认" + verbs[row.action] : "登记账号"}
                </h2>
                <button onClick={close} aria-label="关闭">
                    <X />
                </button>
            </div>
            {row ? (
                <>
                    <p>
                        <b>{row.row.username}</b> · {row.row.account_id}
                    </p>
                    <p>
                        {row.row.platform} / {row.row.platform_account_id}
                    </p>
                    <p>{impact[row.action]}</p>
                </>
            ) : (
                <form
                    id="register"
                    onSubmit={(event) => {
                        event.preventDefault();
                        const form = new FormData(event.currentTarget);
                        const value = (k: string) => String(form.get(k)).trim();
                        stage({
                            action: "register",
                            row: {
                                account_id: value("account_id"),
                                platform: value("platform"),
                                platform_account_id: value(
                                    "platform_account_id",
                                ),
                                username: value("username"),
                            },
                        });
                    }}
                >
                    <p>仅填写隔离测试标识，请勿输入密码或令牌。</p>
                    {Object.entries({
                        account_id: "账号 ID",
                        username: "显示名",
                        platform: "平台",
                        platform_account_id: "平台账号 ID",
                    }).map(([key, label]) => {
                        const id = ["account_id", "platform"].includes(key);
                        return (
                            <label key={key}>
                                {label}
                                <input
                                    name={key}
                                    placeholder={
                                        key === "platform"
                                            ? "例如 claude-code"
                                            : undefined
                                    }
                                    required
                                    autoComplete="off"
                                    maxLength={id ? 64 : 80}
                                    pattern={
                                        id
                                            ? "[A-Za-z0-9][A-Za-z0-9_.\\-]{0,63}"
                                            : ".*\\S.*"
                                    }
                                    title={
                                        id
                                            ? "以字母或数字开头，可包含点、下划线和短横线"
                                            : "请输入有效名称"
                                    }
                                />
                            </label>
                        );
                    })}
                </form>
            )}
            <div className="ac-tools">
                <button onClick={close}>取消</button>
                {row ? (
                    <button className="ac-primary" onClick={submit}>
                        确认{verbs[row.action]}
                    </button>
                ) : (
                    <button
                        className="ac-primary"
                        type="submit"
                        form="register"
                    >
                        核对信息
                    </button>
                )}
            </div>
        </dialog>
    );
}

export function AccountAdmin({ name, csrf, logout, leaving, error }: Props) {
    const [tab, setTab] = useState("accounts");
    const [data, setData] = useState<Snapshot>();
    const [message, setMessage] = useState("");
    const [busy, setBusy] = useState(true);
    const [search, setSearch] = useState("");
    const [edit, setEdit] = useState(false);
    const [choice, setChoice] = useState<Choice>();
    const [refresh, setRefresh] = useState(0);
    const close = () => {
        setEdit(false);
        setChoice(undefined);
    };
    function reload() {
        close();
        setRefresh((v) => v + 1);
    }
    useEffect(() => {
        const controller = new AbortController();
        setBusy(true);
        setMessage("");
        read(controller.signal)
            .then((value) => {
                if (!controller.signal.aborted) setData(value);
            })
            .catch(() => {
                if (!controller.signal.aborted) {
                    setData(undefined);
                    setMessage("无法核对账号，请检查授权和连接后刷新。");
                }
            })
            .finally(() => {
                if (!controller.signal.aborted) setBusy(false);
            });
        return () => controller.abort();
    }, [refresh]);
    async function read(signal?: AbortSignal): Promise<Snapshot> {
        const response = await fetch(endpoint, {
            cache: "no-store",
            redirect: "error",
            signal,
        });
        if (!response.ok) throw Error();
        const state = await response.json();
        if (
            state.mode !== "isolated" ||
            !Array.isArray(state.accounts) ||
            !Array.isArray(state.audit) ||
            !Number.isInteger(state.version)
        )
            throw Error();
        return state;
    }
    async function apply() {
        if (!data || !choice || busy) return;
        const { action, row } = choice;
        close();
        setBusy(true);
        setMessage("");
        try {
            const response = await fetch(endpoint, {
                method: "POST",
                redirect: "error",
                headers: {
                    "Content-Type": "application/json",
                    "X-MADK-CSRF": csrf,
                },
                body: JSON.stringify({
                    action,
                    version: data.version,
                    ...(action === "register"
                        ? row
                        : { account_id: row.account_id }),
                }),
            });
            if (!response.ok && response.status !== 409) throw Error();
            const receipt = await response.json();
            const latest = await read();
            setData(latest);
            if (response.status === 409) {
                setMessage(
                    receipt.error === "reconciliation"
                        ? "等待独立对账。请核对所有项目，并让运维人员确认记录。"
                        : "版本或账号状态冲突。已重新读取，请核对后再操作。",
                );
                return;
            }
            const verified =
                latest.version >= receipt.version &&
                receipt.version === data.version + 1 &&
                latest.audit.some(
                    (a) =>
                        a.id === receipt.event &&
                        a.version === receipt.version &&
                        a.action === action &&
                        a.account_id === row.account_id,
                );
            setMessage(
                verified
                    ? "已核实" + verbs[action] + "记录 · v" + receipt.version
                    : "尚未核实写入，请先刷新核对审计记录。",
            );
        } catch {
            setData(undefined);
            setMessage(
                "操作结果未确认。请刷新核对授权、账号和审计记录，避免重复提交。",
            );
        } finally {
            setBusy(false);
        }
    }
    const rows = data?.accounts.filter((a) =>
        [a.account_id, a.platform, a.username, a.platform_account_id]
            .join(" ")
            .toLowerCase()
            .includes(search.trim().toLowerCase()),
    );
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
                        />{" "}
                        MADK <span>隔离试点</span>
                    </div>
                    <div className="ac-tools">
                        <b>{name}</b>
                        <button disabled={leaving || busy} onClick={logout}>
                            <LogOut />
                            退出 MADK
                        </button>
                    </div>
                </div>
            </div>
            <div className="ac-wrap">
                <div role="navigation" aria-label="管理范围" className="pr-nav">
                    <button
                        disabled={busy || leaving}
                        aria-pressed={tab === "accounts"}
                        onClick={() => {
                            if (tab !== "accounts") {
                                setTab("accounts");
                                reload();
                            }
                        }}
                    >
                        账号
                    </button>
                    <button
                        disabled={busy || leaving}
                        aria-pressed={tab === "projects"}
                        onClick={() => {
                            setData(undefined);
                            setTab("projects");
                        }}
                    >
                        项目
                    </button>
                    <button
                        disabled={busy || leaving}
                        aria-pressed={tab === "usage"}
                        onClick={() => {
                            setData(undefined);
                            setTab("usage");
                        }}
                    >
                        占用与额度
                    </button>
                </div>
                {error && <p role="alert">{error}</p>}
                {tab === "usage" ? (
                    <Usage />
                ) : tab === "projects" ? (
                    <ProjectAdmin csrf={csrf} leaving={leaving} />
                ) : (
                    <>
                        <div className="ac-line">
                            <div>
                                <div className="ac-caption">
                                    <ShieldCheck />
                                    全局管理员
                                </div>
                                <h1>账号管理</h1>
                            </div>
                            <div className="ac-tools">
                                <button
                                    onClick={reload}
                                    disabled={busy || leaving}
                                >
                                    <RefreshCw />
                                    刷新
                                </button>
                                <button
                                    className="ac-primary"
                                    disabled={busy || leaving || !data}
                                    onClick={() => setEdit(true)}
                                >
                                    <Plus />
                                    登记账号
                                </button>
                            </div>
                        </div>
                        <p>
                            仅管理隔离账号。此处的操作不会改变真实
                            Worker、派单或租约。
                        </p>

                        <div role="status">
                            {busy ? "正在核对记录…" : message}
                        </div>
                        {data && (
                            <div className="ac-grid">
                                <div className="ac-panel">
                                    <div className="ac-line">
                                        <h2>
                                            <Users />
                                            账号列表{" "}
                                            <small>
                                                {data.accounts.length}
                                            </small>
                                        </h2>
                                        <label className="ac-search">
                                            <Search />
                                            <input
                                                aria-label="搜索账号"
                                                placeholder="搜索名称、平台或 ID"
                                                value={search}
                                                onChange={(e) =>
                                                    setSearch(e.target.value)
                                                }
                                            />
                                        </label>
                                    </div>
                                    {!rows?.length && (
                                        <p className="ac-empty">
                                            {data.accounts.length
                                                ? "没有匹配的账号"
                                                : "暂无账号，点击「登记账号」开始。"}
                                        </p>
                                    )}
                                    {rows?.map((a) => (
                                        <div
                                            className="ac-row"
                                            key={a.account_id}
                                        >
                                            <div>
                                                <b>{a.username}</b>
                                                <small>{a.account_id}</small>
                                            </div>
                                            <div>
                                                {a.platform}
                                                <small>
                                                    {a.platform_account_id}
                                                </small>
                                            </div>
                                            <span
                                                className={
                                                    "ac-state " + a.status
                                                }
                                            >
                                                {statusNames[a.status]}
                                            </span>
                                            <div className="ac-tools">
                                                {actions[a.status].map(
                                                    (action) => (
                                                        <button
                                                            disabled={
                                                                busy || leaving
                                                            }
                                                            key={action}
                                                            onClick={() => {
                                                                setChoice({
                                                                    action,
                                                                    row: a,
                                                                });
                                                                setEdit(true);
                                                            }}
                                                        >
                                                            {verbs[action]}
                                                        </button>
                                                    ),
                                                )}
                                            </div>
                                        </div>
                                    ))}
                                </div>
                                <div className="ac-panel">
                                    <div className="ac-line">
                                        <h2>
                                            <Activity />
                                            最近操作
                                        </h2>
                                        <small>版本 v{data.version}</small>
                                    </div>
                                    {!data.audit.length && (
                                        <p className="ac-empty">暂无变更记录</p>
                                    )}
                                    {data.audit.map((a) => (
                                        <details key={a.id}>
                                            <summary>
                                                {verbs[a.action]} ·{" "}
                                                {a.account_id}
                                                <small>
                                                    v{a.version} · {a.actor} ·{" "}
                                                    {new Date(
                                                        a.time,
                                                    ).toLocaleString("zh-CN")}
                                                </small>
                                            </summary>
                                            <small>事件 ID　{a.id}</small>
                                        </details>
                                    ))}
                                </div>
                            </div>
                        )}
                        {edit && (
                            <Editor
                                row={choice}
                                close={close}
                                stage={setChoice}
                                submit={apply}
                            />
                        )}
                    </>
                )}{" "}
            </div>
        </div>
    );
}
