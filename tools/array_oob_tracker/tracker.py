#!/usr/bin/env python3
"""Array / VArray 越界问题跟踪：刷新状态、生成站点页面、同步 GitCode 跟踪 issue。

数据在 reports/security-audit/array-oob-tracker/data/：
  findings.json  发现清单（每条一个问题）
  coverage.json  检视覆盖：风险模式、检视单元、检视记录、测试维度
  plan.json      排查计划
  meta.json      元信息（跟踪 issue 编号、站点地址等）
  status.json    由 refresh 从 GitCode API 拉取的 issue / PR 状态（自动生成）

子命令：
  refresh            拉取状态 → 生成页面 → 提交并推送
  set-issue ID REPO#N   给某条发现登记 issue（例如 set-issue 1-10 Cangjie/llvm-project#245），然后 refresh
  add-finding FILE      追加一条发现（JSON 对象），然后 refresh
  set-plan ID STATUS    修改排查计划状态（todo / doing / done / hold），然后 refresh
  triage-filed BATCH ID REPO#N  待确认批次中某项已提交社区 issue，然后 refresh

待确认批次（meta.json 的 triage_batches）：明文清单和访问密码只在 GitCode 私有暂存仓；refresh 时读取
清单和确认指令，生成加密的 <path>/index.html 子页。确认方式见 triage.py。

通用选项：--offline（不访问 API）、--no-push。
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
TRIAGE_TEMPLATE = Path(__file__).with_name("triage_template.html")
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
import threading
_RL_LOCK = threading.Lock()
_RL_TIMES = []
RATE_PER_MIN = 45  # GitCode 限制每账号每分钟 50 次


def _throttle():
    while True:
        with _RL_LOCK:
            t = time.time()
            while _RL_TIMES and t - _RL_TIMES[0] > 60:
                _RL_TIMES.pop(0)
            if len(_RL_TIMES) < RATE_PER_MIN:
                _RL_TIMES.append(t)
                return
            wait = 60 - (t - _RL_TIMES[0]) + 0.05
        time.sleep(wait)


def api(method, path, body=None, ok404=False):
    token = os.environ.get("GC_TOKEN")
    if not token:
        raise SystemExit("GC_TOKEN 未设置")
    data = json.dumps(body).encode() if body is not None else None
    for attempt in range(5):
        req = urllib.request.Request(API + path, data=data, method=method)
        req.add_header("Authorization", "Bearer " + token)
        req.add_header("Content-Type", "application/json")
        _throttle()
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                raw = r.read()
                return json.loads(raw) if raw else {}
        except urllib.error.HTTPError as e:
            if e.code == 404 and ok404:
                return None
            if e.code in (429, 500, 502, 503) and attempt < 4:
                time.sleep(20 * (attempt + 1) if e.code == 429 else 3 * (attempt + 1))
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
    def one(key):
        ref = parse_ref(key)
        o, r = ref["repo"].split("/")
        it = api("GET", f"/repos/{o}/{r}/issues/{ref['number']}", ok404=True)
        if not it:
            return key, old.get(key, {"state": "unknown"})
        prs = []
        linked = api("GET", f"/repos/{o}/{r}/issues/{ref['number']}/pull_requests", ok404=True) or []
        for p in linked:
            m = urllib.parse.urlsplit(p.get("html_url") or "").path.strip("/").split("/")
            repo = "/".join(m[:2]) if len(m) >= 4 and m[2] == "merge_requests" else ref["repo"]
            st = pr_state(repo, p.get("number") or p.get("iid"))
            if st:
                prs.append(st)
        return key, {"state": it.get("state"), "title": it.get("title"), "url": issue_url(ref),
                     "updated_at": it.get("updated_at"), "prs": prs}
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(6) as ex:
        issues = dict(ex.map(one, refs))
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


def build_triage(online, refreshed_at):
    """待确认批次子页：明文数据和密码从私有暂存仓读取，站点只写加密页面。离线时不重新生成。"""
    if not online:
        return
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import triage
    for cfg in load("meta.json").get("triage_batches", []):
        batch, _, password = triage.load_batch(api, cfg)
        status = triage.fetch(api, cfg["staging_repo"], batch)
        out = REPORT / cfg["path"] / "index.html"
        items = triage.make_items(cfg, batch, status, load("findings.json"))
        progress = triage.load_progress(api, cfg)
        pubrep = triage.fetch_public(api, items, progress)
        print("公开仓：%(issues)d 个 issue，逐个补读 %(missing)d 个，有关联 PR 的 %(linked)d 个，issue 上手动指定负责人的 %(gc_manual)d 个" % pubrep)
        # 责任人同步到公开 issue（cangjie_compiler、llvm-project）默认开启；TRACKER_SYNC_OWNERS=0 可关闭
        if os.environ.get("TRACKER_SYNC_OWNERS", "1") != "0":
            rep = triage.sync_owners(api, cfg, items, progress)
        else:
            rep = {"pushed": [], "adopted": [], "failed": []}
            print("责任人同步已关闭（TRACKER_SYNC_OWNERS=0）")
        print("责任人同步（公开仓）：推送 %d，沿用 issue 已有负责人 %d，失败 %d"
              % tuple(len(rep[k]) for k in ("pushed", "adopted", "failed")))
        for k in ("pushed", "adopted", "failed"):
            for line in rep[k]:
                print(f"  {k}: {line}")
        if os.environ.get("TRACKER_SYNC_SEVERITY", "1") != "0":
            srep = triage.sync_severity(api, items, progress)
            print("严重性写回公开 issue 正文：推送 %d，失败 %d" % (len(srep["pushed"]), len(srep["failed"])))
            for k in ("pushed", "failed"):
                for line in srep[k]:
                    print(f"  {k}: {line}")
        if os.environ.get("TRACKER_SYNC_CLASS", "1") != "0":
            crep = triage.sync_class(api, items, progress)
            print("安全分类写回公开 issue 正文：推送 %d，失败 %d" % (len(crep["pushed"]), len(crep["failed"])))
            for k in ("pushed", "failed"):
                for line in crep[k]:
                    print(f"  {k}: {line}")
        history = triage.snapshot(api, cfg, items, progress, refreshed_at[:10]) \
            if os.environ.get("TRACKER_SNAPSHOT", "1") != "0" else None
        triage.build(TRIAGE_TEMPLATE, out, cfg, batch, items, password, refreshed_at, progress, history)
        print(f"子页已生成（加密）：{out}")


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
        print(f"页面已生成：{REPORT / 'index.html'}")
        build_triage(online, status.get("refreshed_at", now()))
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


def cmd_triage_filed(args):
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import triage
    ref = parse_ref(args.ref)
    cfg = next((c for c in load("meta.json").get("triage_batches", []) if c["batch"] == args.batch), None)
    if not cfg:
        raise SystemExit(f"meta.json 中没有批次 {args.batch}")
    batch, sha, _ = triage.load_batch(api, cfg)
    it = next((x for x in batch["items"] if x["id"] == args.id), None)
    if not it:
        raise SystemExit(f"批次 {args.batch} 中没有 {args.id}")
    it["community"] = f"{ref['repo']}#{ref['number']}"
    assisted = os.environ.get("TRACKER_ASSISTED_BY", "Claude")
    triage.save_batch(api, cfg, batch, sha, f"{args.id} 已提交社区 issue {it['community']}\n\nAssisted-by: {assisted}\n"
                      f"Signed-off-by: {os.environ['GC_NAME']} <{os.environ['GC_EMAIL']}>")
    refresh(args, f"array-oob-tracker: 待确认批次 {args.batch} 的 {args.id} 已提交社区 issue")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--offline", action="store_true")
    ap.add_argument("--no-push", action="store_true")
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
    t = sub.add_parser("triage-filed")
    t.add_argument("batch")
    t.add_argument("id")
    t.add_argument("ref")
    args = ap.parse_args()
    {"refresh": refresh, "set-issue": cmd_set_issue, "add-finding": cmd_add_finding,
     "set-plan": cmd_set_plan, "triage-filed": cmd_triage_filed}[args.cmd](args)


if __name__ == "__main__":
    main()
