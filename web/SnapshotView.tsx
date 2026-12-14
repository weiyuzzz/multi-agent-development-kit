import { useRef, useState, type ReactNode } from "react";
import { ArrowLeft, FileInput, LockKeyhole } from "lucide-react";
import Ajv2020 from "ajv/dist/2020";
import addFormats from "ajv-formats";
import schema from "../schemas/monitoring/response.schema.json";
import "./snapshot.css";

const states = {
    idle: "空闲",
    checking: "核对中",
    running: "运行中",
    retrying: "重试中",
    blocked: "受阻",
    unknown: "未知",
    checkpointed: "已保存检查点",
};
type Worker = {
    project_id: string;
    agent_id: string;
    heartbeat_at: string | null;
    availability: "online" | "offline" | "unknown";
    freshness: "fresh" | "stale" | "unknown";
    assignment_id: string | null;
    host?: {
        observed_at: string | null;
        stale_after_seconds: number | null;
        online_status: "online" | "unknown" | "stopped";
        accepting: boolean;
        stop_requested: boolean;
        execution_state: keyof typeof states;
        current: { task_id: string } | null;
        reserved: { task_id: string } | null;
    };
};
type Snapshot = {
    resource: string;
    project_id: string;
    as_of: string;
    data: Worker[];
};
const validate = addFormats(
    new Ajv2020({ strict: false, strictNumbers: true, ownProperties: true }),
).compile<Snapshot>(schema);

function time(value: string | null) {
    return value ? value.replace("T", " ").replace("Z", "") : "未知";
}

// Keep the protocol's six fractional digits when checking the strict deadline.
function micros(utc: string) {
    const [whole, fraction = ""] = utc.slice(0, -1).split(".");
    return (
        BigInt(Date.parse(whole + "Z")) * 1000n +
        BigInt(fraction.padEnd(6, "0"))
    );
}
function observation(w: Worker, at: string) {
    const h = w.host;
    const beat = w.heartbeat_at && micros(w.heartbeat_at);
    const now = micros(at);
    const observed = h?.observed_at && micros(h.observed_at);
    const limit = h?.stale_after_seconds;
    const trusted =
        typeof beat === "bigint" &&
        beat <= now &&
        (!h ||
            (typeof observed === "bigint" &&
                beat <= observed &&
                observed <= now &&
                limit &&
                Number.isFinite(limit)));
    const age = typeof beat === "bigint" ? Number(now - beat) / 1e6 : null;
    const stale =
        w.freshness === "stale" ||
        (trusted && age !== null && (limit ? age > limit : age >= 300));
    if (h?.online_status === "stopped") return ["已停止", "muted"];
    if (stale) return ["未知 · 心跳过期", "warning"];
    if (
        !trusted ||
        w.freshness !== "fresh" ||
        (h && h.online_status !== "online")
    )
        return ["未知", "muted"];
    if (w.availability === "online") return ["当时在线", "good"];
    return [w.availability === "offline" ? "离线" : "未知", "muted"];
}

function RecordRow({ row, at }: { row: Worker; at: string }) {
    const [label, tone] = observation(row, at);
    const host = row.host;
    return (
        <article>
            <div className="snapHeading">
                <h2>{row.agent_id}</h2>
                <strong className={tone}>{label}</strong>
            </div>
            <dl>
                <div>
                    <dt>最后心跳 · UTC</dt>
                    <dd>{time(row.heartbeat_at)}</dd>
                </div>
                <div>
                    <dt>心跳期限</dt>
                    <dd>
                        {host
                            ? host.stale_after_seconds
                                ? host.stale_after_seconds + " 秒"
                                : "未知"
                            : "300 秒"}
                    </dd>
                </div>
                <div>
                    <dt>最后执行状态</dt>
                    <dd>
                        {host
                            ? "上次记录为" + states[host.execution_state]
                            : "未知"}
                    </dd>
                </div>
                <div>
                    <dt>当时接单开关</dt>
                    <dd>
                        {host ? (host.accepting ? "开启" : "关闭") : "未知"}
                    </dd>
                </div>
            </dl>
            <div className="snapTrail">
                {host ? (
                    <>
                        <span>来源观测 · UTC　{time(host.observed_at)}</span>
                        <span>上次任务　{host.current?.task_id ?? "无"}</span>
                        <span>预留任务　{host.reserved?.task_id ?? "无"}</span>
                        {host.stop_requested &&
                            host.online_status !== "stopped" && (
                                <span>已请求停止</span>
                            )}
                    </>
                ) : (
                    <span>分配编号　{row.assignment_id ?? "无"}</span>
                )}
            </div>
        </article>
    );
}

