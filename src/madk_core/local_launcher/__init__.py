"""Foreground Windows workbench using the existing monitor and local Web demo."""

import json
import sqlite3
import subprocess
import sys
import webbrowser
from contextlib import closing, contextmanager
from pathlib import Path

from ..web_read_api import serve
from ..web_read_api.__main__ import _handoff, _private_terminal
from ..web_read_api.dashboard import load_build
from .review_mode import report_dir


class LaunchError(Exception):
    pass


def _command(root, cycles, interval, *, module="madk_core.windows_monitor"):
    return [
        sys.executable,
        "-m",
        module,
        "start",
        "--state-dir",
        str(root.resolve()),
        "--live",
        "--cycles",
        str(cycles),
        "--interval",
        str(interval),
    ]


@contextmanager
def background(root, cycles, interval):
    command = _command(root, cycles, interval, module="madk_core.local_launcher.worker")
    with subprocess.Popen(command, stdin=subprocess.PIPE) as child:
        try:
            yield child
        finally:
            # The private stdin pipe belongs only to this launch. Never stop by directory/PID.
            child.stdin.close()
            try:
                child.wait(timeout=6)
            except (subprocess.TimeoutExpired, KeyboardInterrupt):
                if child.poll() is None:
                    child.kill()
                child.wait()


@contextmanager
def workbench(
    root: Path,
    dist: Path,
    *,
    live=False,
    cycles=1,
    interval=120,
    browser_session=False,
    concurrent=False,
    project_source=None,
):
    if concurrent and not live:
        raise LaunchError("并行同步必须显式指定 --live。")
    if not 1 <= cycles <= 3 or interval < 120 or (not live and cycles != 1):
        raise LaunchError("仅联网模式可同步 1 至 3 轮，间隔至少 120 秒。")
    try:
        load_build(dist)
    except (OSError, ValueError, RuntimeError):
        raise LaunchError(
            "缺少可信构建或资源不完整，请在 web 目录运行 npm ci 和 npm run build。"
        ) from None

    lock = root / "launcher-lock.db"
    if root.is_symlink() or lock.is_symlink() or root.resolve().is_relative_to(dist.resolve()):
        raise LaunchError("请使用独立的本机状态目录。")
    root.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(lock, timeout=0)) as db:
        try:
            db.execute("BEGIN IMMEDIATE")
        except sqlite3.OperationalError as exc:
            raise LaunchError("工作台已启动或目录忙，请检查原窗口。") from exc
        if live and not concurrent:
            command = _command(root, cycles, interval)
            # Wait before binding. subprocess.run reaps its own child even on Ctrl+C.
            result = subprocess.run(command, stdin=subprocess.DEVNULL, check=False)
            if result.returncode == 130:
                raise KeyboardInterrupt
            if result.returncode:
                raise LaunchError("同步未成功，未启动工作台。可去掉 --live 查看已有缓存。")
        elif not live and project_source is None:
            print("离线模式，仅查看已有缓存。")
        with serve(
            cache_dir=root,
            web_dist=dist,
            browser_session=browser_session,
            review_dir=report_dir.get(),
            project_source=project_source,
        ) as demo:
            yield demo


