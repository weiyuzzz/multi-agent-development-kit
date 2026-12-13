import { useEffect, useRef, useState, type ReactNode } from "react";
import { ArrowLeft, FileInput } from "lucide-react";
import Ajv2020 from "ajv/dist/2020";
import addFormats from "ajv-formats";
import schema from "../schemas/public-progress/snapshot.schema.json";
import "./progress.css";

type Item = {
    number: number;
    title: string;
    updated_at: string;
    state: "open";
    head_sha?: string;
};
type Snapshot = {
    repository: string;
    status: "fresh" | "stale" | "unknown";
    complete: boolean;
    stale: boolean;
    observed_at: string | null;
    last_attempt_at: string | null;
    error_code: string | null;
    issues: Item[] | null;
    pull_requests: Item[] | null;
    issue_count: number | null;
    pr_count: number | null;
};
const validate = addFormats(
    new Ajv2020({ strict: false, strictNumbers: true, ownProperties: true }),
).compile<Snapshot>(schema);
const ttl = 300000;

function parse(raw: string) {
    const data: unknown = JSON.parse(raw);
    if (!validate(data)) throw new Error();
    const now = Date.now();
    const attempt =
        data.last_attempt_at === null ? null : Date.parse(data.last_attempt_at);
    if (attempt !== null && (!Number.isFinite(attempt) || attempt > now))
        throw new Error();
    if (data.status === "unknown") return data;
    const observed = Date.parse(data.observed_at!);
    if (
        !Number.isFinite(observed) ||
        observed > now ||
        attempt === null ||
        (data.complete
            ? attempt > observed || data.error_code !== null
            : attempt < observed || !data.error_code)
    )
        throw new Error();
    if (
        data.issues?.length !== data.issue_count ||
        data.pull_requests?.length !== data.pr_count
    )
        throw new Error();
    const seen = new Set<number>();
    for (const item of [...data.issues, ...data.pull_requests]) {
        const updated = Date.parse(item.updated_at);
        if (
            !Number.isSafeInteger(item.number) ||
            seen.has(item.number) ||
            !item.title.trim() ||
            !Number.isFinite(updated) ||
            updated > observed
        )
            throw new Error();
        seen.add(item.number);
    }
    return data;
}
function stamp(time: string | null) {
    return time ? time.slice(0, 19).replace("T", " ") : "未知";
}

function List({ name, items }: { name: string; items: Item[] | null }) {
    return (
        <section>
            <h2>
                开放 {name} <span>{items?.length ?? "未知"}</span>
            </h2>
            {items === null ? (
                <p>暂无可用记录</p>
            ) : items.length === 0 ? (
                <p>快照中没有开放的 {name}。</p>
            ) : (
                <ul>
                    {items.map((item) => (
                        <li key={item.number}>
                            <span className="gpNumber">#{item.number}</span>
                            <div>
                                <bdi>{item.title}</bdi>
                                {item.head_sha && (
                                    <div className="gpSha">
                                        HEAD <code>{item.head_sha}</code>
                                    </div>
                                )}
                            </div>
                            <time dateTime={item.updated_at}>
                                更新于 {stamp(item.updated_at)}
                            </time>
                        </li>
                    ))}
                </ul>
            )}
        </section>
    );
}

