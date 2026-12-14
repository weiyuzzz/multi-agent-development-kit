import { demoActivity } from "./demoActivity";
import { ReviewView } from "./ReviewView";
import { ProgressView } from "./ProgressView";
import { SnapshotView } from "./SnapshotView";
import { ActivityChart } from "./ActivityChart";
import React from "react";
import { useState, useEffect, useRef, ReactNode } from "react";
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
    ChevronRight,
    ArrowRight,
    Activity,
    Box,
    Pause,
    Play,
    RefreshCw,
    PanelLeft,
    X,
    FlaskConical,
    Bell,
} from "lucide-react";
import { agents, projects, provider, held, clock, Model, Task } from "./data";
import "./style.css";
const pages = [
    "工作台",
    "项目管理",
    "智能体与设备",
    "任务看板",
    "Codex 会话",
    "实时日志",
    "账号与额度",
    "交接中心",
    "合并与测试",
    "人工审批",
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

const reviewReason: Record<string, string> = {
    合并请求: "核对测试证据并决定是否同意合并",
    权限变更: "确认多轮对话所需的数据访问范围",
    任务交接: "核实原执行者已停止并检查交接记录",
    测试豁免: "判断导出超时是否可以豁免",
};
const approval = (t: Task) => t.approval && !t.decision;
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
function avatar(i: number) {
    const shapes = [
        "0101011111101011111101010",
        "1000110101111110101011011",
        "0111011111101010111001010",
        "1010101110111111010111011",
        "1000101110101011111101110",
        "0010011111101011111101001",
        "0111010001111111010101010",
        "1010111111101010111010001",
    ];
    return (
        <span className="person">
            <svg
                aria-hidden="true"
                viewBox="-1 -1 7 7"
                className={"pixel tone" + (i % 5)}
            >
                {Array.from(
                    shapes[i % 8],
                    (bit, k) =>
                        bit === "1" && (
                            <rect
                                key={k}
                                x={k % 5}
                                y={Math.floor(k / 5)}
                                width="1"
                                height="1"
                                fill="currentColor"
                            />
                        ),
                )}
            </svg>
            {agents[i]}
        </span>
    );
}
type Change = (data: Model) => void;
function App({ initial }: { initial: Model }) {
    const [importing, showImport] = useState<
        "worker" | "progress" | "review" | null
    >(null);
    const [via, route] = useState("直达 Worker"),
        [changeScope, flag] = useState(false),
        [stamp, sync] = useState(clock),
        [data, set] = useState(initial),
        [page, go] = useState(0),
        [scope, scopeTo] = useState(-1),
        [dark, theme] = useState(false),
        [menu, toggle] = useState(false),
        [filter, status] = useState("全部状态"),
        [query, search] = useState(""),
        [live, stream] = useState(true),
        [selected, select] = useState<Task>(),
        [session, detail] = useState(false),
        [action, ask] = useState<{
            title: string;
            change: Change;
            p: number;
            keepOpen: boolean;
        }>(),
        [input, type] = useState(""),
        [worker, pick] = useState(-1),
        [notice, toast] = useState("");
    const dialog = useRef<HTMLDialogElement>(null);
    const all = data.tasks,
        tasks = all.filter((t) => scope < 0 || scope === t.p),
        active = tasks.filter((t) => held(t.state)),
        pending = tasks.filter(approval),
        logs = data.logs.filter((l) => scope < 0 || scope === l.p),
        t = all.find((x) => x.id === selected?.id);
    const matches = (x: Task) =>
        (filter === "全部状态" ||
            (filter === "异常" && held(x.state) && x.health !== "在线") ||
            [x.state, x.health].includes(filter)) &&
        [x.name, x.id, agents[x.a], projects[x.p]]
            .join(" ")
            .toLowerCase()
            .includes(query.toLowerCase());
    const visible = tasks.filter(matches);
    function navigate(i: number) {
        go(i);
        toggle(false);
        status("全部状态");
        search("");
        select(undefined);
        window.scrollTo(0, 0);
    }
    function open(x: Task, s = false) {
        select(x);
        detail(s);
        type("");
        flag(false);
        route("直达 Worker");
        pick(-1);
    }
    useEffect(() => {
        if (t || action) dialog.current?.showModal();
        else dialog.current?.close();
    }, [t, action]);
    useEffect(() => {
        if (notice) {
            const id = setTimeout(() => toast(""), 3500);
            return () => clearTimeout(id);
        }
    }, [notice]);
    useEffect(() => {
        if (!live || importing) return;
        const id = setInterval(
            () =>
                set((old) => {
                    const online = old.tasks.filter(
                        (x) => x.health === "在线" && held(x.state),
                    );
                    if (!online.length) return old;
                    const x = online[Math.floor(Math.random() * online.length)];
                    return {
                        ...old,
                        logs: [
                            {
                                time: clock(),
                                agent: agents[x.a],
                                p: x.p,
                                msg: "#" + x.id + " 心跳正常 · " + x.state,
                            },
                            ...old.logs.filter(
                                (l) =>
                                    l.agent !== agents[x.a] ||
                                    !l.msg.startsWith("#" + x.id + " 心跳正常"),
                            ),
                        ].slice(0, 200),
                    };
                }),
            5000,
        );
        return () => clearInterval(id);
    }, [live, importing]);
    function confirm(
        title: string,
        change: Change,
        p = scope,
        keepOpen = false,
    ) {
        ask({ title, change, p, keepOpen });
    }
    function execute() {
        if (!action) return;
        const next = structuredClone(data);
        action.change(next);
        next.logs.unshift({
            time: clock(),
            p: action.p,
            agent: "管理员",
            msg: action.title,
        });
        set(next);
        toast("模拟操作已记录 · " + action.title);
        ask(undefined);
        if (action.keepOpen) {
            type("");
            flag(false);
            dialog.current?.scrollTo(0, 0);
        } else select(undefined);
    }
    function edit(x: Task, label: string, patch: Partial<Task>) {
        const title = "#" + x.id + " " + label;
        confirm(
            title,
            (d) =>
                Object.assign(
                    d.tasks.find((y) => y.id === x.id)!,
                    patch,
                    { history: [clock() + " " + label, ...x.history] },
                ),
            x.p,
            !!patch.commands,
        );
    }
    function pauseProject(p: number) {
        const resume = data.paused.includes(p);
        return (
            <button
                onClick={() =>
                    confirm(
                        projects[p] +
                            (resume
                                ? " 解除项目暂停（任务需单独继续）"
                                : " 暂停项目并请求停止执行"),
                        (d) => {
                            if (resume)
                                d.paused = d.paused.filter((n) => n !== p);
                            else {
                                d.paused.push(p);
                                d.tasks
                                    .filter(
                                        (x) =>
                                            x.p === p &&
                                            ["执行中", "待确认"].includes(
                                                x.state,
                                            ),
                                    )
                                    .forEach((x) => (x.state = "暂停请求中"));
                            }
                        },
                        p,
                    )
                }
            >
                {resume ? <Play /> : <Pause />}
                {resume ? "解除暂停" : "暂停项目"}
            </button>
        );
    }
    function card(title: string, body: ReactNode, to?: number) {
        return (
            <section>
                <header>
                    {title}
                    {to !== undefined && (
                        <button className="link" onClick={() => navigate(to)}>
                            查看全部 <ArrowRight />
                        </button>
                    )}
                </header>
                {body}
            </section>
        );
    }
    const empty = <p className="empty">暂无符合条件的数据</p>;
    function rows(list: Task[], sess = false) {
        return list.length ? (
            <div className="table">
                <div className="row labels">
                    <span>任务 / 项目</span>
                    <span>执行者</span>
                    <span>{sess ? "会话状态" : "任务状态"}</span>
                    <span>
                        {sess
                            ? "最近心跳"
                            : page === 9
                              ? "审批结果"
                              : "最近进展"}
                    </span>
                </div>
                {list.map((x) => (
                    <button
                        key={x.id}
                        className="row"
                        onClick={() => open(x, sess)}
                    >
                        <span>
                            <strong>{x.name}</strong>
                            <small>
                                #{x.id}　·　{projects[x.p]}
                            </small>
                        </span>
                        {avatar(x.a)}
                        {badge(sess ? x.health : x.state)}
                        <span className="progress">
                            {sess ? (
                                x.beat
                            ) : (
                                <>{page === 9 ? x.decision : x.update}</>
                            )}
                        </span>
                        <ChevronRight />
                    </button>
                ))}
            </div>
        ) : (
            empty
        );
    }
    function approvals(list: Task[]) {
        return list.length
            ? list.map((x) => (
                  <button
                      key={x.id}
                      className={page === 9 ? "request reviewRow" : "request"}
                      onClick={() => open(x)}
                  >
                      <i>
                          {x.approval === "合并请求" ? (
                              <GitPullRequest />
                          ) : x.approval === "任务交接" ? (
                              <ArrowLeftRight />
                          ) : (
                              <ShieldCheck />
                          )}
                      </i>
                      <span>
                          <strong>
                              {x.approval} · #{x.id}
                          </strong>
                          <small>{x.name}</small>
                          {page === 9 && (
                              <small>{reviewReason[x.approval]}</small>
                          )}
                      </span>
                      {page === 9 && (
                          <>
                              <span>{projects[x.p]}</span>
                              {avatar(x.a)}
                              <span>{x.priority}</span>
                              <span className="review">查看并处理</span>
                          </>
                      )}
                      <ChevronRight />
                  </button>
              ))
            : empty;
    }
    const terminal = (
        <section className="terminal">
            <header>
                <Terminal />
                实时日志 <small>{live ? "● 接收中" : "已暂停"}</small>
                <button onClick={() => stream(!live)}>
                    {live ? <Pause /> : <Play />}
                    {live ? "暂停接收" : "继续接收"}
                </button>
                {!page && (
                    <button onClick={() => navigate(5)}>
                        展开 <ArrowRight />
                    </button>
                )}
            </header>
            {logs.length
                ? logs.slice(0, page ? 200 : 5).map((l, i) => (
                      <div key={i}>
                          <time>{l.time}</time>
                          <b>{l.agent}</b>
                          <span>{l.msg}</span>
                      </div>
                  ))
                : empty}
        </section>
    );
    const filters = (
        <div className="tools">
            <input
                type="search"
                aria-label="搜索任务"
                placeholder="搜索任务、编号或执行者"
                value={query}
                onChange={(e) => search(e.target.value)}
            />
            <select
                aria-label="状态"
                value={filter}
                onChange={(e) => status(e.target.value)}
            >
                {[
                    "全部状态",
                    "异常",
                    ...new Set(all.flatMap((x) => [x.state, x.health])),
                    filter,
                ]
                    .filter((v, i, a) => a.indexOf(v) === i)
                    .map((v) => (
                        <option key={v}>{v}</option>
                    ))}
            </select>
        </div>
    );
    const projectCards = projects.map((name, p) =>
        scope < 0 || scope === p ? (
            <section key={p}>
                <header>
                    <Box />
                    {name}
                </header>
                <article>
                    演示仓库 / demo-{p + 1}
                    <p>
                        {all.filter((x) => x.p === p && held(x.state)).length}{" "}
                        个执行租约 ·{" "}
                        {data.paused.includes(p) ? "已限制调度" : "正常调度"}
                    </p>
                    <button
                        className="primary"
                        onClick={() => {
                            scopeTo(p);
                            navigate(3);
                        }}
                    >
                        查看项目任务
                    </button>{" "}
                    {pauseProject(p)}
                </article>
            </section>
        ) : null,
    );
    const pr = (x: Task) => x.state === "已交付" || x.id === 248;
    function evidence(x: Task) {
        return pr(x)
            ? "PR #" +
                  (x.id - 100) +
                  " · 待审查 · " +
                  (x.id === 239
                      ? "12 通过，1 失败 · 导出超时"
                      : "36 项测试通过")
            : "尚无合并请求 · 无测试报告";
    }
    const mode = (
        <button aria-label="切换主题" onClick={() => theme(!dark)}>
            {dark ? <Sun /> : <Moon />}
        </button>
    );
    const handoffs = visible.filter(
        (x) =>
            x.approval === "任务交接" ||
            x.attempt > 1 ||
            x.history.some((h) => h.includes("交接")),
    );
    const issues = active.filter((x) => x.health !== "在线"),
        running = active.filter((x) => x.state === "执行中"),
        events = logs.filter((l) => !l.msg.includes("心跳正常")).slice(0, 5);
    function send(x: Task) {
        const sensitive =
            changeScope || /权限|授权|扩权|范围|管理员|提权/.test(input);
        const command = {
            via,
            sensitive,
            id: x.id + "-" + (x.commands.length + 1),
            text: input.trim(),
            worker: agents[x.a],
            acknowledged: !sensitive && x.health === "在线",
            synced: via === "Leader 转达",
        };
        edit(x, "追加指令 · " + via + " · " + command.text, {
            commands: [command, ...x.commands],
        });
    }
    function retry(x: Task, id: string) {
        edit(x, "仅重试同步 · " + id, {
            commands: x.commands.map((c) =>
                c.id === id ? { ...c, synced: true } : c,
            ),
        });
    }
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
                    <img src="/mark.svg" alt="" width="32" />
                    MADK
                </div>
                {pages.map((name, i) => {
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
                                {i === 9 && <b>{pending.length}</b>}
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
                    <b>管</b>
                    <span>
                        演示管理员<small>全局管理员</small>
                    </span>
                </footer>
            </aside>
            <main>
                <nav>
                    <img
                        className="mobile"
                        width="24"
                        src="/mark.svg"
                        alt="MADK"
                    />
                    <button aria-label="切换菜单" onClick={() => toggle(!menu)}>
                        <PanelLeft className="desktop" />
                        <Menu className="mobile" />
                    </button>
                    <select
                        aria-label="项目范围"
                        value={scope}
                        onChange={(e) => {
                            scopeTo(+e.target.value);
                            status("全部状态");
                            search("");
                        }}
                    >
                        <option value="-1">全部项目</option>
                        {projects.map((p, i) => (
                            <option key={p} value={i}>
                                {p}
                            </option>
                        ))}
                    </select>
                    <span className="crumb">{pages[page]}</span>
                    <span className="demo">
                        <FlaskConical />
                        模拟数据
                    </span>
                    {mode}
                    <button aria-label="待审批通知" onClick={() => navigate(9)}>
                        <Bell />
                    </button>
                </nav>
                <div className="content">
                    <div className="title">
                        <div>
                            <h1>{page ? pages[page] : "运行总览"}</h1>
                            <small>
                                {scope < 0 ? "全局视图" : projects[scope]}
                                　/　仅模拟本地操作
                            </small>
                        </div>
                        {scope >= 0
                            ? pauseProject(scope)
                            : !page && (
                                  <button
                                      onClick={() => {
                                          sync(clock());
                                          toast("模拟快照已刷新 · " + clock());
                                      }}
                                  >
                                      <RefreshCw />
                                      刷新{" "}
                                      <small className="desktop">{stamp}</small>
                                  </button>
                              )}
                    </div>
                    {page === 0 && (
                        <>
                            <div className="summary">
                                {[
                                    "活跃项目",
                                    "在线智能体",
                                    "执行中任务",
                                    "待人工审批",
                                    "异常执行者",
                                ].map((n, i) => (
                                    <button
                                        key={n}
                                        onClick={() => {
                                            navigate([1, 2, 3, 9, 2][i]);
                                            if (i === 2) status("执行中");
                                            if (i === 1) status("在线");
                                            if (i === 4) status("异常");
                                        }}
                                    >
                                        {n}
                                        <b>
                                            {
                                                [
                                                    new Set(
                                                        active.map((x) => x.p),
                                                    ).size,
                                                    active.filter(
                                                        (x) =>
                                                            x.health === "在线",
                                                    ).length,
                                                    running.length,
                                                    pending.length,
                                                    issues.length,
                                                ][i]
                                            }
                                        </b>
                                    </button>
                                ))}
                            </div>
                            <div className="split">
                                <div className="queue">
                                    <ActivityChart
                                        values={demoActivity(scope)}
                                        end="2026-01-01T14:32:00Z"
                                    />
                                    {card(
                                        "执行队列",
                                        rows(
                                            active.filter(
                                                (x) => x.health === "在线",
                                            ),
                                        ),
                                        3,
                                    )}
                                </div>
                                <div className="rail">
                                    {card(
                                        "等待审批 · " + pending.length,
                                        approvals(pending),
                                        9,
                                    )}
                                    {card(
                                        "异常执行者 · " + issues.length,
                                        issues.length ? (
                                            <>
                                                <small className="hint">
                                                    请核实设备连接，执行租约仍保留
                                                </small>
                                                {issues.map((x) => (
                                                    <button
                                                        className="agent"
                                                        key={x.id}
                                                        onClick={() =>
                                                            open(x, true)
                                                        }
                                                    >
                                                        {avatar(x.a)}
                                                        <small>#{x.id}</small>
                                                        {badge(x.health)}
                                                        <ChevronRight />
                                                    </button>
                                                ))}
                                            </>
                                        ) : (
                                            empty
                                        ),
                                        2,
                                    )}
                                </div>
                                <section className="feed">
                                    <header>
                                        <Activity />
                                        项目动态
                                        <button
                                            className="link"
                                            onClick={() => navigate(5)}
                                        >
                                            实时日志 <ArrowRight />
                                        </button>
                                    </header>
                                    {events.length
                                        ? events.map((l, i) => (
                                              <div key={i}>
                                                  <time>{l.time}</time>
                                                  <span>
                                                      {projects[l.p] || "全局"}
                                                  </span>
                                                  <b>{l.agent}</b>
                                                  <span>{l.msg}</span>
                                              </div>
                                          ))
                                        : empty}
                                </section>
                            </div>
                        </>
                    )}
                    {page === 1 && <div className="grid">{projectCards}</div>}
                    {[2, 3, 4, 7, 8, 9].includes(page) && filters}
                    {page === 2 && (
                        <section className="workers">
                            <header>
                                设备与分配{" "}
                                <small>{visible.length} 条记录</small>
                            </header>
                            <div className="worker labels">
                                <span>执行者</span>
                                <span>设备</span>
                                <span>任务 / 项目</span>
                                <span>会话</span>
                                <span>最近进展</span>
                                <span>人工干预</span>
                            </div>
                            {visible.length
                                ? visible.map((x) => (
                                      <button
                                          className="worker"
                                          key={x.id}
                                          onClick={() => open(x, true)}
                                      >
                                          {avatar(x.a)}
                                          <span>
                                              节点 {x.a + 1}
                                              <small>Linux</small>
                                          </span>
                                          <span>
                                              {x.name}
                                              <small>
                                                  {projects[x.p]} · #{x.id}
                                              </small>
                                          </span>
                                          {badge(x.health)}
                                          <span>
                                              {x.update}
                                              <small>心跳 · {x.beat}</small>
                                          </span>
                                          <span
                                              className={
                                                  approval(x) ||
                                                  issues.includes(x)
                                                      ? "orange"
                                                      : "quiet"
                                              }
                                          >
                                              {approval(x) || issues.includes(x)
                                                  ? "需人工处理"
                                                  : "无需介入"}
                                          </span>
                                          <span className="more">详情</span>
                                      </button>
                                  ))
                                : empty}
                        </section>
                    )}
                    {page === 3 &&
                        (visible.length ? (
                            <div className="board">
                                {[
                                    "已预留",
                                    "执行中",
                                    "需要关注",
                                    "交付与终止",
                                ].map((n, i) => (
                                    <div key={n}>
                                        <header>
                                            <span
                                                className={"column phase" + i}
                                            />
                                            {n}
                                        </header>
                                        {visible
                                            .filter(
                                                (x) =>
                                                    (x.state === "已预留"
                                                        ? 0
                                                        : x.state === "执行中"
                                                          ? 1
                                                          : held(x.state)
                                                            ? 2
                                                            : 3) === i,
                                            )
                                            .map((x) => (
                                                <button
                                                    key={x.id}
                                                    onClick={() => open(x)}
                                                >
                                                    <small>
                                                        #{x.id} ·{" "}
                                                        {projects[x.p]}　
                                                        {x.priority}
                                                    </small>
                                                    <strong>{x.name}</strong>
                                                    <small className="last">
                                                        {x.update} · 详情
                                                    </small>
                                                    {avatar(x.a)}{" "}
                                                    {badge(x.state)}
                                                </button>
                                            ))}
                                    </div>
                                ))}
                            </div>
                        ) : (
                            empty
                        ))}
                    {page === 4 && card("会话监控", rows(visible, true))}
                    {page === 5 && terminal}
                    {page === 6 && (
                        <div className="grid">
                            {data.accounts.map((a, i) => {
                                const usage = active.filter((x) => x.a === i);
                                return scope >= 0 &&
                                    !tasks.some((x) => x.a === i) ? null : (
                                    <section key={i}>
                                        <header>
                                            {avatar(i)}
                                            {badge(a.status)}
                                        </header>
                                        <article>
                                            Codex · 演示账号 {i + 1}
                                            <p>
                                                剩余额度　
                                                {a.quota === null
                                                    ? "未知"
                                                    : a.quota + "%"}
                                            </p>
                                            <small>
                                                人工上报 ·{" "}
                                                {a.quota === null
                                                    ? "无观测"
                                                    : "中等可信 · 14:20 观测"}{" "}
                                                · 14:25 同步
                                            </small>
                                            <p>
                                                执行租约 ·{" "}
                                                {usage
                                                    .map(
                                                        (x) =>
                                                            projects[x.p] +
                                                            " #" +
                                                            x.id,
                                                    )
                                                    .join("、") || "无"}
                                            </p>
                                            <button
                                                onClick={() =>
                                                    confirm(
                                                        a.name +
                                                            (a.status === "启用"
                                                                ? " 停用账号（保留现有租约）"
                                                                : " 恢复账号"),
                                                        (d) =>
                                                            (d.accounts[
                                                                i
                                                            ].status =
                                                                a.status ===
                                                                "启用"
                                                                    ? "停用"
                                                                    : "启用"),
                                                    )
                                                }
                                            >
                                                {a.status === "启用"
                                                    ? "停用"
                                                    : "恢复"}
                                            </button>
                                        </article>
                                    </section>
                                );
                            })}
                        </div>
                    )}
                    {page === 7 && card("交接记录", rows(handoffs))}
                    {page === 8 &&
                        card(
                            "合并请求与持续集成",
                            visible.some(pr)
                                ? visible.filter(pr).map((x) => (
                                      <button
                                          className="request"
                                          key={x.id}
                                          onClick={() => open(x)}
                                      >
                                          <GitPullRequest />
                                          <span>
                                              {x.name}
                                              <small>{evidence(x)}</small>
                                          </span>
                                      </button>
                                  ))
                                : empty,
                        )}
                    {page === 9 &&
                        card("等待处理", approvals(visible.filter(approval)))}
                    {page === 9 &&
                        card(
                            "审批历史",
                            rows(visible.filter((x) => x.decision)),
                        )}
                    {page === 10 &&
                        card(
                            "本地偏好",
                            <article>
                                外观　{mode}
                                <p>
                                    <button onClick={() => stream(!live)}>
                                        {live ? "暂停" : "开启"}模拟日志
                                    </button>
                                </p>
                                <button
                                    onClick={() =>
                                        confirm("重置全部演示数据", (d) =>
                                            Object.assign(d, initial),
                                        )
                                    }
                                >
                                    重置演示数据
                                </button>
                            </article>,
                        )}
                    {notice && (
                        <div className="toast" role="status">
                            {notice}
                        </div>
                    )}
                </div>
            </main>
            <dialog
                className={action ? "confirm" : "drawer"}
                aria-label={action ? "确认模拟操作" : "详情"}
                ref={dialog}
                onCancel={() => {
                    ask(undefined);
                    select(undefined);
                }}
            >
                <header>
                    {action
                        ? "确认模拟操作"
                        : session
                          ? "Codex 会话详情"
                          : "任务详情"}
                    <button
                        aria-label="关闭"
                        onClick={() => {
                            ask(undefined);
                            select(undefined);
                        }}
                    >
                        <X />
                    </button>
                </header>
                {action ? (
                    <article>
                        {action.title}
                        <p>仅更新本地模拟数据，操作将记入日志。</p>
                        <button onClick={() => ask(undefined)}>
                            取消
                        </button>{" "}
                        <button className="primary" onClick={execute}>
                            确认操作
                        </button>
                    </article>
                ) : (
                    t && (
                        <article>
                            <small>
                                模拟数据 · {projects[t.p]} / #{t.id} ·{" "}
                                {t.priority}
                            </small>
                            <h2>{t.name}</h2>
                            {avatar(t.a)}　{badge(t.state)}{" "}
                            <button onClick={() => detail(!session)}>
                                {session ? "返回任务" : "会话详情"}
                            </button>
                            <p>
                                分配 A-{t.id}-{t.attempt} ·{" "}
                                {held(t.state)
                                    ? "执行租约仍持有"
                                    : "无执行租约"}
                            </p>
                            {session && (
                                <p>
                                    会话{" "}
                                    {t.health === "未启动"
                                        ? "—"
                                        : "S-" + t.id + "-" + t.attempt}
                                    　{badge(t.health)}
                                    <br />
                                    最后心跳 · {t.beat}　设备 · 节点 {t.a + 1}
                                </p>
                            )}
                            <section className="trace">
                                <strong>执行记录</strong>
                                <p>
                                    <time>14:32</time>　{t.update}
                                </p>
                                {t.health !== "未启动" && (
                                    <>
                                        <p>
                                            <time>14:18</time>　检查变更　
                                            <code>src/{t.file}</code>
                                        </p>
                                        <p>
                                            <time>14:15</time>　
                                            <code>git diff --stat</code> · 1
                                            个文件
                                        </p>
                                    </>
                                )}
                                <p>{evidence(t)}</p>
                            </section>
                            {t.commands.map((c) => (
                                <div className="receipt" key={c.id}>
                                    <small>
                                        指令 {c.id} · {c.worker} · {c.via}
                                    </small>
                                    {c.sensitive && (
                                        <p>范围或权限变更待确认，未执行</p>
                                    )}
                                    <strong>{c.text}</strong>
                                    <div>
                                        执行者 Worker{" "}
                                        {badge(
                                            c.acknowledged
                                                ? "已确认"
                                                : "待确认",
                                        )}
                                    </div>
                                    <div>
                                        负责人 Leader{" "}
                                        {badge(
                                            c.synced ? "已同步" : "同步失败",
                                        )}
                                        {!c.synced && (
                                            <button
                                                onClick={() => retry(t, c.id)}
                                            >
                                                仅重试同步
                                            </button>
                                        )}
                                    </div>
                                </div>
                            ))}
                            {t.approval && (
                                <fieldset>
                                    <legend>{t.approval}</legend>
                                    <p>{reviewReason[t.approval]}</p>
                                    {t.decision ||
                                        ["批准", "拒绝", "要求修改"].map(
                                            (v) => (
                                                <button
                                                    key={v}
                                                    onClick={() =>
                                                        edit(
                                                            t,
                                                            t.approval +
                                                                " · " +
                                                                v,
                                                            { decision: v },
                                                        )
                                                    }
                                                >
                                                    {v}
                                                </button>
                                            ),
                                        )}
                                </fieldset>
                            )}
                            {held(t.state) && (
                                <>
                                    <fieldset>
                                        <legend>执行控制</legend>
                                        {t.state === "暂停请求中" ? (
                                            <button
                                                disabled={t.health !== "在线"}
                                                onClick={() =>
                                                    edit(t, "模拟停止回执", {
                                                        state: "已暂停",
                                                    })
                                                }
                                            >
                                                模拟停止回执
                                            </button>
                                        ) : t.state === "已暂停" ? (
                                            <button
                                                disabled={
                                                    data.paused.includes(t.p) ||
                                                    data.accounts[t.a]
                                                        .status !== "启用"
                                                }
                                                onClick={() =>
                                                    edit(t, "继续任务", {
                                                        state: "执行中",
                                                    })
                                                }
                                            >
                                                继续
                                            </button>
                                        ) : (
                                            <button
                                                onClick={() =>
                                                    edit(t, "请求暂停", {
                                                        state: "暂停请求中",
                                                    })
                                                }
                                            >
                                                暂停
                                            </button>
                                        )}
                                        <button
                                            disabled={t.health !== "在线"}
                                            onClick={() =>
                                                edit(t, "终止并确认安全清理", {
                                                    state: "已终止",
                                                    health: "已结束",
                                                    beat: "—",
                                                })
                                            }
                                        >
                                            终止
                                        </button>
                                        {t.health !== "在线" && (
                                            <small>
                                                心跳异常，无法确认停止或释放租约。
                                            </small>
                                        )}
                                        <div className="composer">
                                            <select
                                                aria-label="指令通道"
                                                value={via}
                                                onChange={(e) =>
                                                    route(e.target.value)
                                                }
                                            >
                                                <option>直达 Worker</option>
                                                <option>Leader 转达</option>
                                            </select>
                                            <label>
                                                <input
                                                    type="checkbox"
                                                    checked={changeScope}
                                                    onChange={(e) =>
                                                        flag(e.target.checked)
                                                    }
                                                />
                                                范围或权限变更
                                            </label>
                                            <div>
                                                <input
                                                    aria-label="追加指令"
                                                    placeholder="输入模拟指令"
                                                    maxLength={300}
                                                    value={input}
                                                    onChange={(e) =>
                                                        type(e.target.value)
                                                    }
                                                />
                                                <button
                                                    className="primary"
                                                    disabled={!input.trim()}
                                                    onClick={() => send(t)}
                                                >
                                                    追加指令
                                                </button>
                                            </div>
                                        </div>
                                        <select
                                            aria-label="调整优先级"
                                            value={t.priority}
                                            onChange={(e) =>
                                                edit(
                                                    t,
                                                    "调整优先级 " +
                                                        e.target.value,
                                                    {
                                                        priority:
                                                            e.target.value,
                                                    },
                                                )
                                            }
                                        >
                                            {["P0", "P1", "P2", "P3"].map(
                                                (v) => (
                                                    <option key={v}>{v}</option>
                                                ),
                                            )}
                                        </select>
                                        <select
                                            aria-label="新执行者"
                                            value={worker}
                                            onChange={(e) =>
                                                pick(+e.target.value)
                                            }
                                        >
                                            <option value="-1">
                                                选择执行者
                                            </option>
                                            {agents.map(
                                                (a, i) =>
                                                    data.accounts[i].status ===
                                                        "启用" &&
                                                    !all.some(
                                                        (x) =>
                                                            x.p === t.p &&
                                                            x.a === i &&
                                                            held(x.state),
                                                    ) && (
                                                        <option
                                                            key={i}
                                                            value={i}
                                                        >
                                                            {a}
                                                        </option>
                                                    ),
                                            )}
                                        </select>
                                        <button
                                            disabled={
                                                worker < 0 ||
                                                t.state !== "已暂停" ||
                                                data.paused.includes(t.p)
                                            }
                                            onClick={() =>
                                                edit(
                                                    t,
                                                    "确认检查点已推送并完成交接 " +
                                                        agents[t.a] +
                                                        " → " +
                                                        agents[worker],
                                                    {
                                                        a: worker,
                                                        attempt: t.attempt + 1,
                                                        state: "执行中",
                                                        beat: "刚刚",
                                                    },
                                                )
                                            }
                                        >
                                            更换执行者
                                        </button>
                                        <small>
                                            更换前请暂停任务并模拟停止回执，项目须允许调度。
                                        </small>
                                    </fieldset>
                                </>
                            )}
                            <h3>操作与交接历史</h3>
                            {t.history.map((h, i) => (
                                <p key={i}>{h}</p>
                            ))}
                            {t.approval === "任务交接"
                                ? "已提交交接申请 · 检查点待核实"
                                : !t.history.length && "暂无记录"}
                        </article>
                    )
                )}
            </dialog>
        </div>
    );
}
provider
    .load()
    .then((initial) =>
        createRoot(document.getElementById("root")!).render(
            <App initial={initial} />,
        ),
    );
