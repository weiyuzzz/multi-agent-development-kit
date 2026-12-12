import React from "react";
import { useState, useEffect, useRef, ReactNode } from "react";
import { createRoot } from "react-dom/client";
import {
    Layers,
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
const colors = ["#7254ed", "#159e87", "#4187ed", "#ed9134"];
const approval = (t: Task) => t.approval && !t.decision;
function badge(s: string) {
    return (
        <span
            className={
                "tag " +
                (/在线|执行中|通过|批准|启用/.test(s)
                    ? "green"
                    : /待|请求|过期|修改/.test(s)
                      ? "orange"
                      : /断开|拒绝|失败|终止/.test(s)
                        ? "red"
                        : "")
            }
        >
            ●　{s}
        </span>
    );
}
function avatar(i: number) {
    return (
        <span className="person">
            <b
                style={{
                    background: colors[i % 4] + "20",
                    color: colors[i % 4],
                }}
            >
                <Bot size={16} />
            </b>
            {agents[i]}
        </span>
    );
}
function Spark({ i }: { i: number }) {
    const line = [
        "0,31 9,26 17,29 26,14 37,19 45,10 55,17 65,14 74,5 85,10 96,2",
        "0,28 10,23 20,25 30,11 40,15 51,9 61,17 70,18 81,7 90,10 96,6",
        "0,33 11,28 20,30 30,23 40,26 51,12 60,17 70,9 81,13 96,2",
        "0,28 10,18 20,26 32,20 43,24 54,9 65,17 77,14 86,22 96,12",
    ][i];
    return (
        <svg
            width="96"
            height="42"
            viewBox="0 0 96 42"
            style={{ color: colors[i] }}
        >
            <defs>
                <linearGradient id={"g" + i} x2="0" y2="1">
                    <stop stopColor="currentColor" stopOpacity=".25" />
                    <stop offset="1" stopColor="currentColor" stopOpacity="0" />
                </linearGradient>
            </defs>
            <polygon
                points={"0,42 " + line + " 96,42"}
                fill={"url(#g" + i + ")"}
            />
            <polyline
                points={line}
                stroke="currentColor"
                strokeWidth="2"
                fill="none"
                strokeLinejoin="round"
            />
        </svg>
    );
}
type Change = (data: Model) => void;
function App({ initial }: { initial: Model }) {
    const [stamp, sync] = useState(clock),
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
        (filter === "全部状态" || [x.state, x.health].includes(filter)) &&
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
        if (!live) return;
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
                            ...old.logs,
                        ].slice(0, 200),
                    };
                }),
            5000,
        );
        return () => clearInterval(id);
    }, [live]);
    function confirm(title: string, change: Change, p = scope) {
        ask({ title, change, p });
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
        select(undefined);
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
                    <span>{sess ? "最近心跳" : "进度"}</span>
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
                                <>
                                    <progress value={x.percent} max="100" />
                                    {x.percent}%
                                </>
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
                      className="request"
                      onClick={() => open(x)}
                  >
                      <i
                          style={{
                              color: colors[x.p],
                              background: colors[x.p] + "17",
                          }}
                      >
                          {x.p === 0 ? (
                              <GitPullRequest />
                          ) : x.p === 1 ? (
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
                      </span>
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
                    <i>
                        <Layers />
                    </i>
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
                <footer>
                    <b>管</b>
                    <span>
                        演示管理员<small>全局管理员</small>
                    </span>
                </footer>
            </aside>
            <main>
                <nav>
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
                                　/　所有数据与操作均为本地模拟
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
                            <div className="metrics">
                                {[
                                    "活跃项目",
                                    "在线智能体",
                                    "执行中任务",
                                    "待人工审批",
                                ].map((name, i) => {
                                    const Icon = [
                                        Folders,
                                        Bot,
                                        Activity,
                                        ShieldCheck,
                                    ][i];
                                    return (
                                        <button
                                            key={name}
                                            onClick={() => {
                                                navigate([1, 2, 3, 9][i]);
                                                if (i === 2) status("执行中");
                                            }}
                                        >
                                            <span>
                                                <i
                                                    style={{
                                                        color: colors[i],
                                                        background:
                                                            colors[i] + "18",
                                                    }}
                                                >
                                                    <Icon />
                                                </i>
                                                {name}
                                            </span>
                                            <strong>
                                                {
                                                    [
                                                        new Set(
                                                            active.map(
                                                                (x) => x.p,
                                                            ),
                                                        ).size,
                                                        active.filter(
                                                            (x) =>
                                                                x.health ===
                                                                "在线",
                                                        ).length,
                                                        active.filter(
                                                            (x) =>
                                                                x.state ===
                                                                "执行中",
                                                        ).length,
                                                        pending.length,
                                                    ][i]
                                                }
                                            </strong>
                                            <Spark i={i} />
                                        </button>
                                    );
                                })}
                            </div>
                            <div className="split">
                                <div>
                                    {card(
                                        "任务动态",
                                        rows(active.slice(0, 5)),
                                        3,
                                    )}
                                    {terminal}
                                </div>
                                <div>
                                    {card(
                                        "待人工审批",
                                        approvals(pending.slice(0, 3)),
                                        9,
                                    )}
                                    {card(
                                        "智能体状态",
                                        active.length
                                            ? active.map((x) => (
                                                  <button
                                                      className="agent"
                                                      key={x.id}
                                                      onClick={() =>
                                                          open(x, true)
                                                      }
                                                  >
                                                      {avatar(x.a)}
                                                      <small>{x.beat}</small>
                                                      {badge(x.health)}
                                                  </button>
                                              ))
                                            : empty,
                                        2,
                                    )}
                                </div>
                            </div>
                        </>
                    )}
                    {page === 1 && <div className="grid">{projectCards}</div>}
                    {[2, 3, 4, 7, 8, 9].includes(page) && filters}
                    {page === 2 && (
                        <div className="grid">
                            {visible.length
                                ? visible.map((x) => (
                                      <section key={x.id}>
                                          <header>
                                              {avatar(x.a)}
                                              {badge(x.health)}
                                          </header>
                                          <article>
                                              工作节点 {x.a + 1} · Linux ·
                                              执行者
                                              <p>
                                                  {projects[x.p]} / #{x.id} ·{" "}
                                                  {x.state}
                                              </p>
                                              心跳 · {x.beat}
                                              <p>
                                                  <button
                                                      onClick={() =>
                                                          open(x, true)
                                                      }
                                                  >
                                                      会话详情
                                                  </button>
                                              </p>
                                          </article>
                                      </section>
                                  ))
                                : empty}
                        </div>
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
                                        <header>{n}</header>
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
                    {notice && <div role="status">{notice}</div>}
                </div>
            </main>
            <dialog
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
                            <p>{evidence(t)}</p>
                            {t.approval && (
                                <fieldset>
                                    <legend>{t.approval}</legend>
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
                                        <p>
                                            <input
                                                placeholder="追加指令"
                                                value={input}
                                                onChange={(e) =>
                                                    type(e.target.value)
                                                }
                                            />
                                            <button
                                                disabled={!input.trim()}
                                                onClick={() =>
                                                    edit(
                                                        t,
                                                        "追加指令 · " + input,
                                                        {},
                                                    )
                                                }
                                            >
                                                追加指令
                                            </button>
                                        </p>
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
