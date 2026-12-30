const reasons = {
    docs: "按局部文档修改估算",
    module: "按单模块修改和回归估算",
    integration: "按跨模块接口联调估算",
    environments: "按多环境联调估算",
    review: "请人工核对范围和点数",
    split: "请先拆分成果，再逐项估算",
    inactive: "暂缓或已替代，跳过估算",
    provided: "",
};

export type Issue = {
    ref: string;
    title: string;
    labels: string[];
    points: number | null;
    priority: string | null;
    suggestion: string | null;
    planning?: {
        labels: string[];
        points: number | null;
        basis: keyof typeof reasons;
    };
};

export function IssuePlanning({ issue }: { issue: Issue }) {
    const plan = issue.planning;
    const priority = issue.priority === null && issue.suggestion;
    const reason = plan && issue.points === null && reasons[plan.basis];
    return (
        <div className="issue-planning">
            <div>所有者优先级 {issue.priority ?? "未指定"}</div>
            <small>点数 {issue.points ?? "缺失"}</small>
            {(priority || !!plan?.labels.length || reason) && (
                <div className="issue-hints">
                    {priority && (
                        <div>
                            建议优先级 {priority} ·{" "}
                            {priority === "P1" ? "缺陷" : "常规待分流"}
                        </div>
                    )}
                    {!!plan?.labels.length && (
                        <div>建议标签 {plan.labels.join(" · ")}</div>
                    )}
                    {plan && reason && (
                        <>
                            {plan.points !== null && (
                                <div>建议点数 {plan.points}</div>
                            )}
                            <small>{reason}</small>
                        </>
                    )}
                </div>
            )}
        </div>
    );
}
