import {
    createContext,
    useContext,
    useEffect,
    useState,
    type ReactNode,
} from "react";
import type { Project } from "./Workbench";

const statusText = {
    pending: "等待私人终端确认",
    cancelled: "已取消",
    expired: "请求已过期",
    interrupted: "已核实本轮中断",
    started: "已核实新轮次启动",
    accepted: "Codex 已接收，尚未核实执行结果",
    verified: "写入已回读",
    unverified: "结果未核实，请先检查实际记录，勿重复提交",
};
type Receipt = {
    request_id: string;
    action: keyof typeof actions;
    status: keyof typeof statusText;
    evidence?: string;
};
type BoundTurn = {
    agent: string;
    assignment: string;
    session: string;
    turn: string;
    ticket: string;
    paused: boolean;
};
export type Management = {
    quota: boolean;
    receipt: Receipt | null;
    control?: BoundTurn | null;
};
const Proposals = createContext<{
    control?: BoundTurn | null;
    feedback: ReactNode;
    blocked: boolean;
    pending: boolean;
    refresh: () => Promise<void>;
    send: (body: Record<string, unknown>) => Promise<void>;
} | null>(null);
const actions = {
    pause: "暂停派单",
    resume: "恢复派单",
    quota: "登记额度",
    turn_pause: "暂停任务",
    turn_resume: "继续任务",
    turn_append: "追加指令",
};

export function Controls({
    children,
    project: p,
    page,
    session,
    refresh,
    disabled,
}: {
    children: ReactNode;
    project: Project;
    page: number;
    session: () => string;
    refresh: () => Promise<void>;
    disabled: boolean;
}) {
    const [busy, setBusy] = useState(false);
    const [notice, setNotice] = useState("");
    const [agent, choose] = useState("");
    const [percent, setPercent] = useState("");
    const [invalidReset, setInvalidReset] = useState(false);
    const [reset, setReset] = useState("");
    const [local, setLocal] = useState<Receipt | null>(null);
    const admin = p.management;
    useEffect(() => {
        if (admin?.receipt?.request_id === local?.request_id) setLocal(null);
    }, [admin?.receipt?.request_id, local?.request_id]);
    if (!admin) return children;
    const receipt =
        admin.receipt?.request_id === local?.request_id
            ? admin.receipt
            : (local ?? admin.receipt);
    const blocked = disabled || busy || receipt?.status === "pending";
    const members = p.workers.filter((w) => w.membership === "enabled");
    const action = p.paused ? "resume" : "pause";
    async function send(body: Record<string, unknown>) {
        if (blocked || !session()) return;
        const key = session();
        setBusy(true);
        setNotice("");
        try {
            const res = await fetch("/v1/workbench/proposals", {
                method: "POST",
                headers: {
                    "X-MADK-Session": key,
                    "Content-Type": "application/json",
                },
                credentials: "omit",
                referrerPolicy: "no-referrer",
                mode: "same-origin",
                redirect: "error",
                body: JSON.stringify({ ...body, revision: p.revision }),
                signal: AbortSignal.timeout(10000),
            });
            if (res.status !== 202) throw Error();
            const next = await res.json();
            if (key !== session()) return;
            setLocal(next);
            if (body.action === "quota") {
                setPercent("");
                setReset("");
            }
            await refresh();
        } catch {
            setNotice("请求状态未确认，请刷新核对版本、配对与待处理请求。");
        } finally {
            setBusy(false);
        }
    }
    const feedback = (
        <>
            {receipt && (
                <section className="wbReceipt" role="status">
                    <b>
                        {actions[receipt.action]} · {statusText[receipt.status]}
                    </b>
                    <p>
                        请求编号 <code>{receipt.request_id}</code>
                        {receipt.evidence && (
                            <>
                                {" "}
                                · 回执 <code>{receipt.evidence}</code>
                            </>
                        )}
                    </p>
                    {receipt.status === "pending" && (
                        <p>
                            请在提交后 120 秒内
                            {receipt.action === "quota" && "且在额度重置前"}
                            ，于启动器终端输入 <code>apply</code>
                            ，逐项核对后输入请求编号，其他输入取消。随后刷新查看结果。
                        </p>
                    )}
                </section>
            )}
            {notice && <p role="alert">{notice}</p>}
        </>
    );
    return (
        <Proposals.Provider
            value={{
                control: admin.control,
                feedback,
                blocked,
                send,
                refresh,
                pending: receipt?.status === "pending",
            }}
        >
            {feedback}
            {page === 1 && (
                <section className="wbAdmin">
                    <h2>调度管理</h2>
                    <p>
                        只修改新派单开关。已有任务和租约保持原状。每笔操作都需要终端确认。
                    </p>
                    <button
                        disabled={blocked || p.paused == null}
                        onClick={() => send({ action })}
                    >
                        申请{actions[action]}
                    </button>
                </section>
            )}
            {page === 6 && admin.quota && (
                <section className="wbAdmin">
                    <h2>登记账号额度</h2>
                    <p>
                        按成员映射到本机已登记账号。同一账号的成员共享读数。重置时间采用浏览器本地时区。
                    </p>
                    {members.length === 0 ? (
                        <p>没有已启用的成员，暂时无法登记额度。</p>
                    ) : (
                        <form
                            onSubmit={(e) => {
                                e.preventDefault();
                                const date = new Date(reset);
                                if (
                                    !Number.isFinite(date.getTime()) ||
                                    date.getTime() <= Date.now()
                                ) {
                                    setInvalidReset(true);
                                    return;
                                }
                                void send({
                                    action: "quota",
                                    agent,
                                    remaining: Number(percent),
                                    reset_at: date.toISOString(),
                                });
                            }}
                        >
                            <label>
                                成员
                                <select
                                    required
                                    value={agent}
                                    onChange={(e) => choose(e.target.value)}
                                >
                                    <option value="">选择成员</option>
                                    {members.map((w) => (
                                        <option key={w.agent_id}>
                                            {w.agent_id}
                                        </option>
                                    ))}
                                </select>
                            </label>
                            <label>
                                剩余百分比
                                <input
                                    type="number"
                                    min="0"
                                    max="100"
                                    required
                                    value={percent}
                                    onChange={(e) => setPercent(e.target.value)}
                                />
                            </label>
                            <label>
                                重置时间
                                <input
                                    required
                                    type="datetime-local"
                                    value={reset}
                                    aria-invalid={invalidReset}
                                    aria-describedby={
                                        invalidReset ? "reset-error" : undefined
                                    }
                                    onChange={(e) => {
                                        setInvalidReset(false);
                                        setReset(e.target.value);
                                    }}
                                />
                            </label>
                            <button disabled={blocked}>申请登记额度</button>
                            {invalidReset && (
                                <p id="reset-error" role="alert">
                                    请选择未来的重置时间。
                                </p>
                            )}
                        </form>
                    )}
                </section>
            )}
            {children}
        </Proposals.Provider>
    );
}

