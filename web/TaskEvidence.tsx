import type { ReactNode } from "react";
import { ciNames } from "./Business";
import { linkedPull } from "./evidence";
import type { Project } from "./Workbench";

type Task = Project["assignments"][number];

export function localTime(value?: string | null) {
    return value && Number.isFinite(Date.parse(value))
        ? new Date(value).toLocaleString()
        : "未知";
}
export function Facts({ rows }: { rows: [string, ReactNode][] }) {
    return (
        <dl className="wbFacts">
            {rows.map(([key, value]) => (
                <div key={key}>
                    <dt>{key}</dt>
                    <dd>{value}</dd>
                </div>
            ))}
        </dl>
    );
}

function PullEvidence({ task, project }: { task: Task; project: Project }) {
    const e = task.evidence!;
    if (!e.pull) return <p>未找到与交付仓库匹配的 PR 地址。</p>;
    if (e.report !== "matched")
        return <p>报告未核实，无法确认关联 PR 和 CI。</p>;
    const pull = linkedPull(e, project.business);
    const url = "https://github.com/" + e.repository + "/pull/" + e.pull;
    const matched = pull && pull.head_sha === e.checkpoint;
    return (
        <div className="wbPull">
            <a href={url} target="_blank" rel="noopener noreferrer">
                PR #{e.pull} {pull && <bdi>{pull.title}</bdi>} ↗
            </a>
            {matched ? (
                <a
                    href={url + "/checks"}
                    target="_blank"
                    rel="noopener noreferrer"
                >
                    HEAD 与交付一致 · CI {ciNames[pull.ci]} ↗
                </a>
            ) : (
                <p>
                    {pull ? (
                        <>
                            HEAD 已变化，交付版本的 CI 未知。当前 HEAD{" "}
                            <code>{pull.head_sha}</code>
                        </>
                    ) : (
                        "开放清单未覆盖此 PR，合并状态与 CI 未知。"
                    )}
                </p>
            )}
        </div>
    );
}

export function TaskEvidence({
    task: t,
    project,
    related,
}: {
    task: Task;
    project: Project;
    related: (task: Task) => ReactNode;
}) {
    const e = t.evidence;
    if (!e || t.status === "reserved") return null;
    const session = project.sessions.find(
        (s) => s.session_id === t.session_id && s.agent_id === t.agent_id,
    );
    const stopped =
        session?.status === "ended" || session?.control_status === "stopped";
    const released = t.lease_status === "released" && e.released_by && session;
    const handoff = e.kind === "handoff";
    const matched = e.report === "matched";
    const previous = project.assignments.find(
        (r) =>
            r.assignment_id === e.previous &&
            r.evidence?.next === t.assignment_id,
    );
    const next = project.assignments.find(
        (r) =>
            r.assignment_id === e.next &&
            r.evidence?.previous === t.assignment_id,
    );
    const rows: [string, ReactNode][] = [];
    if (e.branch) rows.push(["分支", <code>{e.branch}</code>]);
    if (e.kind) {
        rows.push(["记录时间", localTime(e.reported_at)]);
        if (handoff) rows.push(["交接编号", e.handoff_id ?? "未知"]);
        rows.push([
            matched ? "已推送 SHA" : "事件 SHA",
            e.checkpoint ? (
                <a
                    href={
                        "https://github.com/" +
                        e.repository +
                        "/commit/" +
                        e.checkpoint
                    }
                    target="_blank"
                    rel="noopener noreferrer"
                >
                    <code>{e.checkpoint}</code>
                </a>
            ) : (
                <strong>缺少完整 SHA</strong>
            ),
        ]);
        rows.push([
            "项目报告",
            matched
                ? "与事件一致"
                : e.report === "missing"
                  ? "当前版本缺少报告"
                  : e.report === "unavailable"
                    ? "未能读取"
                    : e.report === "mismatch"
                      ? "字段或摘要不符"
                      : "证据不完整",
        ]);
        if (matched) {
            rows.push([
                "报告内容",
                `${e.files ?? "未知"} 个文件 · ${e.tests ?? "未知"} 条测试记录`,
            ]);
            if (handoff)
                rows.push([
                    "待处理",
                    `${e.remaining ?? "未知"} 项剩余工作 · ${e.blockers ?? "未知"} 个阻塞`,
                ]);
        }
    }
    if (e.lease_id) rows.push(["租约编号", <code>{e.lease_id}</code>]);
    if (e.started_at) rows.push(["开始时间", localTime(e.started_at)]);
    rows.push([
        "停工确认",
        released
            ? e.released_by + " 已确认 " + t.session_id
            : stopped
              ? "会话已停止，待 Leader 确认"
              : "未见 Leader 确认",
    ]);
    rows.push([
        "释放记录",
        released ? (
            <>
                {localTime(e.released_at)}
                {e.release_id && <small>{e.release_id}</small>}
            </>
        ) : (
            "未见匹配的释放事件"
        ),
    ]);
    return (
        <>
            {previous && (
                <>
                    <h4>原派单 · {previous.agent_id}</h4>
                    {related(previous)}
                </>
            )}
            <h4>{handoff ? "交接核查" : "交付核查"}</h4>
            <small>交付仓库 · {e.repository}</small>
            <Facts rows={rows} />
            {!e.kind && <p>暂无交付或交接报告。</p>}
            {e.kind === "delivery" && (
                <PullEvidence task={t} project={project} />
            )}
            {handoff && (
                <>
                    <h4>接手人{next && " · " + next.agent_id}</h4>
                    {next ? (
                        related(next)
                    ) : (
                        <p>
                            {e.transfer_conflict
                                ? "派单历史冲突，无法确认接手人。"
                                : "未找到可核实的后续派单。"}
                        </p>
                    )}
                </>
            )}
            {(e.kind || stopped) && !released && (
                <p className="wbCaution">释放待核实。请核对原会话和检查点。</p>
            )}
        </>
    );
}
