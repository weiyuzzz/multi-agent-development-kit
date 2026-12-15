/// <reference types="vite/client" />
import { WebLogin } from "./WebLogin";
import { ReviewView } from "./ReviewView";
import { ProgressView } from "./ProgressView";
import { SnapshotView } from "./SnapshotView";

import { useState } from "react";
import { createRoot } from "react-dom/client";
import {
    FileInput,
    LayoutDashboard,
    Folders,
    Bot,
    Columns3,
    Monitor,
    Terminal,
    Wallet,
    ArrowLeftRight,
    GitPullRequest,
    ShieldCheck,
    Settings,
    Moon,
    Sun,
    Menu,
    RefreshCw,
    PanelLeft,
} from "lucide-react";

import "./style.css";
import { useProject, ProjectPanel } from "./Workbench";
const pages = [
    "工作台",
    "项目管理",
    "智能体与设备",
    "任务看板",
    "Codex 会话",
    "项目事件",
    "成员额度",
    "交接中心",
    "Issue 与 PR",
    "租约核查",
    "系统设置",
];
const icons = [
    LayoutDashboard,
    Folders,
    Bot,
    Columns3,
    Monitor,
    Terminal,
    Wallet,
    ArrowLeftRight,
    GitPullRequest,
    ShieldCheck,
    Settings,
];

function badge(s: string) {
    return (
        <span
            className={
                "tag " +
                (/已同步|已确认|在线|执行中|通过|批准|启用/.test(s)
                    ? "green"
                    : /待|请求|过期|修改/.test(s)
                      ? "orange"
                      : /断开|拒绝|失败|终止/.test(s)
                        ? "red"
                        : "")
            }
        >
            {s}
        </span>
    );
}

function App() {
    const [dark, theme] = useState(false),
        [menu, toggle] = useState(false),
        [page, go] = useState(0);
    const [importing, showImport] = useState<
        "review" | "progress" | "worker" | null
    >(null);
    const project = useProject();
    function navigate(i: number) {
        go(i);
        toggle(false);
        window.scrollTo(0, 0);
    }
    const mode = (
        <button aria-label="切换主题" onClick={() => theme(!dark)}>
            {dark ? <Sun /> : <Moon />}
        </button>
    );
    if (importing === "review")
        return (
            <ReviewView
                dark={dark}
                mode={mode}
                leave={() => showImport(null)}
            />
        );
    if (importing === "progress")
        return (
            <ProgressView
                dark={dark}
                mode={mode}
                leave={() => showImport(null)}
            />
        );
    if (importing)
        return (
            <SnapshotView
                dark={dark}
                mode={mode}
                leave={() => showImport(null)}
            />
        );
    return (
        <div className={(dark ? "dark " : "") + (menu ? "flip" : "")}>
            {menu && (
                <button
                    className="veil"
                    aria-label="关闭菜单"
                    onClick={() => toggle(false)}
                />
            )}
            <aside>
                <div className="logo">
                    <img
                        src={
                            new URL("./mark.svg?no-inline", import.meta.url)
                                .href
                        }
                        alt=""
                        width="32"
                    />
                    MADK
                </div>
                {pages.map((name, i) => {
                    if (![0, 1, 2, 3, 4, 5, 6, 7, 8, 9].includes(i))
                        return null;
                    const Icon = icons[i];
                    return (
                        <div key={i}>
                            {[0, 4, 7].includes(i) && (
                                <small>
                                    {i === 0
                                        ? "工作空间"
                                        : i === 4
                                          ? "运行监控"
                                          : "协作管理"}
                                </small>
                            )}
                            <button
                                className={page === i ? "chosen" : ""}
                                onClick={() => navigate(i)}
                            >
                                <Icon />
                                {name}
                            </button>
                        </div>
                    );
                })}
                <button
                    onClick={() => {
                        toggle(false);
                        showImport("worker");
                    }}
                >
                    <FileInput />
                    导入快照
                </button>
                <button
                    onClick={() => {
                        toggle(false);
                        showImport("progress");
                    }}
                >
                    <GitPullRequest />
                    GitHub 进度
                </button>
                <button
                    onClick={() => {
                        toggle(false);
                        showImport("review");
                    }}
                >
                    <GitPullRequest />
                    待审 PR
                </button>
                <footer>
                    <b>{project.data?.management ? "管" : "读"}</b>
                    <span>
                        本机工作台
                        <small>
                            {project.data?.management ? "终端确认" : "只读访问"}
                        </small>
                    </span>
                </footer>
            </aside>
            <main>
                <nav>
                    <img
                        className="mobile"
                        width="24"
                        src={
                            new URL("./mark.svg?no-inline", import.meta.url)
                                .href
                        }
                        alt="MADK"
                    />
                    <button aria-label="切换菜单" onClick={() => toggle(!menu)}>
                        <PanelLeft className="desktop" />
                        <Menu className="mobile" />
                    </button>
                    <span className="crumb">{pages[page]}</span>
                    <span style={{ marginLeft: "auto" }}>
                        {badge(
                            project.data
                                ? project.error
                                    ? "历史数据"
                                    : project.data.management
                                      ? "Leader · 终端确认"
                                      : "GitHub · 只读"
                                : "未连接",
                        )}
                    </span>
                    {mode}
                </nav>
                <div className="content">
                    <div className="title">
                        <div>
                            <h1>{page ? pages[page] : "运行总览"}</h1>
                            <small>
                                {project.data?.project_id ??
                                    "连接私有项目，或从侧栏导入快照"}
                            </small>
                        </div>
                        {project.pair.code && (
                            <button
                                disabled={project.busy}
                                onClick={project.refresh}
                            >
                                <RefreshCw />
                                {project.busy ? "读取中" : "刷新"}
                            </button>
                        )}
                    </div>
                    <ProjectPanel
                        source={project}
                        page={page}
                        navigate={navigate}
                    />
                </div>
            </main>
        </div>
    );
}
if (import.meta.env.DEV && location.search === "?demo=1") {
    void import("./Demo");
} else {
    createRoot(document.getElementById("root")!).render(
        location.pathname === "/login" ? <WebLogin /> : <App />,
    );
}