export function TurnPanel({
    assignment,
    session,
    agent,
}: {
    assignment?: string;
    session?: string;
    agent: string;
}) {
    const proposals = useContext(Proposals);
    if (!proposals || proposals.control === undefined) return null;
    const { control, feedback, blocked, send, refresh } = proposals;
    if (!control)
        return (
            <div className="wbTurn">
                {feedback}
                <p>本机控制未就绪，请核对 Codex 轮次与派单。</p>
                <button onClick={refresh}>刷新状态</button>
            </div>
        );
    if (
        control.agent !== agent ||
        (assignment !== undefined
            ? control.assignment !== assignment
            : control.session !== session)
    )
        return null;
    return (
        <div className="wbTurn">
            <div className="wbLine">
                <h4>本机 Codex · {control.paused ? "已中断" : "运行中"}</h4>
                <button onClick={refresh}>刷新状态</button>
            </div>
            <small>
                终端绑定 ·{" "}
                {assignment
                    ? "会话 " + control.session
                    : "派单 " + control.assignment}
            </small>
            <small>轮次 {control.turn}</small>
            {feedback}
            <TurnForm
                key={control.ticket + String(proposals.pending)}
                control={control}
                blocked={blocked}
                send={send}
            />
        </div>
    );
}

function TurnForm({
    control,
    blocked,
    send,
}: {
    control: BoundTurn;
    blocked: boolean;
    send: (body: Record<string, unknown>) => Promise<void>;
}) {
    const [text, setText] = useState("");
    const binding = { turn: control.turn, ticket: control.ticket };
    const action = control.paused ? "turn_resume" : "turn_pause";
    return (
        <>
            <p>
                {control.paused
                    ? "继续将在原线程开启新一轮，可能消耗额度。"
                    : "暂停会中断当前轮次，已完成的操作不会撤销。"}
                每次申请都需在私人终端确认。
            </p>
            <button
                disabled={blocked}
                onClick={() => send({ ...binding, action })}
            >
                {control.paused ? "申请继续任务" : "申请暂停任务"}
            </button>
            {!control.paused && (
                <form
                    onSubmit={(e) => {
                        e.preventDefault();
                        if (!blocked && text.trim())
                            void send({
                                ...binding,
                                action: "turn_append",
                                message: text.trim(),
                            });
                    }}
                >
                    <label htmlFor="turn-instruction">追加指令</label>
                    <input
                        id="turn-instruction"
                        type="text"
                        maxLength={500}
                        autoComplete="off"
                        placeholder="请勿输入凭证或密钥"
                        value={text}
                        disabled={blocked}
                        onChange={(e) => setText(e.target.value)}
                    />
                    <div className="wbLine">
                        <small>{text.length} / 500</small>
                        <button disabled={blocked || !text.trim()}>
                            申请追加指令
                        </button>
                    </div>
                </form>
            )}
        </>
    );
}