export function ProgressView({
    dark,
    mode,
    leave,
}: {
    dark: boolean;
    mode: ReactNode;
    leave: () => void;
}) {
    const [view, setView] = useState<Snapshot>();
    const [error, setError] = useState("");
    const [local, setLocal] = useState(false);
    const [asking, setAsking] = useState(false);
    const password = useRef<HTMLInputElement>(null);
    const active = useRef<AbortController | null>(null);
    const allowed =
        location.protocol === "http:" &&
        location.hostname === "127.0.0.1" &&
        !!location.port;
    useEffect(() => {
        function cancel() {
            if (password.current) password.current.value = "";
            active.current?.abort();
            setAsking(false);
        }
        window.addEventListener("pagehide", cancel);
        return () => {
            window.removeEventListener("pagehide", cancel);
            active.current?.abort();
        };
    }, []);
    const [busy, setBusy] = useState(false);
    const [expired, setExpired] = useState(false);
    const file = useRef<HTMLInputElement>(null);
    useEffect(() => {
        if (!view?.observed_at || view.stale) return;
        const deadline = Date.parse(view.observed_at) + ttl;
        const timer = setTimeout(
            () => setExpired(true),
            Math.max(0, deadline - Date.now()),
        );
        return () => clearTimeout(timer);
    }, [view]);
    async function load(input?: File) {
        if (busy || active.current) return;
        const controller = new AbortController();
        active.current = controller;
        setBusy(true);
        setError("");
        const timeout = window.setTimeout(() => controller.abort(), 10000);
        try {
            let bytes: ArrayBuffer;
            if (input) {
                bytes = await input.arrayBuffer();
            } else {
                const field = password.current;
                if (!allowed || !field) return;
                setAsking(false);
                if (!/^[A-Za-z0-9_-]{43}$/.test(field.value)) {
                    field.value = "";
                    setError("刷新失败。请使用本次演示的临时授权。");
                    return;
                }
                const request = fetch(
                    location.origin + "/v1/projects/madk/progress",
                    {
                        headers: { Authorization: "Bearer " + field.value },
                        credentials: "omit",
                        cache: "no-store",
                        mode: "same-origin",
                        redirect: "error",
                        referrerPolicy: "no-referrer",
                        signal: controller.signal,
                    },
                );
                field.value = "";
                const response = await request;
                if (response.status === 403) {
                    setError(
                        "刷新失败（403）。授权已过期、已撤销或无权访问，请在本机终端重新授权。",
                    );
                    return;
                }
                if (response.status !== 200) throw new Error();
                bytes = await response.arrayBuffer();
            }
            controller.signal.throwIfAborted();
            const data = parse(
                new TextDecoder("utf-8", { fatal: true }).decode(bytes),
            );
            setExpired(
                !!data.observed_at &&
                    Date.now() - Date.parse(data.observed_at) >= ttl,
            );
            setView(data);
            setLocal(!input);
        } catch {
            setError(
                input
                    ? "无法导入。请检查 JSON 格式、仓库、数量、编号和时间。"
                    : "刷新失败。请检查本机服务是否可用，以及返回的快照格式是否正确。",
            );
        } finally {
            window.clearTimeout(timeout);
            active.current = null;
            setBusy(false);
        }
    }
    const stale = view?.stale || expired;
    return (
        <div className={"gp" + (dark ? " dark" : "")}>
            <nav>
                <button onClick={leave}>
                    <ArrowLeft />
                    返回模拟工作台
                </button>
                {mode}
            </nav>
            <div role="main" className="gpMain">
                <div className="gpHeading">
                    <h1>GitHub 进度</h1>
                    <input
                        hidden
                        ref={file}
                        type="file"
                        accept=".json,application/json"
                        onChange={(e) => {
                            const f = e.target.files?.[0];
                            e.target.value = "";
                            if (f) void load(f);
                        }}
                    />
                    <div className="gpActions">
                        {" "}
                        <button
                            autoFocus
                            className="gpImport"
                            disabled={busy || asking}
                            onClick={() => file.current?.click()}
                        >
                            <FileInput />
                            {view ? "更换快照" : "导入快照"}
                        </button>
                        <button
                            disabled={!allowed || busy || asking}
                            onClick={() => setAsking(true)}
                        >
                            从本机刷新
                        </button>
                    </div>
                </div>
                <p>
                    文件仅在浏览器内读取。本机刷新只读取缓存，不触发 GitHub
                    同步。
                </p>
                {!allowed && (
                    <p>
                        本机刷新仅限通过 http://127.0.0.1:端口 打开的演示页面。
                    </p>
                )}
                {asking && (
                    <div className="gpAuth">
                        <label htmlFor="gpPassword">临时演示授权</label>
                        <p id="gpHelp">
                            仅输入终端提供的 operator 测试授权，签发后 60
                            秒内有效。切勿输入真实密码或 GitHub 令牌。
                        </p>
                        <div className="gpActions">
                            <input
                                id="gpPassword"
                                ref={password}
                                type="password"
                                autoComplete="off"
                                autoFocus
                                aria-describedby="gpHelp"
                                onKeyDown={(e) => {
                                    if (
                                        e.key === "Enter" &&
                                        !e.nativeEvent.isComposing
                                    )
                                        void load();
                                    if (e.key === "Escape") setAsking(false);
                                }}
                            />
                            <button onClick={() => void load()}>
                                确认刷新
                            </button>
                            <button onClick={() => setAsking(false)}>
                                取消
                            </button>
                        </div>
                    </div>
                )}
                {busy && <p aria-live="polite">读取中…</p>}
                {error && (
                    <p role="alert">
                        {error}
                        {view && "仍显示上次有效结果。"}
                    </p>
                )}
                {!view ? (
                    <div className="gpIntro">
                        <h2>选择进度快照</h2>
                        <p>
                            请导入 weiyuzzz/multi-agent-development-kit 的
                            snapshot v1 JSON 文件，查看开放的 Issue 和 PR。
                        </p>
                    </div>
                ) : (
                    <>
                        <div className="gpMeta" aria-live="polite">
                            <div>
                                <b>{view.repository}</b>
                                <span className="gpSource">
                                    {local
                                        ? "来源：本机缓存"
                                        : "来源：本地文件"}
                                </span>
                                <strong className={stale ? "gpOld" : "gpNew"}>
                                    {view.status === "unknown"
                                        ? "状态未知"
                                        : stale
                                          ? "已过期 · 历史快照"
                                          : "近期快照"}
                                </strong>
                            </div>
                            <div>
                                <span>观测时间　{stamp(view.observed_at)}</span>
                                <span>
                                    最近尝试　{stamp(view.last_attempt_at)}
                                </span>
                                <span>时间均为 UTC</span>
                            </div>
                            {view.status === "unknown" ? (
                                <p>没有完整快照，无法确认开放数量。</p>
                            ) : !view.complete ? (
                                <p>最近同步未完成，以下为上次完整记录。</p>
                            ) : null}
                            {view.error_code && (
                                <p>
                                    诊断代码　<code>{view.error_code}</code>
                                </p>
                            )}
                        </div>
                        <List name="PR" items={view.pull_requests} />
                        <List name="Issue" items={view.issues} />
                    </>
                )}
            </div>
        </div>
    );
}