export function SnapshotView({
    dark,
    mode,
    leave,
}: {
    dark: boolean;
    mode: ReactNode;
    leave: () => void;
}) {
    const [project, setProject] = useState("");
    const [snapshot, setSnapshot] = useState<Snapshot>();
    const [error, setError] = useState("");
    const [busy, setBusy] = useState(false);
    const picker = useRef<HTMLInputElement>(null);

    async function load(file: File) {
        setBusy(true);
        setError("");
        try {
            if (file.size > 2 ** 20)
                return setError("文件超过 1 MiB，请选择更小的快照。");
            const data: unknown = JSON.parse(
                new TextDecoder("utf-8", { fatal: true }).decode(
                    await file.arrayBuffer(),
                ),
            );
            if (!validate(data) || data.resource !== "workers")
                return setError("格式不符，请选择监控 v1 的执行者响应。");
            if (
                data.project_id !== project.trim() ||
                data.data.some((w) => w.project_id !== data.project_id)
            )
                return setError("项目 ID 不匹配，请核对文件和预期项目。");
            if (
                new Set(data.data.map((w) => w.agent_id)).size !==
                data.data.length
            )
                return setError("存在重复的执行者编号，请核对快照。");
            const times = [
                data.as_of,
                ...data.data.flatMap((w) => [
                    w.heartbeat_at,
                    w.host?.observed_at,
                ]),
            ];
            if (times.some((t) => t && !Number.isFinite(Date.parse(t))))
                return setError("快照中的时间无效。");
            setSnapshot(data);
        } catch {
            setError("文件读取失败，请检查 JSON 格式和 UTF-8 编码。");
        } finally {
            setBusy(false);
        }
    }

    return (
        <div className={"snapshot" + (dark ? " dark" : "")}>
            <nav>
                <img
                    src={new URL("./mark.svg?no-inline", import.meta.url).href}
                    alt="MADK"
                    width="28"
                />
                <button onClick={leave}>
                    <ArrowLeft />
                    返回工作台
                </button>
                {mode}
            </nav>
            <div className="snapBody" role="main">
                <h1>
                    本地快照{" "}
                    <span>
                        <LockKeyhole />
                        只读
                    </span>
                </h1>
                <p>仅在本机读取，不上传。离开此页即清除快照。</p>
                <div className="snapForm">
                    <label>
                        预期项目 ID
                        <input
                            autoFocus
                            placeholder="输入项目 ID"
                            value={project}
                            disabled={busy}
                            onChange={(e) => {
                                setProject(e.target.value);
                                setError("");
                            }}
                        />
                    </label>
                    <input
                        hidden
                        type="file"
                        accept=".json,application/json"
                        ref={picker}
                        onChange={(e) => {
                            const file = e.target.files?.[0];
                            e.target.value = "";
                            if (file) void load(file);
                        }}
                    />
                    <button
                        disabled={!project.trim() || busy}
                        onClick={() => picker.current?.click()}
                    >
                        <FileInput />
                        {busy
                            ? "读取中…"
                            : snapshot
                              ? "更换文件"
                              : "选择 JSON 文件"}
                    </button>
                </div>
                {error && (
                    <p role="alert">
                        {error}
                        {snapshot && " 仍显示上次成功导入的快照。"}
                    </p>
                )}
                {snapshot ? (
                    <>
                        <div className="snapMeta" aria-live="polite">
                            <h2>项目　{snapshot.project_id}</h2>
                            <span>快照时间 · UTC　{time(snapshot.as_of)}</span>
                        </div>
                        <p className="snapNote">
                            仅反映快照时的状态。心跳过期后，无法确认任务是否仍在执行或租约是否已释放。
                        </p>
                        <h2 className="snapCount">
                            执行者记录　{snapshot.data.length}
                        </h2>
                        {snapshot.data.length === 0 && (
                            <p>这份快照中没有执行者记录。</p>
                        )}
                        {snapshot.data.map((w) => (
                            <RecordRow
                                key={w.agent_id}
                                row={w}
                                at={snapshot.as_of}
                            />
                        ))}
                    </>
                ) : (
                    <p className="snapEmpty">
                        请输入项目 ID，再选择单个执行者列表快照（workers，最多 1
                        MiB）。
                    </p>
                )}
            </div>
        </div>
    );
}
