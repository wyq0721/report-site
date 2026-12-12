"""待确认批次：明文数据只放在 GitCode 私有暂存仓，站点上只发布加密后的子页。

meta.json 的 triage_batches 列出批次：{"batch", "path", "staging_repo"}。
暂存仓（私有）里：
  data/<batch>.json      批次清单（我方分类、nightly 复现结果、暂存仓 issue 编号、社区 issue）
  data/page-password.txt 子页的访问密码（有暂存仓权限的人都能看到）
刷新时读取暂存仓的批次清单、密码和各 issue 的确认指令，生成用该密码加密的 <path>/index.html。
公开的 report-site 仓库里不保存任何明文条目。

确认方式（暂存仓 issue 的评论，每条指令独占一行；同一项以最后一条指令为准）：
  /confirm  /reject 原因  /dup 仓库#编号  /fixed  /class 安全问题|疑似安全|功能缺陷  /owner 姓名
有权限的同事也可以打标签：已确认 / 不是问题 / 重复 / 已修复（标签优先于评论）。
条目登记了社区 issue（community 字段）后，状态显示为“已提社区”。
"""
from __future__ import annotations

import base64
from concurrent.futures import ThreadPoolExecutor
import json
import os
import re
import urllib.parse
from pathlib import Path

LABEL_STATE = {"已确认": "confirmed", "不是问题": "rejected", "重复": "dup", "已修复": "fixed"}
CMD_STATE = {"confirm": "confirmed", "reject": "rejected", "dup": "dup", "fixed": "fixed"}
CLASS_NAME = {"安全问题": "sec", "安全": "sec", "疑似安全": "suspect", "疑似": "suspect", "功能缺陷": "func", "功能": "func"}
CMD_RE = re.compile(r"^\s*/(confirm|reject|dup|fixed|class|owner)\b[ \t]*(.*)$", re.M)
SPLIT_RE = re.compile(r"[ \t]+(?=/(?:confirm|reject|dup|fixed|class|owner)\b)")
PBKDF2_ITER = 310000


# ---------------------------------------------------------------- 暂存仓读写
def _get_file(api, repo, path):
    d = api("GET", f"/repos/{repo}/contents/{urllib.parse.quote(path)}?ref=main")
    return base64.b64decode(d["content"]).decode("utf-8"), d["sha"]


def load_batch(api, cfg):
    text, sha = _get_file(api, cfg["staging_repo"], f"data/{cfg['batch']}.json")
    pw, _ = _get_file(api, cfg["staging_repo"], "data/page-password.txt")
    return json.loads(text), sha, pw.strip()


def save_batch(api, cfg, batch, sha, message):
    name, email = os.environ["GC_NAME"], os.environ["GC_EMAIL"]
    who = {"name": name, "email": email}
    content = json.dumps(batch, ensure_ascii=False, indent=1) + "\n"
    api("PUT", f"/repos/{cfg['staging_repo']}/contents/{urllib.parse.quote('data/' + cfg['batch'] + '.json')}",
        {"content": base64.b64encode(content.encode()).decode(), "sha": sha, "branch": "main",
         "message": message, "author": who, "committer": who})


# ---------------------------------------------------------------- 确认指令
AUTOMATION_LOGINS = {os.environ.get("TRACKER_ISSUE_CREATOR", "wyq1213")}  # 批量确认、迁移说明等自动评论用的账号