def console(demo, open_browser=False, *, concurrent=None):
    url = f"http://127.0.0.1:{demo.port}"
    print(f"本机工作台 {url}", flush=True)
    if getattr(demo, "project_source", None):
        print("项目仓库", json.dumps(demo.project_source.repository))
        if demo.project_source.management:
            print("管理模式。浏览器仅可提交请求，输入 apply 逐笔核对。")
        if demo.project_source.business_repository:
            print("业务仓库", json.dumps(demo.project_source.business_repository))
        print("输入 pair 后在工作台申请配对，再输入 confirm-workbench 并核对八位码。")
    elif demo.pairing:
        url += "/pair"
        print(f"独立配对页 {url}")
        print("请在私人终端输入 pair，在页面申请配对，再输入 confirm 核对。")
        if report_dir.get() is not None:
            print("confirm 仅授权进度。改用 confirm-reviews 仅授权待审报告 API，配对页不展示报告。")
    else:
        print(
            "打开 GitHub 进度 → 从本机刷新。在私人交互终端输入 handoff，"
            "将临时测试授权填入页面，60 秒内确认刷新并按回车清屏。"
        )
    print("revoke 撤销授权，quit 或 Ctrl+C 停止工作台。请勿输入真实凭据。", flush=True)
    if open_browser:
        try:
            if not webbrowser.open(url):
                print("请手动打开上方地址。")
        except (OSError, webbrowser.Error):
            print("请手动打开上方地址。")
    if concurrent:
        print(
            "面板已就绪，开始有界同步。输入 sync 查询状态，在 GitHub 进度页手动刷新。", flush=True
        )
        with background(*concurrent) as child:
            return _interact(demo, child)
    return _interact(demo, None)


def _interact(demo, child):
    while True:
        try:
            command = input("> ")
            if command == "sync" and child is not None:
                code = child.poll()
                if code is None:
                    print("同步进行中。")
                elif code == 0:
                    print("同步进程已结束，请核对缓存观测时间。")
                else:
                    print(
                        f"同步异常结束（{code}），请检查目录占用、限流或网络。面板仍可读取已有缓存。"
                    )
                continue
            if command == "apply" and getattr(getattr(demo,"project_source",None),"management",None):
                if not _private_terminal():
                    print("仅允许在私人终端核对。")
                    continue

                def confirm(request):
                    print("目标仓库",json.dumps(demo.project_source.repository))
                    details = request.copy()
                    details.pop("ticket", None)
                    message = details.pop("message", None)
                    print(json.dumps(details, sort_keys=True))
                    if message:
                        print("追加指令", json.dumps(message, ensure_ascii=False))
                    if request["action"] == "turn_resume":
                        print("将在原线程开启新轮次，可能消耗额度。")
                    return input("核对操作和参数后输入完整 request_id 确认，其他输入取消：") == request["request_id"]

                if demo.project_source.apply(confirm):
                    print("已收到操作回执，请刷新工作台核对结果。")
                else:
                    print("未确认成功，请核查请求、授权、版本与实际记录。不要自动重试。")
                continue
            if command == "quit":
                return
            reviews = command == "confirm-reviews" and report_dir.get() is not None
            project = command == "confirm-workbench" and getattr(demo, "project_source", None)
            if demo.pairing and (command in ("pair", "confirm") or reviews or project):
                if not _private_terminal():
                    print("仅允许私人交互终端发起或确认配对。")
                    continue
                if command == "pair":
                    demo.pairing.begin()
                    print("旧配对已失效，请在页面申请，60 秒内输入 confirm 核对。")
                else:
                    code = input("请输入本机配对页的八位核对码：")
                    if project:
                        ok = demo.pairing.confirm(code, workbench=True)
                        print("工作台配对有效期 15 分钟。写入仍须终端确认。" if ok else "配对失败，请重新输入 pair。")
                    elif demo.pairing.confirm(code, reviews=reviews):
                        print(
                            "配对成功，仅可读取待审报告 60 秒。"
                            if reviews
                            else "配对成功，可在 60 秒内重复读取本机进度。"
                        )
                    else:
                        print("配对失败，请重新输入 pair。")
                continue
            if command == "handoff" and not demo.pairing:
                if not _handoff(demo):
                    print("仅允许私人交互终端交接授权。")
            elif command == "revoke":
                if demo.pairing:
                    demo.pairing.revoke()
                demo.revoke("operator")
                print("已撤销。")
            elif demo.pairing:
                print("可用命令：pair、confirm、revoke、quit")
                if report_dir.get() is not None:
                    print("独立报告授权命令：confirm-reviews")
            else:
                print("可用命令：handoff、revoke、quit")
        except EOFError:
            return
