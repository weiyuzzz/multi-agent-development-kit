"""MADK 仓库专用管理工具。默认只读，项目写入限所有者。"""

import argparse
import json
import subprocess
import sys
from collections import Counter
from urllib.request import urlopen

OWNER = "weiyuzzz"
REPO = OWNER + "/multi-agent-development-kit"
TITLE = "MADK Development"
STAGES = dict(
    zip(
        ["triage", "ready", "assigned", "doing", "review", "acceptance", "done", "blocked"],
        ["待整理", "待开发", "已派单", "开发中", "待评审", "待验收", "已完成", "阻塞中"],
    )
)
VIEWS = {
    "总览": ("BOARD", ""),
    "V1 发布": ("TABLE", 'milestone:"V1.0 — Supervised Release"'),
    "桌面工作台": ("BOARD", 'label:"area:desktop"'),
    "Worker 运维": ("TABLE", 'label:"type:ops"'),
    "等待处理": (
        "TABLE",
        'label:"needs:device","needs:owner","needs:credentials","needs:review","stage:blocked"',
    ),
    "当前开发": ("BOARD", 'label:"stage:assigned","stage:doing"'),
    "待评审与验收": ("TABLE", 'label:"stage:review","stage:acceptance"'),
    "V2 规划": ("TABLE", 'milestone:"V2.0 — Administration"'),
    "Roadmap": ("ROADMAP", 'label:"type:epic"'),
    "已完成与历史归档": ("TABLE", "is:closed"),
}
PROJECT = "id url title closed public viewerCanUpdate template"
COMMON = "...on ProjectV2FieldCommon{id name dataType}"
FIELDS = COMMON + " ...on ProjectV2SingleSelectField{options{id name}}"
VIEW = """id name layout filter
 configuration{visibleFields(first:100){nodes{COMMON} pageInfo{hasNextPage}}}
 groupByFields(first:100){nodes{COMMON} pageInfo{hasNextPage}}
 verticalGroupByFields(first:100){nodes{COMMON} pageInfo{hasNextPage}}
 sortByFields(first:100){nodes{direction field{COMMON}} pageInfo{hasNextPage}}""".replace(
    "COMMON", COMMON
)
ITEM = """id isArchived content{...on Issue{id number state repository{nameWithOwner}}}
 fieldValueByName(name:"Status"){...on ProjectV2ItemFieldSingleSelectValue{name}}"""
NATIVE = [
    "TITLE",
    "LABELS",
    "MILESTONE",
    "ASSIGNEES",
    "PARENT_ISSUE",
    "SUB_ISSUES_PROGRESS",
    "LINKED_PULL_REQUESTS",
]


class Error(Exception):
    pass