def parse_comments(comments):
    """按时间顺序解析评论里的指令，返回 state / cls / owner / dup / note / by / at。"""
    out = {"log": []}
    for c in comments:
        who = (c.get("user") or {}).get("name") or (c.get("user") or {}).get("login") or ""
        at = (c.get("created_at") or "")[:16].replace("T", " ")
        login = (c.get("user") or {}).get("login") or ""
        # 最后处理人：评论里除指令外还写了实际内容（分析、根因、修复说明）才算；只发 /confirm 之类的只算确认
        rest = CMD_RE.sub("", SPLIT_RE.sub("\n", c.get("body") or "")).strip()
        if login and login not in AUTOMATION_LOGINS and len(rest) >= 20:
            out["touch"] = {"login": login, "name": who, "at": c.get("created_at") or ""}
        body = SPLIT_RE.sub("\n", c.get("body") or "")  # 一行里写多条指令（如 "/confirm /class 功能缺陷"）时拆开
        for cmd, arg in CMD_RE.findall(body):
            arg = arg.strip()
            if cmd in CMD_STATE:
                out.update(state=CMD_STATE[cmd], by=who, at=at, note=arg if cmd == "reject" else out.get("note", ""))
                if cmd == "dup" and arg:
                    out["dup"] = arg
            elif cmd == "class" and arg in CLASS_NAME:
                out["cls"] = CLASS_NAME[arg]
            elif cmd == "owner" and arg:
                out["owner"] = arg
            out["log"].append({"cmd": cmd, "arg": arg, "by": who, "at": at})
    return out


def _login(a):
    return (a.get("login") if isinstance(a, dict) else a) or None


