import argparse
import os
import sqlite3
import subprocess
from pathlib import Path

from . import LaunchError, console, workbench
from .review_mode import ReviewError, review_mode


def main(argv=None):
    parser = argparse.ArgumentParser(allow_abbrev=False, description="启动本机中文工作台")
    parser.add_argument("--project-repository", help="只读私有项目仓库 OWNER/REPO")
    parser.add_argument("--business-repository", help="授权读取项目已登记的业务仓库 Issue、PR 与 CI")
    parser.add_argument("--heartbeat-dir", type=Path, help="可信的跨设备心跳同步目录")
    parser.add_argument("--session-links", type=Path, help="本机指定的只读会话关联证据文件")
    parser.add_argument("--host-state-dir", type=Path, help="可选本机 Worker Host 只读目录")
    parser.add_argument("--manage", action="store_true", help="启用须终端逐笔确认的 Leader 管理请求")
    parser.add_argument(
        "--codex-control", nargs=7,
        metavar=("PORT", "PROJECT", "AGENT", "ASSIGNMENT", "SESSION", "THREAD", "TURN"),
        help="绑定一个本机已运行的 Codex 轮次（需要 --manage）",
    )
    parser.add_argument("--global-registry", type=Path, help="已登记账号的私有全局目录（需要 --manage）")
    parser.add_argument("--state-dir", type=Path, required=True)
    parser.add_argument("--web-dist", type=Path, default=Path("web/dist"))
    parser.add_argument("--concurrent", action="store_true", help="配合 --live，面板就绪后并行同步")
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--cycles", type=int, default=1)
    parser.add_argument("--interval", type=int, default=120)
    parser.add_argument("--open", action="store_true")
    parser.add_argument(
        "--browser-session", action="store_true", help="打开独立配对入口，需私人终端确认"
    )
    parser.add_argument("--review-dir", type=Path, help="独立的只读报告目录，需启用浏览器配对")
    args = parser.parse_args(argv)
    if args.session_links and (
        not args.project_repository or args.session_links.is_symlink()
        or not args.session_links.is_file()
    ):
        parser.error("--session-links 需要可信文件和 --project-repository")
    if args.manage and not args.project_repository:
        parser.error("--manage 需要 --project-repository")
    if args.codex_control and not args.manage:
        parser.error("--codex-control 需要 --manage")
    if args.global_registry and not (args.manage and args.global_registry.is_dir()):
        parser.error("--global-registry 需要 --manage 和现有私有目录")
    if args.heartbeat_dir and (not args.project_repository or not args.heartbeat_dir.is_dir()):
        parser.error("--heartbeat-dir 需要有效同步目录和 --project-repository")
    if args.business_repository and not args.project_repository:
        parser.error("--business-repository 需要 --project-repository")
    if args.host_state_dir and not args.project_repository:
        parser.error("--host-state-dir 需要 --project-repository")
    if args.project_repository:
        args.browser_session = True
    try:
        with review_mode(
            args.review_dir,
            state=args.state_dir,
            dist=args.web_dist,
            browser_session=args.browser_session,
        ):
            return _run(args)
    except ReviewError as exc:
        print(exc)
        return 1


def _run(args):
    try:
        source = None
        if args.project_repository:
            from ..overview.source import ProjectSource

            token = os.getenv("MADK_LEADER_PAT") or os.getenv("GITHUB_TOKEN")
            if not token:
                raise LaunchError("请通过环境配置 MADK_LEADER_PAT 或 GITHUB_TOKEN。")
            management = None
            if args.manage:
                from ..github_client import GitHubClient
                from ..overview.management import Management

                credential = os.getenv("MADK_AGENT_CREDENTIAL")
                if not credential:
                    raise LaunchError("管理模式需要本机 MADK_AGENT_CREDENTIAL。")
                control = None
                if args.codex_control:
                    from ..codex_session.control import TurnControl, endpoint
                    from ..session_control import Target

                    port, project, agent, assignment, session, thread, turn = args.codex_control
                    try:
                        channel = endpoint(port, os.getenv("MADK_CODEX_WS_TOKEN"))
                    except ImportError as exc:
                        raise LaunchError("请安装 madk-core[control] 可选依赖。") from exc
                    except ValueError as exc:
                        raise LaunchError("请检查本机端口和 MADK_CODEX_WS_TOKEN。") from exc
                    control = TurnControl(
                        channel, Target(project, agent, assignment, session), thread, turn
                    )
                management = Management(
                    GitHubClient(token), args.project_repository, credential,
                    args.state_dir / "workbench-audit.jsonl", args.global_registry, control=control,
                )
            source = ProjectSource(
                args.project_repository, token, args.host_state_dir, management=management,
                business_repository=args.business_repository, heartbeat_dir=args.heartbeat_dir,
                session_links=args.session_links,
            )
        with workbench(
            args.state_dir,
            args.web_dist,
            browser_session=args.browser_session,
            project_source=source,
            live=args.live,
            concurrent=args.concurrent,
            cycles=args.cycles,
            interval=args.interval,
        ) as demo:
            console(
                demo,
                args.open,
                concurrent=(args.state_dir, args.cycles, args.interval)
                if args.concurrent
                else None,
            )
        print("工作台已停止。")
        return 0
    except KeyboardInterrupt:
        print("已中断，工作台已停止。")
        return 130
    except LaunchError as exc:
        print(exc)
    except (OSError, sqlite3.Error, ValueError, RuntimeError, subprocess.SubprocessError):
        print("启动或运行失败，请检查本机目录权限、Python 环境及端口。")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
