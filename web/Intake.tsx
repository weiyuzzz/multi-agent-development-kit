import { GitHubSource, type PublicSnapshot } from "./GitHubSource";
import { useRef, useState } from "react";
import { ClipboardList } from "lucide-react";
import "./intake.css";
type Issue = {
    ref: string;
    title: string;
    labels: string[];
    points: number | null;
    priority: string | null;
    suggestion: string | null;
};
type Preview = {
    github?: PublicSnapshot | null;
    mode: string;
    version: number;
    digest: string;
    leader: string | null;
    active: boolean;
    issues: Issue[];
    records: {
        event: string;
        actor: string;
        time: string;
        action: string;
        ref: string | null;
    }[];
};
export function Intake({
    onWriting,
    project,
    csrf,
    locked,
}: {
    project: string;
    onWriting: (value: boolean) => void;
    csrf: string;
    locked: boolean;
}) {
    const [data, setData] = useState<Preview>();
    const [message, setMessage] = useState("");
    const [busy, setBusy] = useState(false);
    const [target, setTarget] = useState<Issue | null>(null);
    const dialog = useRef<HTMLDialogElement>(null);
    const url = "/api/intake/" + encodeURIComponent(project);
    const disabled = locked || busy;
    async function read(): Promise<Preview> {
        const r = await fetch(url, { cache: "no-store", redirect: "error" });
        if (!r.ok) throw Error();
        const d = await r.json();
        if (
            d.mode !== "isolated" ||
            !Array.isArray(d.issues) ||
            !Array.isArray(d.records)
        )
            throw Error();
        return d;
    }
    async function load() {
        setBusy(true);
        setData(undefined);
        setMessage("");
        try {
            setData(await read());
        } catch {
            setMessage(
                "无法预览，请核对权限、仓库绑定和隔离目录的 issues.json。",
            );
        } finally {
            setBusy(false);
        }
    }
    function review(issue: Issue | null) {
        setTarget(issue);
        dialog.current?.showModal();
    }
    async function save() {
        if (!data || disabled) return;
        dialog.current?.close();
        onWriting(true);
        setBusy(true);
        setMessage("");
        const action = target ? "confirm" : "import";
        const ref = target?.ref ?? null;
        try {
            const r = await fetch(url, {
                method: "POST",
                redirect: "error",
                headers: {
                    "Content-Type": "application/json",
                    "X-MADK-CSRF": csrf,
                },
                body: JSON.stringify({ action, ref, digest: data.digest }),
            });
            if (!r.ok && r.status !== 409) throw Error();
            const receipt = await r.json();
            const latest = await read();
            setData(latest);
            if (r.status === 409 || data.digest !== latest.digest) {
                setMessage("来源、项目或确认状态已变化，请重新核对。");
                return;
            }
            const verified = latest.records.some(
                (row) =>
                    row.event === receipt.event &&
                    row.action === action &&
                    row.ref === ref,
            );
            setMessage(
                verified
                    ? "已核实隔离记录，未派单或预留。"
                    : "结果未确认，请重新读取。",
            );
        } catch {
            setData(undefined);
            setMessage("结果未确认，请重新预览并核对记录。");
        } finally {
            onWriting(false);
            setBusy(false);
        }
    }
    return (
        <div className="ac-panel intake">
            <div className="ac-line">
                <h2>
                    <ClipboardList />
                    已有 Issue 导入
                </h2>
                <button disabled={disabled} onClick={load}>
                    {busy ? "核对中…" : data ? "重新预览" : "预览清单"}
                </button>
            </div>
            <p>首次派单仅演练。保留所有者优先级，建议不会写入 GitHub。</p>
            {message && <p aria-live="polite">{message}</p>}
            {data && (
                <>
                    <small>
                        项目 {project} · v{data.version} · {data.issues.length}{" "}
                        项 · Leader {data.leader ?? "未指定"}
                        {data.leader && !data.active ? "（不可用）" : ""}
                    </small>
                    {data.github && <GitHubSource source={data.github} />}
                    <div className="issue-list">
                        {data.issues.map((i) => (
                            <div key={i.ref} className="issue-preview">
                                <div>
                                    <b>{i.title}</b>
                                    <small>{i.ref}</small>
                                    <small>
                                        标签　{i.labels.join(" · ") || "无"}
                                    </small>
                                </div>
                                <div>
                                    点数　{i.points ?? "缺失"}
                                    <small>
                                        所有者优先级　{i.priority ?? "未指定"}
                                    </small>
                                    {i.suggestion && (
                                        <small>
                                            建议　{i.suggestion} ·{" "}
                                            {i.suggestion === "P1"
                                                ? "缺陷"
                                                : "常规待分流"}
                                        </small>
                                    )}
                                </div>
                                {data.records.length === 1 && i.priority && (
                                    <button
                                        disabled={disabled || !data.active}
                                        onClick={() => review(i)}
                                    >
                                        核对首次派单
                                    </button>
                                )}
                            </div>
                        ))}
                    </div>
                    {!data.records.length ? (
                        <button
                            className="ac-primary"
                            disabled={disabled}
                            onClick={() => review(null)}
                        >
                            导入清单
                        </button>
                    ) : (
                        data.records.length === 1 && (
                            <p>
                                仅已明确优先级的 Issue 可演练，需可用的项目
                                Leader。
                            </p>
                        )
                    )}
                    {data.records.map((r) => (
                        <details key={r.event}>
                            <summary>
                                {r.action === "import"
                                    ? "已导入清单"
                                    : "已确认演练 · " + r.ref}
                            </summary>
                            <small>
                                {r.actor} ·{" "}
                                {new Date(r.time).toLocaleString("zh-CN")}
                            </small>
                            <small>事件 ID　{r.event}</small>
                        </details>
                    ))}
                </>
            )}
            {data && (
                <dialog ref={dialog} aria-labelledby="intake-title">
                    <h2 id="intake-title">
                        {target ? "首次派单演练" : "核对导入"}
                    </h2>
                    <p>
                        {project} · v{data.version} · {data.issues.length} 项
                    </p>
                    {data.github && !target && (
                        <p>
                            {data.github.repo} · {data.github.pulls.length}{" "}
                            条开放 PR
                        </p>
                    )}
                    {target && (
                        <>
                            <p>
                                {target.ref} · {target.title} ·{" "}
                                {target.priority}
                            </p>
                            <p>Leader　{data.leader}</p>
                        </>
                    )}
                    <p>仅保存本地隔离记录，不创建派单、预留或租约。</p>
                    <div className="ac-tools">
                        <button onClick={() => dialog.current?.close()}>
                            取消
                        </button>
                        <button
                            className="ac-primary"
                            disabled={disabled}
                            onClick={save}
                        >
                            {target ? "确认演练" : "确认导入"}
                        </button>
                    </div>
                </dialog>
            )}
        </div>
    );
}
