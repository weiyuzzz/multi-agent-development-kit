const names: Record<string, string> = {
    unknown: "未知",
    waiting_input: "等待输入",
    ended: "已结束",
    created: "已创建",
    completed: "已完成",
    superseded: "已替代",
    ready: "就绪",
    rework_queued: "待返工",
    retiring: "退出中",
    removed: "已移除",
    release_requested: "申请释放",
    enabled: "已启用",
    disabled: "已禁用",
    active: "活跃",
    reserved: "已预留",
    blocked: "受阻",
    in_review: "评审中",
    handed_off: "交接记录",
    cancelled: "已取消",
    held: "持有",
    released: "已释放",
    fresh: "新鲜",
    stale: "过期",
    online: "在线",
    offline: "离线",
    stopped: "已停止",
    pause_requested: "请求暂停",
    running: "运行中",
};
export const label = (s: string) => (Object.hasOwn(names, s) ? names[s] : s);

export function issueUrl(ref: string) {
    if (
        /^[A-Za-z0-9][A-Za-z0-9-]*\/[A-Za-z0-9][A-Za-z0-9_.-]*#[1-9][0-9]*$/.test(
            ref,
        )
    )
        return "https://github.com/" + ref.replace("#", "/issues/");
}
