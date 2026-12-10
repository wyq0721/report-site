#!/usr/bin/env python3
"""Array / VArray 越界问题跟踪：刷新状态、生成站点页面、同步 GitCode 跟踪 issue。

数据在 reports/security-audit/array-oob-tracker/data/：
  findings.json  发现清单（每条一个问题）
  coverage.json  检视覆盖：风险模式、检视单元、检视记录、测试维度
  plan.json      排查计划
  meta.json      元信息（跟踪 issue 编号、站点地址等）
  status.json    由 refresh 从 GitCode API 拉取的 issue / PR 状态（自动生成）

子命令：
  refresh            拉取状态 → 生成页面 → 更新跟踪 issue 正文 → 提交并推送
  set-issue ID REPO#N   给某条发现登记 issue（例如 set-issue 1-10 Cangjie/llvm-project#245），然后 refresh
  add-finding FILE      追加一条发现（JSON 对象），然后 refresh
  set-plan ID STATUS    修改排查计划状态（todo / doing / done / hold），然后 refresh
  create-tracking-issue 一次性：在 cangjie_compiler 创建跟踪 issue 并写入 meta.json

通用选项：--offline（不访问 API）、--no-push、--no-issue。
环境变量：GC_TOKEN（GitCode API）、GC_NAME / GC_EMAIL（提交作者与 Signed-off-by）、
TRACKER_ASSISTED_BY（commit trailer 中的模型名，例如 Claude/claude-sonnet-5-5）。
token 只从环境变量读，不打印。
"""
from __future__ import annotations

import argparse
import datetime as dt
import html
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
REPORT = ROOT / "reports/security-audit/array-oob-tracker"
DATA = REPORT / "data"
TEMPLATE = Path(__file__).with_name("template.html")
API = "https://api.gitcode.com/api/v5"
TZ = dt.timezone(dt.timedelta(hours=8))
SEV = {4: "严重", 3: "高", 2: "中", 1: "低"}
SECCLS = {"sec": "安全问题", "suspect": "疑似安全", "func": "功能缺陷"}
SEC_RANK = {"sec": 0, "suspect": 1, "func": 2}
LV = ["O0", "O1", "O2", "Os", "Oz"]
LV_MARK = {"w": "✗", "k": "!", "o": "✓", "n": "–", "u": "·"}


def now() -> str:
    return dt.datetime.now(TZ).strftime("%Y-%m-%d %H:%M")


def load(name):
    return json.loads((DATA / name).read_text(encoding="utf-8"))