export function LeaseReview({
    project: p,
    inspectTask,
}: {
    project: Project;
    inspectTask: (id: string) => void;
}) {
    const [query, search] = useState("");
    const pending = p.assignments.filter(
        (t) =>
            t.lease_status !== "released" &&
            ["active", "handed_off", "blocked"].includes(t.status),
    );
    const rows = pending
        .map((t) => {
            const flags = [];
            if (t.agent_id === p.leader) flags.push("当前 Leader 持单");
            if (
                pending.filter(
                    (r) => r.agent_id === t.agent_id && r.status === "active",
                ).length > 1
            )
                flags.push("多条活跃派单");
            if (
                t.status === "active" &&
                t.evidence?.kind === "delivery" &&
                t.evidence.report === "matched"
            )
                flags.push("已交付，待核实释放");
            if (t.evidence?.kind && !t.evidence.checkpoint)
                flags.push("缺少完整 SHA");
            if (t.evidence?.kind && t.evidence.report !== "matched")
                flags.push("报告待核实");
            const session = p.sessions.find(
                (s) =>
                    s.agent_id === t.agent_id && s.session_id === t.session_id,
            );
            if (
                session?.status === "ended" ||
                session?.control_status === "stopped"
            )
                flags.push("会话已停止，未见释放");
            else if (!session || session.status === "unknown")
                flags.push("会话状态未知");
            if (t.status === "handed_off") flags.push("交接待核实");
            if (
                !p.workers.some(
                    (w) =>
                        w.agent_id === t.agent_id && w.membership === "enabled",
                )
            )
                flags.push("无启用的 Worker 记录");
            return { t, flags };
        })
        .filter(({ t, flags }) =>
            [t.issue_ref, t.agent_id, t.assignment_id, t.session_id, ...flags]
                .join(" ")
                .toLowerCase()
                .includes(query.trim().toLowerCase()),
        )
        .sort((a, b) => b.flags.length - a.flags.length);
    return (
        <section>
            <h2>待核对记录 · {rows.length}</h2>
            <p>
                此处仅列出没有明确释放证据的派单。请核对交付、停工回执和租约事件。未知状态不代表仍在执行。
            </p>
            <div className="tools">
                <input
                    aria-label="搜索租约"
                    placeholder="成员、Issue 或异常原因"
                    value={query}
                    onChange={(e) => search(e.target.value)}
                />
            </div>
            {rows.map(({ t, flags }) => (
                <details key={t.assignment_id}>
                    <summary>
                        <span>
                            {t.issue_ref}
                            <bdi className="wbTaskTitle">
                                {flags.join(" · ") || "待核对租约"}
                            </bdi>
                        </span>
                        <small>{t.agent_id}</small>
                    </summary>
                    <p>
                        派单 {t.assignment_id} · {t.status}
                    </p>
                    <p>
                        会话 {t.session_id ?? "未绑定"} · 租约 {t.lease_status}
                    </p>
                    <button
                        className="wbInspectLease"
                        onClick={() => inspectTask(t.assignment_id)}
                    >
                        查看任务详情
                    </button>
                </details>
            ))}
            {!rows.length && <p>没有匹配记录</p>}
        </section>
    );
}