def gh(*args, payload=None):
    try:
        result = subprocess.run(
            ["gh", *args],
            input=payload,
            encoding="utf-8",
            capture_output=True,
            check=False,
            timeout=60,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise Error("gh 不可用或超时，请回读后重试") from exc
    if result.returncode:
        detail = (result.stdout + result.stderr).lower()
        for key, message in [
            ("rate limit", "API 限流，等待额度恢复"),
            ("401", "认证失败"),
            ("bad credentials", "认证失败"),
            ("403", "权限不足或限流"),
            ("resource not accessible", "授权范围不足"),
        ]:
            if key in detail:
                raise Error(message)
        raise Error("gh 请求失败，检查网络、权限与 API 版本，写入结果须回读")
    return result.stdout


def graphql(query, **variables):
    data = json.loads(
        gh(
            "api",
            "graphql",
            "--input",
            "-",
            payload=json.dumps({"query": query, "variables": variables}),
        )
    )
    if data.get("errors") or not data.get("data"):
        raise Error("GraphQL 未完整返回，请检查权限和 Schema")
    return data["data"]


def pages(kind, selection, pid=None):
    root = "node(id:$id){...on ProjectV2{CONN}}" if pid else "user(login:$login){CONN}"
    args = {"id": pid} if pid else {"login": OWNER}
    declaration = "$id:ID!" if pid else "$login:String!"
    conn = (
        kind + "(first:50,after:$cursor){nodes{" + selection + "} pageInfo{hasNextPage endCursor}}"
    )
    query = "query(" + declaration + ",$cursor:String){" + root.replace("CONN", conn) + "}"
    seen = set()
    while True:
        page = graphql(query, **args)["node" if pid else "user"][kind]
        for node in page["nodes"]:
            if not node:
                raise Error("存在不可读记录，停止")
            yield node
        info = page["pageInfo"]
        if not info["hasNextPage"]:
            return
        cursor = info["endCursor"]
        if not cursor or cursor in seen:
            raise Error("分页游标异常")
        seen.add(cursor)
        args["cursor"] = cursor


def issues(public=False):
    path = f"repos/{REPO}/issues?state=open&per_page=100"
    if public:
        rows = []
        for page in range(1, 1001):
            with urlopen(f"https://api.github.com/{path}&page={page}", timeout=30) as response:
                batch = json.load(response)
            rows.extend(batch)
            if len(batch) < 100:
                break
        else:
            raise Error("分页未完成")
    else:
        rows = [
            json.loads(line)
            for line in gh(
                "api",
                "--paginate",
                path,
                "--jq",
                ".[] | select(.pull_request == null) | {number,labels,milestone,node_id,state,repository_url} | @json",
            ).splitlines()
            if line
        ]
    return [
        i
        for i in rows
        if "pull_request" not in i
        and i.get("state", "open") == "open"
        and i.get("repository_url", f"https://api.github.com/repos/{REPO}")
        == f"https://api.github.com/repos/{REPO}"
    ]


def labels(issue):
    return {label["name"] for label in issue["labels"]}


def gaps(issue):
    names = labels(issue)
    for prefix in ("type:", "stage:"):
        if sum(label.startswith(prefix) for label in names) != 1:
            yield f"expected one {prefix} label"
    if not any(label.startswith("area:") for label in names):
        yield "missing area"
    if not issue["milestone"] and issue["number"] != 51:
        yield "missing milestone"
    if sum(label.startswith("priority:") for label in names) > 1:
        yield "conflicting priorities"
    if "stage:blocked" in names and not any(label.startswith("needs:") for label in names):
        yield "missing blocker category"
    if "stage:done" in names:
        yield "open issue marked done"
    if "superseded" in names and "stage:blocked" not in names:
        yield "superseded task needs reconciliation"
    for prefix, values in (
        ("stage", STAGES),
        ("type", ["epic", "feature", "bug", "test", "ops", "docs"]),
        ("priority", ["P0", "P1", "P2", "P3"]),
    ):
        if any(x.startswith(prefix + ":") and x.split(":", 1)[1] not in values for x in names):
            yield f"unknown {prefix}"


def wanted(name):
    suffix = VIEWS[name][1]
    state = "" if suffix == "is:closed" else "is:open "
    return f"repo:{REPO} is:issue {state}{suffix}".strip()


def matches(issue, name):
    suffix = VIEWS[name][1]
    if suffix.startswith("milestone:"):
        return (issue["milestone"] or {}).get("title") == suffix.split('"')[1]
    if suffix.startswith("label:"):
        return bool(labels(issue).intersection(suffix.split('"')[1::2]))
    return not suffix


def unique(rows, name, key="name"):
    found = [r for r in rows if r[key].strip().casefold() == name.casefold()]
    if len(found) > 1:
        raise Error("同名资源不唯一 " + name)
    return found[0] if found else None


def find_project(number=None):
    if number is None:
        board = unique(pages("projectsV2", PROJECT), TITLE, "title")
    else:
        if number <= 0:
            raise Error("项目编号必须为正整数")
        query = (
            "query($login:String!,$number:Int!){user(login:$login){"
            "projectV2(number:$number){number " + PROJECT + "}}}"
        )
        owner = graphql(query, login=OWNER, number=number)["user"]
        board = owner and owner["projectV2"]
        if not board or board["number"] != number:
            raise Error(f"无法核实 {OWNER} 的项目 #{number}，不会创建新项目")
    if board and (board["closed"] or board["public"] or board["template"]):
        raise Error("目标项目已关闭、公开或为模板，请所有者核对")
    return board


def mutate(action, selection, **values):
    typename = action[0].upper() + action[1:] + "Input"
    query = "mutation($input:" + typename + "!){" + action + "(input:$input){" + selection + "}}"
    result = graphql(query, input=values)[action]
    if not result or not all(result.values()):
        raise Error(action + " 未确认成功")
    return next(iter(result.values()))


def snapshot(pid):
    return {
        kind: list(pages(kind, sel, pid))
        for kind, sel in [
            ("repositories", "id"),
            ("fields", FIELDS),
            ("views", VIEW),
            ("items", ITEM),
        ]
    }


def estimate(fields):
    choices = [
        f
        for f in fields
        if f["name"].casefold() in ("estimate", "fibonacci points", "points", "估算")
    ]
    if len(choices) > 1 or (choices and choices[0]["dataType"] != "NUMBER"):
        raise Error("估算字段有歧义或类型不符，保留原配置")
    return choices[0] if choices else None


def configure(pid, repo_id, state, new):
    fields = state["fields"]
    missing = [name for name in VIEWS if not unique(state["views"], name)]
    points = estimate(fields)
    status = unique(fields, "Status")
    if not any(r["id"] == repo_id for r in state["repositories"]):
        mutate("linkProjectV2ToRepository", "repository{id}", projectId=pid, repositoryId=repo_id)
    if not points:
        points = mutate(
            "createProjectV2Field",
            "projectV2Field{" + COMMON + "}",
            projectId=pid,
            name="Estimate",
            dataType="NUMBER",
        )
    if (
        new
        and status
        and not state["items"]
        and [o["name"] for o in status.get("options", [])] == ["Todo", "In Progress", "Done"]
    ):
        mutate(
            "updateProjectV2Field",
            "projectV2Field{" + COMMON + "}",
            fieldId=status["id"],
            singleSelectOptions=[
                {"name": name, "color": color, "description": "stage:" + key}
                for (key, name), color in zip(
                    STAGES.items(),
                    ["GRAY", "BLUE", "PURPLE", "YELLOW", "PINK", "ORANGE", "GREEN", "RED"],
                )
            ],
        )
    for name in missing:
        visible = [f["id"] for f in fields if f["dataType"] in NATIVE or f == status]
        if VIEWS[name][0] == "BOARD":
            visible = [
                f["id"] for f in fields if f["dataType"] in ("LABELS", "MILESTONE", "ASSIGNEES")
            ]
        else:
            visible.append(points["id"])
        # GitHub rejects visibleFieldIds for roadmap layouts.
        config = (
            {} if VIEWS[name][0] == "ROADMAP" else {"configuration": {"visibleFieldIds": visible}}
        )
        view = mutate(
            "createProjectV2View",
            "projectV2View{id}",
            projectId=pid,
            name=name,
            layout=VIEWS[name][0] + "_LAYOUT",
            **config,
        )
        mutate(
            "updateProjectV2View",
            "projectV2View{id filter}",
            viewId=view["id"],
            filter=wanted(name),
        )


def cards(state):
    result = {}
    for item in state["items"]:
        content = item.get("content") or {}
        if content.get("repository", {}).get("nameWithOwner") == REPO:
            if content["id"] in result:
                raise Error("同一 Issue 多张卡片")
            result[content["id"]] = item
    return result


def sync(pid, state, rows):
    existing = cards(state)
    status = unique(state["fields"], "Status")
    options = {o["name"]: o["id"] for o in (status or {}).get("options", [])}
    failed = False
    for issue in rows:
        key = issue["node_id"]
        try:
            item = existing.get(key)
            if not item:
                item = mutate(
                    "addProjectV2ItemById", "item{" + ITEM + "}", projectId=pid, contentId=key
                )
                existing[key] = item
            if item["isArchived"] or item.get("fieldValueByName") or list(gaps(issue)):
                continue
            target = next(v for k, v in STAGES.items() if "stage:" + k in labels(issue))
            if target in options:
                mutate(
                    "updateProjectV2ItemFieldValue",
                    "projectV2Item{id}",
                    projectId=pid,
                    itemId=item["id"],
                    fieldId=status["id"],
                    value={"singleSelectOptionId": options[target]},
                )
        except Error as exc:
            print(f"#{issue['number']} 未确认，回读后重试", exc)
            failed = True
            if "限流" in str(exc) or "授权" in str(exc) or "认证" in str(exc):
                break
    return failed


def field_names(conn):
    if conn is None or conn["pageInfo"]["hasNextPage"]:
        raise Error("视图字段读取不完整")
    return [
        r["field"]["name"] + " " + r["direction"] if "field" in r else r["name"]
        for r in conn["nodes"]
    ]


def verify(state, repo_id, rows):
    problems = []
    if not any(r["id"] == repo_id for r in state["repositories"]):
        problems.append("未关联仓库")
    fields = state["fields"]
    print("字段", [f["name"] for f in fields])
    for kind in NATIVE:
        if not any(f["dataType"] == kind for f in fields):
            problems.append("缺原生字段 " + kind)
    if not estimate(fields):
        problems.append("缺 Estimate")
    status = unique(fields, "Status") or {}
    if not set(STAGES.values()).issubset(o["name"] for o in status.get("options", [])):
        problems.append("Status 未配置八阶段，保留现状")
    items = cards(state)
    active = []
    for row in rows:
        item = items.get(row["node_id"])
        if not item or item["isArchived"]:
            problems.append(f"#{row['number']} " + ("已归档，需人工确认" if item else "缺卡"))
            continue
        active.append(row)
        current = (item.get("fieldValueByName") or {}).get("name")
        if not any(current == v and "stage:" + k in labels(row) for k, v in STAGES.items()):
            problems.append(f"#{row['number']} Status 与标签不一致，保留原值")
    print("本仓开放卡片", len(active), "项目返回条目", len(state["items"]))
    for name, (layout, _) in VIEWS.items():
        view = unique(state["views"], name)
        if not view:
            problems.append("缺视图 " + name)
            continue
        if view["filter"] != wanted(name) or view["layout"] != layout + "_LAYOUT":
            problems.append(name + " 筛选或布局有差异，保留已有配置")
        visible = field_names(view["configuration"]["visibleFields"])
        groups = field_names(view["verticalGroupByFields"])
        print(
            name,
            view["layout"],
            view["filter"],
            "显示",
            visible,
            "分组",
            field_names(view["groupByFields"]),
            "列",
            groups,
            "排序",
            field_names(view["sortByFields"]),
        )
        if (layout != "ROADMAP" and "Labels" not in visible) or (
            layout == "BOARD" and "Status" not in groups
        ):
            problems.append(name + " 请核对标签显示或看板列")
        if view["filter"] == wanted(name):
            count = (
                sum(matches(i, name) for i in active)
                if name != "已完成与历史归档"
                else sum(
                    not i["isArchived"] and i["content"]["state"] == "CLOSED"
                    for i in items.values()
                )
            )
            print("按返回卡片本地推算", count)
    for message in problems:
        print(message)
    return bool(problems)


def manage(mode, apply, rows, number=None):
    context = graphql(
        'query{viewer{login} repository(owner:"'
        + OWNER
        + '",name:"'
        + REPO.split("/")[1]
        + '"){id owner{id}}}'
    )
    repo = context["repository"]
    board = find_project(number)
    if apply and context["viewer"]["login"].casefold() != OWNER:
        raise Error("需所有者身份核实全部私有项目")
    new = False
    if not board:
        if mode == "dry-run":
            print(
                "未见同名项目，拟由所有者创建私有项目、关联仓库、配置 Status、Estimate 和视图并导入开放任务"
            )
            return False
        if mode != "init" or not apply:
            raise Error("未找到可见项目，请所有者运行 init --apply")
        created = mutate(
            "createProjectV2",
            "projectV2{" + PROJECT + "}",
            ownerId=repo["owner"]["id"],
            repositoryId=repo["id"],
            title=TITLE,
        )
        board = find_project()
        if not board or board["id"] != created["id"]:
            raise Error("新项目回读不匹配")
        new = True
    print(board["url"], board["title"], "可更新", board["viewerCanUpdate"])
    pid = board["id"]
    state = snapshot(pid)
    failed = False
    if apply:
        if not board["viewerCanUpdate"]:
            raise Error("缺少 Projects 写权限")
        if mode == "init":
            configure(pid, repo["id"], state, new)
            state = snapshot(pid)
        if not any(r["id"] == repo["id"] for r in state["repositories"]):
            raise Error("仓库尚未关联")
        failed = sync(pid, state, rows)
        state = snapshot(pid)
    return verify(state, repo["id"], rows) or failed


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "mode",
        nargs="?",
        default="audit",
        choices=["audit", "report", "dry-run", "init", "sync", "verify"],
    )
    parser.add_argument(
        "--project-number", type=int, help="仅使用所有者指定编号的现有项目，禁止新建"
    )
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--public", action="store_true", help="仅公开 REST 只读审计")
    args = parser.parse_args()
    if args.project_number is not None and args.mode in ("audit", "report"):
        parser.error("--project-number 仅用于项目命令")
    if args.apply and args.mode not in ("init", "sync"):
        parser.error("写入必须指定 init 或 sync")
    if args.public and args.mode not in ("audit", "report"):
        parser.error("--public 仅支持 audit/report")
    try:
        rows = issues(args.public)
        print(REPO, "开放任务", len(rows))
        findings = [(i["number"], msg) for i in rows for msg in gaps(i)]
        for number, msg in findings:
            print(f"#{number}", msg)
        print(
            "里程碑",
            dict(Counter((r["milestone"] or {}).get("title", "跨版本或缺失") for r in rows)),
        )
        print(
            "分类",
            dict(
                Counter(
                    l
                    for i in rows
                    for l in labels(i)
                    if l.startswith(("type:", "stage:", "priority:"))
                )
            ),
        )
        if args.mode != "audit":
            for name in VIEWS:
                print(
                    name,
                    wanted(name),
                    "开放任务预期",
                    [r["number"] for r in rows if matches(r, name)],
                )
        failed = False
        if args.mode not in ("audit", "report"):
            failed = manage(args.mode, args.apply, rows, args.project_number)
    except (Error, OSError, ValueError, KeyError, TypeError) as exc:
        print(str(exc) if isinstance(exc, Error) else "读取失败或响应结构异常", file=sys.stderr)
        raise SystemExit(2)
    raise SystemExit(int(failed or bool(findings)))


if __name__ == "__main__":
    main()