def save(name, obj):
    (DATA / name).write_text(json.dumps(obj, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


# ---------------------------------------------------------------- GitCode API
def api(method, path, body=None, ok404=False):
    token = os.environ.get("GC_TOKEN")
    if not token:
        raise SystemExit("GC_TOKEN 未设置")
    data = json.dumps(body).encode() if body is not None else None
    for attempt in range(5):
        req = urllib.request.Request(API + path, data=data, method=method)
        req.add_header("Authorization", "Bearer " + token)
        req.add_header("Content-Type", "application/json")
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                raw = r.read()
                time.sleep(0.35)
                return json.loads(raw) if raw else {}
        except urllib.error.HTTPError as e:
            if e.code == 404 and ok404:
                return None
            if e.code in (429, 500, 502, 503) and attempt < 4:
                time.sleep(3 * (attempt + 1))
                continue
            raise SystemExit(f"{method} {path} -> HTTP {e.code}: {e.read()[:300]!r}")
        except (urllib.error.URLError, TimeoutError, ConnectionError):
            if attempt < 4:
                time.sleep(3 * (attempt + 1))
                continue
            raise


def ref_key(ref):
    return f"{ref['repo']}#{ref['number']}"


def parse_ref(text):
    repo, num = text.split("#")
    if "/" not in repo:
        repo = "Cangjie/" + repo
    return {"repo": repo, "number": int(num)}


def issue_url(ref):
    return f"https://gitcode.com/{ref['repo']}/issues/{ref['number']}"


def pr_url(ref):
    return f"https://gitcode.com/{ref['repo']}/merge_requests/{ref['number']}"


def pr_state(repo, number):
    p = api("GET", f"/repos/{repo}/pulls/{number}", ok404=True)
    if not p:
        return None
    st = p.get("state")
    if st != "merged" and api("GET", f"/repos/{repo}/pulls/{number}/merge", ok404=True):
        st = "merged"
    return {"repo": repo, "number": number, "state": st, "title": p.get("title", ""),
            "url": pr_url({"repo": repo, "number": number})}


def fetch_status(findings):
    old = {}
    if (DATA / "status.json").exists():
        old = load("status.json").get("issues", {})
    issues = {}
    refs = []
    for f in findings:
        for ref in ([f["issue"]] if f.get("issue") else []) + f.get("related", []):
            if ref_key(ref) not in refs:
                refs.append(ref_key(ref))
    for key in refs:
        ref = parse_ref(key)
        o, r = ref["repo"].split("/")
        it = api("GET", f"/repos/{o}/{r}/issues/{ref['number']}", ok404=True)
        if not it:
            issues[key] = old.get(key, {"state": "unknown"})
            continue
        prs = []
        linked = api("GET", f"/repos/{o}/{r}/issues/{ref['number']}/pull_requests", ok404=True) or []
        for p in linked:
            m = urllib.parse.urlsplit(p.get("html_url") or "").path.strip("/").split("/")
            repo = "/".join(m[:2]) if len(m) >= 4 and m[2] == "merge_requests" else ref["repo"]
            st = pr_state(repo, p.get("number") or p.get("iid"))
            if st:
                prs.append(st)
        issues[key] = {"state": it.get("state"), "title": it.get("title"), "url": issue_url(ref),
                       "updated_at": it.get("updated_at"), "prs": prs}
    manual = {}
    for f in findings:
        for p in f.get("prs", []):
            k = f"{p['repo']}!{p['number']}"
            if k not in manual:
                manual[k] = pr_state(p["repo"], p["number"]) or {"state": "unknown", "url": pr_url(p), **p}
    return {"refreshed_at": now(), "issues": issues, "prs": manual}


def fix_status(f, status):
    """返回 (代码, 文字, 相关 PR 列表)。"""
    if not f.get("issue"):
        return "unfiled", "未提单", []
    it = status["issues"].get(ref_key(f["issue"]), {})
    prs = list(it.get("prs", []))
    for p in f.get("prs", []):
        s = status["prs"].get(f"{p['repo']}!{p['number']}")
        if s and all(not (x["repo"] == s["repo"] and x["number"] == s["number"]) for x in prs):
            prs.append(s)
    merged = any(p.get("state") == "merged" for p in prs)
    opened = any(p.get("state") in ("open", "opened") for p in prs)
    if it.get("state") == "closed":
        return ("fixed", "已修复", prs) if merged else ("closed", "已关闭", prs)
    if merged:
        return "merged", "PR 已合入，issue 未关闭", prs
    if opened:
        return "fixing", "修复中", prs
    return "open", "待修复", prs


# ---------------------------------------------------------------- coverage
def coverage_cells(cov):
    """每个 (单元, 风险模式) 的汇总结论：issue / concern / clean / todo / na。"""
    rank = {"issue": 3, "concern": 2, "clean": 1}
    cells = {}
    for u in cov["units"]:
        for p in cov["patterns"]:
            cells[(u["id"], p["id"])] = {"res": "todo" if p["id"] in u["applies"] else "na", "reviews": []}
    for r in cov["reviews"]:
        for pid in r["patterns"]:
            c = cells[(r["unit"], pid)]
            c["reviews"].append(r)
            if c["res"] in ("todo", "na") or rank[r["result"]] > rank.get(c["res"], 0):
                c["res"] = r["result"]
    return cells


# ---------------------------------------------------------------- render
def build_page(findings, cov, plan, meta, status):
    for f in findings:
        code, text, prs = fix_status(f, status)
        f["_fix"], f["_fix_text"], f["_prs"] = code, text, prs
        if f.get("issue"):
            f["_issue_url"] = issue_url(f["issue"])
            f["_issue_label"] = f"{f['issue']['repo'].split('/')[1]}#{f['issue']['number']}"
        f["_related"] = [{"label": f"{r['repo'].split('/')[1]}#{r['number']}", "url": issue_url(r)} for r in f.get("related", [])]
    blob = json.dumps({"findings": findings, "coverage": cov, "plan": plan, "meta": meta,
                       "refreshed_at": status.get("refreshed_at", "")}, ensure_ascii=False)
    blob = blob.replace("</", "<\\/")
    page = TEMPLATE.read_text(encoding="utf-8").replace("/*__DATA__*/null", blob)
    (REPORT / "index.html").write_text(page, encoding="utf-8")


def md_escape(s):
    return str(s).replace("|", "\\|").replace("\n", " ")


def build_issue_body(findings, cov, plan, meta, status):
    site = meta["site_url"]
    order = sorted(findings, key=lambda f: (SEC_RANK[f.get("security", "func")], -f["sev"], f["_fix"] != "unfiled", f["id"]))
    secc = {k: sum(1 for f in findings if f.get("security", "func") == k) for k in SECCLS}
    secopen = {k: sum(1 for f in findings if f.get("security", "func") == k and f["_fix"] not in ("merged", "fixed", "closed")) for k in SECCLS}
    tot = {}
    for f in findings:
        tot.setdefault(f["_fix"], 0)
        tot[f["_fix"]] += 1
    sevc = {s: sum(1 for f in findings if f["sev"] == s) for s in SEV}
    cells = coverage_cells(cov)
    cc = {}
    for c in cells.values():
        cc[c["res"]] = cc.get(c["res"], 0) + 1
    dims_todo = [(d["name"], v["value"], v["status"]) for d in cov["dimensions"] for v in d["values"] if v["status"] != "done"]

    L = []
    L += ["### 发生了什么问题？ | Describe the issue that occurred.", "",
          f"本 issue 汇总 Array / VArray 越界与优化正确性排查（起因见 [cangjie_compiler#1346](https://gitcode.com/Cangjie/cangjie_compiler/issues/1346)）中两个团队发现的全部问题，跟踪各责任田的修复进度，并记录已经检视过的范围。",
          "", f"**可筛选的完整报表（按严重性、责任田、修复状态筛选，含检视覆盖矩阵）：{site}**", "",
          f"本正文由脚本生成：每天自动核对一次 issue / PR 状态，有变化时更新；提交新 issue 后立即更新。正文更新时间：{status.get('refreshed_at', now())}（北京时间）。请不要手工编辑正文，修改意见请回复评论。", ""]
    L += ["### 期望行为是什么？ | What is the expected behavior?", "",
          "下表所列问题全部修复，并在修复 PR 中带上覆盖 O0 / O1 / O2 / Os / Oz 五个级别的回归用例。", ""]
    L += ["### 如何复现该缺陷 | How to reproduce the bug", "",
          "每个问题的最小复现、触发条件和受影响的优化级别见对应 issue；尚未提单的问题见报表中的展开说明。", ""]
    L += ["### 其他补充信息 | Additional information", "", "见下方“问题跟踪表”“检视覆盖”“排查计划”三节。", ""]
    L += ["### cjc版本信息 | cjc version information", "", f"复现基于 nightly `{meta['compiler']}`，平台：{meta['platform']}。", ""]
    L += ["### 分支版本信息 | Branch version information", "", "- [x] dev", "- [ ] main", "- [ ] release/1.0", "- [ ] release/OpenHarmony-release-6.0", ""]

    L += ["### 问题跟踪表", "",
          f"共 {len(findings)} 项。**安全问题 {secc['sec']}（未修复 {secopen['sec']}）、疑似安全 {secc['suspect']}（未修复 {secopen['suspect']}）**、功能缺陷 {secc['func']}；"
          f"按严重性：严重 {sevc[4]}、高 {sevc[3]}、中 {sevc[2]}、低 {sevc[1]}。表格按安全分类、再按严重性排序。"
          f"未提单 {tot.get('unfiled', 0)}、待修复 {tot.get('open', 0)}、修复中 {tot.get('fixing', 0)}、"
          f"PR 已合入 {tot.get('merged', 0)}、已修复 {tot.get('fixed', 0)}、已关闭 {tot.get('closed', 0)}。", "",
          "| 安全分类 | 严重性 | 问题 | 责任田 | 发现方 | issue | 修复状态 / PR | O0 O1 O2 Os Oz |",
          "|---|---|---|---|---|---|---|---|"]
    for f in order:
        iss = f"[{f['_issue_label']}]({f['_issue_url']})" if f.get("issue") else "未提单"
        prs = "、".join(f"[!{p['number']}]({p['url']}) {p.get('state', '')}" for p in f["_prs"])
        lv = " ".join(LV_MARK[c] for c in f["levels"])
        sc = SECCLS[f.get("security", "func")]
        sc = f"**{sc}**" if f.get("security") == "sec" else sc
        L.append(f"| {sc} | {SEV[f['sev']]} | {md_escape(f['title'])} | {f['area']} | {f['found_by']} | {iss} | {f['_fix_text']}{('：' + prs) if prs else ''} | `{lv}` |")
    L += ["", "五级结果：✗ 运行错误，! 编译期故障，✓ 正确，– 不适用，· 未用仓颉源码端到端复现（只有 IR 级或源码分析）。", ""]
    L += ["### 安全分类口径", "", meta.get("security_rule", ""), ""]
    L += ["### 严重性口径", "", meta["severity_rule"], ""]

    L += ["### 检视覆盖", "",
          f"按“检视单元（pass / 阶段）× 风险模式”记录已经检视过的范围，查过没问题的也保留，新增风险模式后所有适用单元自动变为“未检视”。"
          f"当前 {len(cov['units'])} 个单元、{len(cov['patterns'])} 类风险模式：发现问题 {cc.get('issue', 0)} 格、存疑 {cc.get('concern', 0)} 格、"
          f"检视无问题 {cc.get('clean', 0)} 格、**适用但未检视 {cc.get('todo', 0)} 格**。逐格明细见报表。", "",
          "| 风险模式 | 加入日期 | 未检视单元 |", "|---|---|---|"]
    for p in cov["patterns"]:
        todo = [u["name"] for u in cov["units"] if cells[(u["id"], p["id"])]["res"] == "todo"]
        L.append(f"| {p['id']} {md_escape(p['name'])} | {p['added']} | {len(todo)}：{md_escape('、'.join(todo[:6]))}{' 等' if len(todo) > 6 else ''} |")
    L += ["", "测试维度中未完成的项：", ""]
    for name, val, st in dims_todo:
        L.append(f"- {name}：{val}（{'部分覆盖' if st == 'partial' else '未覆盖'}）")
    L += [""]

    L += ["### 排查计划", "", "| 编号 | 事项 | 承担方 | 状态 |", "|---|---|---|---|"]
    stx = {"todo": "未开始", "doing": "进行中", "done": "已完成", "hold": "搁置"}
    for p in plan:
        L.append(f"| {p['id']} | {md_escape(p['title'])} | {p['owner']} | {stx[p['status']]} |")
    L += ["", "### 新提 issue 的要素", "",
          "新问题按仓库 bug-report 模板填写，并在模板之后增加：影响与严重性、触发条件、受影响的优化级别与平台、定位证据（关闭哪个 pass 后消失、源码位置）、关联 issue 与查重结论、证据等级、发现团队。", ""]
    return "\n".join(L)


# ---------------------------------------------------------------- git
def git(*args, check=True):
    return subprocess.run(["git", "-C", str(ROOT), *args], check=check, text=True, capture_output=True)


def sync():
    """推送前与 origin/main 对齐：只允许快进或 rebase 自己尚未推送的提交。"""
    git("fetch", "--depth=50", "origin", "main")
    r = git("rebase", "origin/main", check=False)
    if r.returncode:
        git("rebase", "--abort", check=False)
        raise SystemExit("与 origin/main 同步失败，请检查本地未推送的提交：\n" + r.stderr)


def commit(message):
    name, email = os.environ.get("GC_NAME"), os.environ.get("GC_EMAIL")
    if not name or not email:
        raise SystemExit("GC_NAME / GC_EMAIL 未设置")
    paths = [str(REPORT.relative_to(ROOT)), "tools/array_oob_tracker", "reports/security-audit/index.html"]
    git("add", "--", *paths)
    if not git("diff", "--cached", "--quiet", check=False).returncode:
        return False
    assisted = os.environ.get("TRACKER_ASSISTED_BY", "Claude")
    msg = f"{message}\n\nAssisted-by: {assisted}\nSigned-off-by: {name} <{email}>"
    git("-c", f"user.name={name}", "-c", f"user.email={email}", "commit", "-q", "-m", msg)
    return True


def push():
    r = git("-c", "push.negotiate=true", "push", "origin", "HEAD:main", check=False)
    return r.returncode == 0, r.stderr


# ---------------------------------------------------------------- commands
def refresh(args, message="array-oob-tracker: 刷新 issue / PR 状态与报表", mutate=None):
    """mutate(findings, cov, plan, meta) 在每次尝试时对最新数据重新执行，避免并发推送时丢失修改。"""
    online = not args.offline
    pushing = online and not args.no_push
    for attempt in range(4):
        if pushing:
            sync()
        findings, cov, plan, meta = load("findings.json"), load("coverage.json"), load("plan.json"), load("meta.json")
        if mutate:
            mutate(findings, cov, plan, meta)
            save("findings.json", findings)
            save("coverage.json", cov)
            save("plan.json", plan)
            save("meta.json", meta)
        if online:
            status = fetch_status(findings)
            save("status.json", status)
        else:
            status = load("status.json") if (DATA / "status.json").exists() else {"refreshed_at": now(), "issues": {}, "prs": {}}
        build_page(findings, cov, plan, meta, status)
        body = build_issue_body(findings, cov, plan, meta, status)
        (DATA / "tracking_issue.md").write_text(body, encoding="utf-8")
        print(f"页面已生成：{REPORT / 'index.html'}")
        if online and not args.no_issue and meta.get("tracking_issue"):
            update_tracking_issue(meta, body)
        if not pushing:
            return
        if not commit(message):
            print("没有变化，不提交")
            return
        ok, err = push()
        if ok:
            print("已推送到 origin/main")
            return
        print(f"推送被拒绝（第 {attempt + 1} 次），撤回本地提交，同步后重新生成：{err.strip()[-200:]}")
        git("reset", "--hard", "HEAD~1")
        time.sleep(3 * (attempt + 1))
    raise SystemExit("多次推送失败，请人工检查")


def update_tracking_issue(meta, body):
    t = meta["tracking_issue"]
    o, r = t["repo"].split("/")
    cur = api("GET", f"/repos/{o}/{r}/issues/{t['number']}")
    strip_ts = lambda b: re.sub(r"正文更新时间：[^（]*（北京时间）", "", b or "").strip()
    if strip_ts(cur.get("body")) == strip_ts(body):
        print("跟踪 issue 正文除时间外无变化，不更新（避免每天通知订阅者）")
        return
    api("PATCH", f"/repos/{o}/{r}/issues/{t['number']}", {"body": body})
    back = api("GET", f"/repos/{o}/{r}/issues/{t['number']}")
    if (back.get("body") or "").strip() != body.strip():
        raise SystemExit("跟踪 issue 正文读回不一致")
    print(f"跟踪 issue 已更新：{issue_url(t)}")


def find(findings, fid):
    f = next((x for x in findings if x["id"] == fid), None)
    if not f:
        raise SystemExit(f"没有编号为 {fid} 的发现")
    return f


def cmd_set_issue(args):
    ref = parse_ref(args.ref)

    def mutate(findings, cov, plan, meta):
        f = find(findings, args.id)
        f["issue"] = ref
        if args.sev:
            f["sev"] = args.sev
        if args.levels:
            f["levels"] = args.levels
        if args.evidence:
            f["evidence"] = args.evidence
        if args.remark:
            f["remark"] = args.remark
        if args.security:
            f["security"] = args.security
    find(load("findings.json"), args.id)
    refresh(args, f"array-oob-tracker: {args.id} 登记 {args.ref}", mutate)


def cmd_add_finding(args):
    new = json.loads(Path(args.file).read_text(encoding="utf-8"))
    need = {"id", "title", "sev", "security", "src", "rel", "area", "module", "levels", "evidence", "observed", "root_cause", "found_by"}
    miss = need - set(new)
    if miss:
        raise SystemExit("缺少字段：" + "、".join(sorted(miss)))
    for k, v in {"issue": None, "related": [], "prs": [], "remark": "", "case": None, "platform": "x86_64"}.items():
        new.setdefault(k, v)

    def mutate(findings, cov, plan, meta):
        if any(x["id"] == new["id"] for x in findings):
            raise SystemExit(f"编号 {new['id']} 已存在")
        findings.append(new)
    refresh(args, f"array-oob-tracker: 新增发现 {new['id']}", mutate)


def cmd_set_plan(args):
    def mutate(findings, cov, plan, meta):
        p = next((x for x in plan if x["id"] == args.id), None)
        if not p:
            raise SystemExit(f"没有编号为 {args.id} 的计划项")
        p["status"] = args.status
    refresh(args, f"array-oob-tracker: 计划 {args.id} 状态改为 {args.status}", mutate)


def cmd_create_tracking_issue(args):
    meta = load("meta.json")
    if meta.get("tracking_issue"):
        raise SystemExit("跟踪 issue 已存在：" + issue_url(meta["tracking_issue"]))
    findings, cov, plan = load("findings.json"), load("coverage.json"), load("plan.json")
    status = fetch_status(findings)
    save("status.json", status)
    build_page(findings, cov, plan, meta, status)
    body = build_issue_body(findings, cov, plan, meta, status)
    res = api("POST", "/repos/Cangjie/issues", {"repo": "cangjie_compiler", "title": "[Bug]: " + meta["title"] + "（汇总）",
                                                "body": body, "labels": "bug"})
    num = res.get("number") or res.get("iid")
    meta["tracking_issue"] = {"repo": "Cangjie/cangjie_compiler", "number": int(num)}
    save("meta.json", meta)
    print("已创建：" + issue_url(meta["tracking_issue"]))
    refresh(args, f"array-oob-tracker: 创建跟踪 issue cangjie_compiler#{num}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--offline", action="store_true")
    ap.add_argument("--no-push", action="store_true")
    ap.add_argument("--no-issue", action="store_true")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("refresh")
    s = sub.add_parser("set-issue")
    s.add_argument("id")
    s.add_argument("ref", help="例如 Cangjie/llvm-project#245 或 cangjie_compiler#1470")
    s.add_argument("--sev", type=int, choices=[1, 2, 3, 4])
    s.add_argument("--levels", help="五个字符，w/k/o/n/u，依次对应 O0 O1 O2 Os Oz")
    s.add_argument("--evidence", choices=["A", "B", "C", "D"])
    s.add_argument("--remark")
    s.add_argument("--security", choices=["sec", "suspect", "func"], help="安全分类：sec 安全问题 / suspect 疑似安全 / func 功能缺陷")
    a = sub.add_parser("add-finding")
    a.add_argument("file")
    p = sub.add_parser("set-plan")
    p.add_argument("id")
    p.add_argument("status", choices=["todo", "doing", "done", "hold"])
    sub.add_parser("create-tracking-issue")
    args = ap.parse_args()
    {"refresh": refresh, "set-issue": cmd_set_issue, "add-finding": cmd_add_finding,
     "set-plan": cmd_set_plan, "create-tracking-issue": cmd_create_tracking_issue}[args.cmd](args)


if __name__ == "__main__":
    main()