def fetch(api, repo, batch):
    """拉取暂存仓全部 issue 的标签和评论数；只对有评论的 issue 读评论。"""
    issues, page = {}, 1
    while True:
        rows = api("GET", f"/repos/{repo}/issues?state=all&per_page=100&page={page}") or []
        for r in rows:
            issues[str(r["number"])] = r
        if len(rows) < 100:
            break
        page += 1
    cache_f = CACHE_DIR / "staging_comments.json"
    try:
        cache = json.loads(cache_f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        cache = {}

    def one(it):
        r = issues.get(str(it.get("staging")))
        if not r:
            return None
        ncom = int(r.get("comments") or 0)
        parsed = {"log": []}
        stamp = f"v3|{r.get('updated_at')}|{ncom}"
        hit = cache.get(str(it["staging"]))
        if ncom and hit and hit.get("stamp") == stamp:
            parsed = hit["parsed"]
        elif ncom:
            comments, p = [], 1
            while True:
                cs = api("GET", f"/repos/{repo}/issues/{it['staging']}/comments?per_page=100&page={p}") or []
                comments += cs
                if len(cs) < 100:
                    break
                p += 1
            comments.sort(key=lambda c: c.get("created_at") or "")
            parsed = parse_comments(comments)
            cache[str(it["staging"])] = {"stamp": stamp, "parsed": parsed}
        labels = sorted({(l.get("name") if isinstance(l, dict) else str(l)) for l in r.get("labels") or []})
        return it["id"], {"ncom": ncom, "labels": labels, "parsed": parsed, "assignee": _login(r.get("assignee"))}
    with ThreadPoolExecutor(WORKERS) as ex:
        out = dict(x for x in ex.map(one, batch["items"]) if x)
    try:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        cache_f.write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass
    return out


def resolve(it, st):
    """合并标签、评论指令和社区 issue，得到最终确认状态。"""
    st = st or {}
    p = st.get("parsed", {})
    state = p.get("state", "pending")
    for lab, s in LABEL_STATE.items():
        if lab in st.get("labels", []):
            state = s
    if it.get("community"):
        state = "filed"
    return {"touch": p.get("touch"), "state": state, "cls": p.get("cls"), "owner": p.get("owner", ""), "dup_by_dev": p.get("dup", ""),
            "by": p.get("by", ""), "at": p.get("at", ""), "note": p.get("note", ""), "ncom": st.get("ncom", 0),
            "log": p.get("log", [])[-6:]}


# ---------------------------------------------------------------- 加密页面
def encrypt(obj, password):
    """PBKDF2-SHA256 派生密钥，AES-256-GCM 加密；浏览器端用 WebCrypto 解密。"""
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
    salt, iv = os.urandom(16), os.urandom(12)
    key = PBKDF2HMAC(algorithm=hashes.SHA256(), length=32, salt=salt, iterations=PBKDF2_ITER).derive(password.encode())
    ct = AESGCM(key).encrypt(iv, json.dumps(obj, ensure_ascii=False).encode(), None)
    b = lambda x: base64.b64encode(x).decode()
    return {"s": b(salt), "i": b(iv), "c": b(ct), "n": PBKDF2_ITER}


AREA_GROUP = {"CodeGen": "codegen", "标准库": "std"}
WORKERS = 4
LIST_CREATOR = os.environ.get("TRACKER_ISSUE_CREATOR", "wyq1213")
CACHE_DIR = Path(os.path.expanduser("~/.cache/array-oob-tracker"))
SEV_NUM = {4: "crit", 3: "high", 2: "med", 1: "low"}
EXCLUDE_AREAS = {"运行时"}  # 运行时目录暂不跟踪


def community_items(findings):
    """已提社区的问题，换成与暂存仓条目相同的结构，统一在修复跟踪里展示。"""
    out = []
    for x in findings:
        a = x.get("area", "")
        if a in EXCLUDE_AREAS:
            continue
        g = "chir" if a.startswith("CHIR") else "llvm" if a.startswith("LLVM") else AREA_GROUP.get(a, "other")
        iss = x.get("issue") or {}
        ref = f"{iss.get('repo', '')}#{iss.get('number', '')}"
        out.append({"id": x["id"], "src": "community", "their_p": "", "group": g, "module": x.get("module", ""),
                    "title": x.get("title", ""), "security": x.get("security", "func"), "tags": [],
                    "sev": SEV_NUM.get(x.get("sev"), ""),
                    "reason": x.get("observed", ""), "their_nature": "", "their_reason": "", "dup": None,
                    "nightly": "COMMUNITY", "nightly_detail": "", "their_detail": x.get("root_cause", ""),
                    "owner": x.get("owner", ""), "owner_rule": x.get("owner_rule", ""), "found_by": x.get("found_by", ""),
                    "community": ref, "_url": f"https://gitcode.com/{iss.get('repo', '')}/issues/{iss.get('number', '')}",
                    "_c": {"state": "filed", "cls": None, "owner": "", "dup_by_dev": "", "by": "", "at": "", "note": "",
                           "ncom": 0, "log": []}})
    return out


def load_progress(api, cfg):
    try:
        text, _ = _get_file(api, cfg["staging_repo"], "data/progress.json")
        return json.loads(text).get("items", {})
    except Exception:
        return {}


def make_items(cfg, batch, status, findings=()):
    items = []
    for it in batch["items"]:
        x = dict(it)
        x["src"] = "staging"
        x["_c"] = resolve(it, status.get(it["id"]))
        x["_staging_assignee"] = (status.get(it["id"]) or {}).get("assignee")
        if it.get("staging"):
            x["_url"] = f"https://gitcode.com/{cfg['staging_repo']}/issues/{it['staging']}"
        items.append(x)
    have = {i["id"] for i in items}
    return regroup(merge_dups(items + [c for c in community_items(findings) if c["id"] not in have]))


# 根因在驱动（src/Driver：选项转发给 opt / LTO / 链接器、输出类型）的问题，单独归到“驱动”领域
DRIVER_IDS = {"AUDIT-124", "AUDIT-354", "AUDIT-450", "AUDIT-657", "AUDIT-799"}


def regroup(items):
    for x in items:
        if x["id"] in DRIVER_IDS:
            x["group"] = "driver"
    return items


def merge_dups(items):
    """同一个社区 issue 既有早先的发现、又有暂存仓迁移来的条目（各一行）时，是同一个问题记了两次：
    合并成一行，保留早先发现的编号，暂存仓编号作为别名显示。一个 issue 里本来就合提的多个问题不合并。"""
    by_ref = {}
    for x in items:
        if x.get("community"):
            by_ref.setdefault(x["community"], []).append(x)
    drop = set()
    for ref, xs in by_ref.items():
        com = [x for x in xs if x["src"] == "community"]
        stg = [x for x in xs if x["src"] == "staging"]
        if len(com) != 1 or len(stg) != 1:
            continue
        keep, dup = com[0], stg[0]
        keep["alias"] = dup["id"]
        keep["alias_url"] = dup.get("_url", "")
        for k in ("their_p", "nightly_detail", "tags"):
            if not keep.get(k) and dup.get(k):
                keep[k] = dup[k]
        drop.add(id(dup))
    return [x for x in items if id(x) not in drop]


SYNC_REPOS = {"cangjie_compiler", "llvm-project"}  # 编译器领域的公开仓
ISSUE_REF = re.compile(r"^(?:Cangjie/)?([\w-]+)#(\d+)$")


def _safe(api):
    def safe(*a, **k):
        try:
            return api(*a, **k)
        except SystemExit as e:
            return {"_error": str(e)[:160]}
    return safe


PR_REF = re.compile(r"(?:gitcode\.com/Cangjie/([\w-]+)/issues/|(?<![\w/])(?:Cangjie/([\w-]+))?#)(\d+)")
PR_SINCE = "2026-12-09"
PR_URL = re.compile(r"gitcode\.com/(Cangjie/[\w.-]+)/(?:pulls|merge_requests)/(\d+)")


def _pr_state(p):
    if p.get("merged_at"):
        return "merged"
    return "open" if p.get("state") in ("open", "opened") else "closed"


def fetch_public(api, items, progress):
    """读公开仓的 issue 状态和关联 PR，推导每个已提社区问题的自动进度。
    issue 按创建人批量列出；PR 只扫 PR_SINCE 以后创建的，按标题和正文里的 issue 链接关联。"""
    safe = _safe(api)
    pub = {}
    for name in SYNC_REPOS:
        page = 1
        while True:
            rows = safe("GET", f"/repos/Cangjie/{name}/issues?state=all&per_page=100&page={page}&creator={LIST_CREATOR}")
            if not isinstance(rows, list):
                break
            for r in rows:
                pub[(name, str(r.get("number")))] = r
            if len(rows) < 100:
                break
            page += 1
    want = {}
    for x in items:
        m = ISSUE_REF.match(x.get("community") or "")
        if m:
            want.setdefault((m.group(1), m.group(2)), []).append(x)
    missing = [k for k in want if k not in pub]

    def one(k):
        return k, safe("GET", f"/repos/Cangjie/{k[0]}/issues/{k[1]}")
    with ThreadPoolExecutor(WORKERS) as ex:
        for k, r in ex.map(one, missing):
            if isinstance(r, dict) and not r.get("_error"):
                pub[k] = r
    # PR：扫各仓近期 PR，正文/标题里提到的 issue 视为关联
    links = {}
    for name in sorted({k[0] for k in want} | SYNC_REPOS):
        page = 1
        while page <= 20:
            rows = safe("GET", f"/repos/Cangjie/{name}/pulls?state=all&sort=created&direction=desc&per_page=100&page={page}")
            if not isinstance(rows, list) or not rows:
                break
            for p in rows:
                txt = f"{p.get('title') or ''}\n{p.get('body') or ''}"
                for a, b, n in PR_REF.findall(txt):
                    k = (a or b or name, n)
                    if k in want:
                        links.setdefault(k, {})[f"{name}!{p['number']}"] = {
                            "repo": f"Cangjie/{name}", "number": p["number"], "title": p.get("title", ""),
                            "url": p.get("html_url") or f"https://gitcode.com/Cangjie/{name}/pulls/{p['number']}",
                            "state": _pr_state(p), "draft": bool(p.get("draft")) or "WIP" in (p.get("title") or "").upper(),
                            "author": _login(p.get("user")),
                            "at": p.get("merged_at") or p.get("updated_at") or p.get("created_at") or ""}
            if (rows[-1].get("created_at") or "") < PR_SINCE or len(rows) < 100:
                break
            page += 1
    # 页面上手填的 PR 链接
    manual = {}
    for pid, e in (progress or {}).items():
        for u in e.get("prs") or []:
            m = PR_URL.search(u)
            if m:
                manual[(m.group(1), m.group(2))] = None

    def onepr(k):
        return k, safe("GET", f"/repos/{k[0]}/pulls/{k[1]}")
    with ThreadPoolExecutor(WORKERS) as ex:
        for k, p in ex.map(onepr, list(manual)):
            if isinstance(p, dict) and not p.get("_error") and p.get("number"):
                manual[k] = {"repo": k[0], "number": p["number"], "title": p.get("title", ""),
                             "url": p.get("html_url") or "", "state": _pr_state(p),
                             "draft": bool(p.get("draft")) or "WIP" in (p.get("title") or "").upper(),
                             "author": _login(p.get("user")),
                             "at": p.get("merged_at") or p.get("updated_at") or ""}
    for k, xs in want.items():
        for x in xs:
            r = pub.get(k) or {}
            prs = list(links.get(k, {}).values())
            for u in ((progress or {}).get(x["id"]) or {}).get("prs") or []:
                m = PR_URL.search(u)
                p = manual.get((m.group(1), m.group(2))) if m else None
                if p and all(q["url"] != p["url"] for q in prs):
                    prs.append(p)
            x["_pub"] = {"state": r.get("state", ""), "assignee": _login(r.get("assignee")),
                         "created_at": r.get("created_at", ""), "closed_at": r.get("finished_at") or "",
                         "updated_at": r.get("updated_at", "")}
            x["filed_at"] = r.get("created_at", "")
            x["auto"] = auto_status(x["_pub"], prs)
    assign_handlers(items)
    manual_assignees(api, want, pub)
    return {"issues": len(want), "missing": len(missing), "linked": sum(1 for k in want if links.get(k)),
            "handled": sum(1 for x in items if x.get("_handler")),
            "gc_manual": sum(1 for x in items if x.get("_gcown"))}


def manual_assignees(api, want, pub):
    """找出有人直接在 GitCode 上改过负责人的 issue：读 issue 操作日志，最近一次改负责人的不是
    同步用的账号，就把当前负责人记为“GitCode 上手动指定”（x["_gcown"]）。日志按 issue 的
    updated_at 缓存，没变化的 issue 不重复读。"""
    safe = _safe(api)
    cache_f = CACHE_DIR / "assign_logs.json"
    try:
        cache = json.loads(cache_f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        cache = {}
    keys = [k for k in want if k[0] in SYNC_REPOS and _login((pub.get(k) or {}).get("assignee"))]

    def one(k):
        ck, upd = f"{k[0]}#{k[1]}", (pub.get(k) or {}).get("updated_at", "")
        c = cache.get(ck)
        if c and c.get("u") == upd and upd:
            return k, c.get("e")
        rows = safe("GET", f"/repos/Cangjie/{k[0]}/issues/{k[1]}/operate_logs?per_page=100")
        if not isinstance(rows, list):
            return k, (c or {}).get("e")
        ev = [r for r in rows if r.get("action_type") == "assignee"]
        e = max(ev, key=lambda r: _ts(r.get("created_at"))) if ev else None
        e = {"by": _login(e.get("user")), "at": e.get("created_at", "")} if e else None
        cache[ck] = {"u": upd, "e": e}
        return k, e
    with ThreadPoolExecutor(WORKERS) as ex:
        got = dict(ex.map(one, keys))
    try:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        cache_f.write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass
    for k, e in got.items():
        if e and e["by"] and e["by"] not in AUTOMATION_LOGINS:
            cur = _login(pub[k].get("assignee"))
            for x in want[k]:
                x["_gcown"] = {"login": cur, "by": e["by"], "at": e["at"]}


def assign_handlers(items):
    """最后处理人：暂存仓里评论过的开发、关联 PR 的作者，取时间最新的一个。"""
    for x in items:
        cands = []
        t = (x.get("_c") or {}).get("touch")
        if t and t.get("login"):
            cands.append((_ts(t.get("at")), t["login"], "暂存仓评论"))
        for p in (x.get("auto") or {}).get("prs") or []:
            if p.get("author") and p["author"] not in AUTOMATION_LOGINS:
                cands.append((_ts(p.get("at")), p["author"], "PR 作者"))
        if cands:
            at, who, why = max(cands)
            x["_handler"] = {"login": who, "why": why, "at": at}


def auto_status(pub, prs):
    """由 issue 状态和关联 PR 推导进度；返回 {status, at, why, prs} 或只有 prs。"""
    merged = [p for p in prs if p["state"] == "merged"]
    opened = [p for p in prs if p["state"] == "open"]
    out = {"prs": prs}
    if pub.get("state") == "closed":
        out.update(status="fixed" if merged else "closed", at=pub.get("closed_at") or pub.get("updated_at") or "",
                   why="issue 已关闭" + ("，PR 已合入" if merged else ""))
    elif merged:
        out.update(status="merged", at=max(p["at"] for p in merged), why="PR 已合入，issue 未关闭")
    elif opened:
        wip = all(p["draft"] for p in opened)
        out.update(status="wip" if wip else "review", at=max(p["at"] for p in opened),
                   why="有草稿 / WIP PR" if wip else "PR 检视中")
    return out


SEV_CN = {"crit": "严重", "high": "高", "med": "中", "low": "低"}
SEV_SEC = re.compile(r"#+\s*影响与严重性[^\n]*\n")
SEV_BOLD = re.compile(r"\*\*(严重|高|中|低)\*\*(?:（[^）\n]*(?:调整|标注)）)?")
CLS_CN = {"sec": "安全问题", "suspect": "疑似安全", "func": "功能缺陷"}
CLS_BOLD = re.compile(r"\*\*安全分类：(安全问题|疑似安全|功能缺陷)\*\*(?:（[^）\n]*(?:调整|标注)）)?")
CLS_LINE = re.compile(r"^安全分类：(安全问题|疑似安全|功能缺陷)(?:（[^）\n]*(?:调整|标注)）)?", re.M)


def rewrite_class(body, want, by, at, author):
    """把正文里的安全分类改成 want；返回 (新正文, 原分类)，不需要改时新正文为 None，找不到写的地方时原分类为 None。"""
    new = CLS_CN[want]
    hits = list(CLS_BOLD.finditer(body)) + list(CLS_LINE.finditer(body))
    if not hits:
        if author not in AUTOMATION_LOGINS:
            return None, None
        block = f"<!-- security-class -->\n> **安全分类：{new}**（{at} 由 {by} 在修复跟踪中标注）\n<!-- security-class -->\n\n"
        return block + body, "未标注"
    old = hits[0].group(1)
    if all(h.group(1) == new for h in hits):
        return None, old
    note = f"（{at} 由 {by} 从“{old}”调整）"
    out = CLS_BOLD.sub(lambda m: f"**安全分类：{new}**{note}", body)
    out = CLS_LINE.sub(lambda m: f"安全分类：{new}{note}", out)
    return out, old


def sync_class(api, items, progress):
    """页面上改过的安全分类写回公开 issue 正文（开头的安全分类块和“影响与严重性”里的安全分类行）。"""
    safe = _safe(api)
    rep = {"pushed": [], "failed": []}
    for x in items:
        e = (progress or {}).get(x["id"]) or {}
        want = e.get("cls")
        m = ISSUE_REF.match(x.get("community") or "")
        if want not in CLS_CN or not m or m.group(1) not in SYNC_REPOS:
            continue
        r = safe("GET", f"/repos/Cangjie/{m.group(1)}/issues/{m.group(2)}") or {}
        nb, old = rewrite_class(r.get("body") or "", want, e.get("by") or "报表", (e.get("at") or "")[:10],
                                (r.get("user") or {}).get("login"))
        if old is None:
            rep["failed"].append(f"{x['id']} {x['community']}: 正文里没有安全分类，且不是我方提交的 issue，未改动")
            continue
        if nb is None:
            continue
        u = safe("PATCH", f"/repos/Cangjie/{m.group(1)}/issues/{m.group(2)}", {"body": nb})
        if u and not u.get("_error"):
            rep["pushed"].append(f"{x['id']} {x['community']} {old} -> {CLS_CN[want]}")
        else:
            rep["failed"].append(f"{x['id']} {x['community']}: {(u or {}).get('_error', '')}")
    return rep


def sync_severity(api, items, progress):
    """页面上改过的严重性写回公开 issue 正文“影响与严重性”小节第一个加粗等级。"""
    safe = _safe(api)
    rep = {"pushed": [], "failed": []}
    for x in items:
        e = (progress or {}).get(x["id"]) or {}
        want = e.get("sev")
        m = ISSUE_REF.match(x.get("community") or "")
        if not want or not m or m.group(1) not in SYNC_REPOS:
            continue
        r = safe("GET", f"/repos/Cangjie/{m.group(1)}/issues/{m.group(2)}")
        body = (r or {}).get("body") or ""
        h = SEV_SEC.search(body)
        b = SEV_BOLD.search(body, h.end(), h.end() + 800) if h else None
        if not b:
            rep["failed"].append(f"{x['id']} {x['community']}: 正文里没找到“影响与严重性”的等级")
            continue
        if b.group(1) == SEV_CN[want]:
            continue
        note = f"**{SEV_CN[want]}**（{(e.get('at') or '')[:10]} 由 {e.get('by') or '报表'} 从“{b.group(1)}”调整）"
        nb = body[:b.start()] + note + body[b.end():]
        u = safe("PATCH", f"/repos/Cangjie/{m.group(1)}/issues/{m.group(2)}", {"body": nb})
        if u and not u.get("_error"):
            rep["pushed"].append(f"{x['id']} {x['community']} {b.group(1)} -> {SEV_CN[want]}")
        else:
            rep["failed"].append(f"{x['id']} {x['community']}: {(u or {}).get('_error', '')}")
    return rep


PHASE = {"todo": "todo", "fixing": "doing", "wip": "doing", "review": "doing", "merged": "done", "fixed": "done",
         "closed": "done", "isolated": "done", "invalid": "done", "dup": "done"}


def _ts(v):
    import datetime as _dt
    try:
        return _dt.datetime.fromisoformat((v or "").replace("Z", "+00:00")).timestamp()
    except ValueError:
        return 0.0


def status_of(x, progress):
    """和页面 statOf 一致：手填和自动推导取较新的一个。"""
    e = (progress or {}).get(x["id"]) or {}
    a = x.get("auto") or {}
    if e.get("status") and (not a.get("status") or _ts(e.get("at")) >= _ts(a.get("at"))):
        return e["status"]
    if a.get("status"):
        return a["status"]
    return {"rejected": "invalid", "dup": "dup", "fixed": "fixed"}.get((x.get("_c") or {}).get("state"), "todo")


def snapshot(api, cfg, items, progress, day):
    """每天一条进度快照，写入私有仓 data/history.json（同一天覆盖）。"""
    tracked = [x for x in items if x.get("community") or (x.get("_c") or {}).get("state") == "confirmed"]
    c = {"total": len(tracked), "todo": 0, "doing": 0, "done": 0, "sec_open": 0, "susp_open": 0}
    for x in tracked:
        ph = PHASE.get(status_of(x, progress), "todo")
        c[ph] += 1
        cls = ((progress or {}).get(x["id"]) or {}).get("cls") or (x.get("_c") or {}).get("cls") or x.get("security")
        if ph != "done" and cls == "sec":
            c["sec_open"] += 1
        if ph != "done" and cls == "suspect":
            c["susp_open"] += 1
    path = "data/history.json"
    for attempt in range(3):
        try:
            raw, sha = _get_file(api, cfg["staging_repo"], path)
            hist = json.loads(raw)
        except SystemExit:
            hist, sha = {"about": "修复跟踪每日快照（只统计已提社区或已确认的问题），由每晚刷新写入", "days": []}, None
        hist["days"] = [d for d in hist["days"] if d.get("date") != day] + [{"date": day, **c}]
        hist["days"].sort(key=lambda d: d["date"])
        body = {"content": base64.b64encode((json.dumps(hist, ensure_ascii=False, indent=1) + "\n").encode()).decode(),
                "message": f"修复跟踪快照 {day}", "branch": "main",
                "author": {"name": os.environ.get("GC_NAME", ""), "email": os.environ.get("GC_EMAIL", "")},
                "committer": {"name": os.environ.get("GC_NAME", ""), "email": os.environ.get("GC_EMAIL", "")}}
        if sha:
            body["sha"] = sha
        try:
            api("PUT" if sha else "POST", f"/repos/{cfg['staging_repo']}/contents/" + urllib.parse.quote(path, safe=""), body)
            return hist
        except SystemExit:
            continue
    return hist


def sync_owners(api, cfg, items, progress):
    """责任人同步为公开仓 issue 的负责人（assignee），只同步编译器领域仓库（SYNC_REPOS），不动暂存仓。
    页面上改过（或评论 /owner 指定）的以报表为准推送；没改过的，issue 上已有负责人时以 issue 为准
    并显示在报表上，没有时把默认责任人推送上去。"""
    def safe(*a, **k):
        try:
            return api(*a, **k)
        except SystemExit as e:
            return {"_error": str(e)[:160]}
    rep = {"pushed": [], "adopted": [], "failed": []}

    # 负责人取自 fetch_public 已读到的 issue 信息（x["_pub"]）
    known = {}
    for x in items:
        m = ISSUE_REF.match(x.get("community") or "")
        if m and "_pub" in x and x["_pub"].get("created_at"):
            known[(m.group(1), m.group(2))] = x["_pub"].get("assignee") or ""

    def look(x):
        m = ISSUE_REF.match(x.get("community") or "")
        if not (m and m.group(1) in SYNC_REPOS):
            return []
        if (m.group(1), m.group(2)) in known:
            return [(f"Cangjie/{m.group(1)}", m.group(2), known[(m.group(1), m.group(2))])]
        r = safe("GET", f"/repos/Cangjie/{m.group(1)}/issues/{m.group(2)}")
        return [(f"Cangjie/{m.group(1)}", m.group(2), _login((r or {}).get("assignee")))]
    with ThreadPoolExecutor(WORKERS) as ex:
        found = list(ex.map(look, items))
    for x, targets in zip(items, found):
        explicit = (progress.get(x["id"]) or {}).get("owner") or (x.get("_gcown") or {}).get("login") \
            or x.get("_c", {}).get("owner") or (x.get("_handler") or {}).get("login") or ""
        for repo, num, cur in targets:
            if not explicit and cur:
                x["_assignee"] = cur
                if cur != x.get("owner"):
                    rep["adopted"].append(f"{x['id']} {repo}#{num} {cur}")
                continue
            want = explicit or x.get("owner")
            if not want or want == cur:
                continue
            owner, name = repo.split("/")
            r = safe("PATCH", f"/repos/{owner}/issues/{num}", {"repo": name, "assignee": want})
            if r and not r.get("_error") and _login(r.get("assignee")) == want:
                rep["pushed"].append(f"{x['id']} {repo}#{num} -> {want}")
            else:
                rep["failed"].append(f"{x['id']} {repo}#{num} -> {want}: {(r or {}).get('_error', '')}")
    return rep


def build(template: Path, out: Path, cfg, batch, items, password, refreshed_at, progress=None, history=None):
    meta = {k: v for k, v in batch.items() if k != "items"}
    meta["staging_repo"] = cfg["staging_repo"]
    enc = encrypt({"items": items, "meta": meta, "refreshed_at": refreshed_at, "progress": progress or {},
                   "history": (history or {}).get("days", [])}, password)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(template.read_text(encoding="utf-8").replace("/*__ENC__*/null", json.dumps(enc)), encoding="utf-8")
