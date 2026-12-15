import type { ReactNode } from "react";
import { ciNames } from "./Business";
import { issueUrl } from "./recordLabels";
import { commentLabel, linkedPull, successor } from "./evidence";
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
    if (t.status === "reserved") return null;
    if (!e) return <p>缺少派单证据，交付和释放记录未知。</p>;
    const session = project.sessions.find(
        (s) => s.session_id === t.session_id && s.agent_id === t.agent_id,
    );
    const stopped =
        session?.status === "ended" || session?.control_status === "stopped";
    const released = t.lease_status === "released" && e.released_by && session;
    const handoff = e.kind === "handoff";
    const matched = e.report === "matched";
    const origin = project.assignments.find(
        (r) =>
            r.assignment_id === e.previous &&
            r.evidence?.next === t.assignment_id,
    );
    const previous =
        origin && successor(origin, project) === t ? origin : undefined;
    const next = successor(t, project);
    const issue = issueUrl(t.issue_ref);
    const rows: [string, ReactNode][] = [];
    rows.push(["分支", e.branch ? <code>{e.branch}</code> : "未知"]);
    if (handoff)
        rows.push([
            "原派单",
            t.agent_id + " · " + (session?.session_id ?? "会话未知"),
        ]);
    if (e.kind) {
        rows.push(["事件写入", localTime(e.reported_at)]);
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
        if (handoff) {
            rows.push(["报告时间", localTime(e.written_at)]);
            rows.push([
                "Issue 评论",
                issue && e.comment === "matched" ? (
                    <a
                        href={issue + "#issuecomment-" + e.comment_id}
                        target="_blank"
                        rel="noopener noreferrer"
                    >
                        {commentLabel(e)} ↗
                    </a>
                ) : (
                    commentLabel(e)
                ),
            ]);
        }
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
    rows.push(["租约编号", e.lease_id ? <code>{e.lease_id}</code> : "未知"]);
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
            {(e.kind || stopped) && !released && (
                <p className="wbCaution">释放待核实。请核对原会话和检查点。</p>
            )}
            {previous && (
                <>
                    <h4>原派单 · {previous.agent_id}</h4>
                    {related(previous)}
                </>
            )}
            {handoff && (
                <>
                    <h4>接手人{next && " · " + next.agent_id}</h4>
                    {next ? (
                        <>
                            {related(next)}
                            <p>仅确认派单，是否开工请核对接手会话。</p>
                        </>
                    ) : (
                        <p>
                            {!matched
                                ? "项目报告未核实，无法确认接手人。"
                                : e.transfer_conflict
                                  ? "派单历史冲突，无法确认接手人。"
                                  : "未找到可核实的后续派单。"}
                        </p>
                    )}
                </>
            )}
            <h4>{handoff ? "交接核查" : "交付核查"}</h4>
            <small>交付仓库 · {e.repository}</small>
            <Facts rows={rows} />
            {!e.kind && <p>暂无交付或交接报告。</p>}
            {e.kind === "delivery" && (
                <PullEvidence task={t} project={project} />
            )}
        </>
    );
}
