export const agents = [
    "Atlas",
    "Nova",
    "Echo",
    "Orion",
    "Luna",
    "Pixel",
    "Sage",
    "Vega",
    "Iris",
    "Bolt",
];
export const projects = ["星云商城", "数据中台", "协作空间", "智能客服"];
export const held = (s: string) => !["已终止", "已交付", "已预留"].includes(s);
export const clock = () => new Date().toTimeString().slice(0, 8);
export function demo() {
    const tasks = [
        "重构订单结算流程",
        "优化实时指标查询",
        "实现文档协同编辑",
        "接入多轮对话上下文",
        "修复支付回调重试机制",
        "补充数据导出测试",
        "同步工作区权限",
        "优化知识库索引",
        "升级购物车组件",
        "完善报表筛选",
        "调整邀请链接有效期",
        "增加语义检索缓存",
    ].map((name, i) => ({
        name,
        id: 248 - i,
        p: i % 4,
        a: i % 8,
        update: [
            "运行单元测试",
            "分析查询计划",
            "已推送检查点",
            "等待权限审批",
            "验证重试机制",
            "等待交接",
            "等待心跳",
            "连接中断",
            "提交审查",
            "测试失败",
            "尚未开始",
            "尚未开始",
        ][i],
        file:
            [
                "checkout",
                "metrics",
                "document",
                "context",
                "payment",
                "export",
                "permissions",
                "index",
                "cart",
                "report",
                "invite",
                "cache",
            ][i] + ".ts",
        state:
            i < 5
                ? "执行中"
                : i === 5
                  ? "待交接"
                  : i < 8
                    ? "待确认"
                    : i < 10
                      ? "已交付"
                      : "已预留",
        health: [
            "在线",
            "在线",
            "在线",
            "在线",
            "在线",
            "已过期",
            "未知",
            "已断开",
            "已结束",
            "已结束",
            "未启动",
            "未启动",
        ][i],
        beat:
            [
                "3 秒前",
                "7 秒前",
                "12 秒前",
                "6 秒前",
                "9 秒前",
                "32 分钟前",
                "未知",
                "1 小时前",
            ][i] || "—",
        priority: ["P0", "P1", "P1", "P2"][i % 4],
        approval:
            (
                {
                    0: "合并请求",
                    5: "任务交接",
                    3: "权限变更",
                    9: "测试豁免",
                } as Record<number, string>
            )[i] || "",
        decision: "",
        attempt: 1,
        commands: [] as {
            id: string;
            text: string;
            worker: string;
            via: string;
            sensitive: boolean;
            acknowledged: boolean;
            synced: boolean;
        }[],
        history: [] as string[],
    }));
    return {
        tasks,
        accounts: agents.map((name, i) => ({
            name,
            status: "启用",
            quota: [82, 64, null, 35, 92, 17, null, 61, 73, 50][i],
        })),
        paused: [] as number[],
        logs: tasks.slice(0, 5).map((t, i) => ({
            p: t.p,
            time: "14:32:0" + (8 - i),
            agent: agents[i],
            msg: [
                "已完成订单校验模块，正在运行单元测试",
                "查询计划分析完成，开始优化索引",
                "已推送协同编辑检查点",
                "等待管理员审批权限变更",
                "回调幂等性验证通过",
            ][i],
        })),
    };
}
export type Model = ReturnType<typeof demo>;
export type Task = Model["tasks"][number];
export interface Provider {
    load(): Promise<Model>;
}
export const provider: Provider = { load: async () => demo() };
