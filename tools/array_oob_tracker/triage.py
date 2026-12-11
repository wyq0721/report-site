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
def parse_comments(comments):
    """按时间顺序解析评论里的指令，返回 state / cls / owner / dup / note / by / at。"""
    out = {"log": []}
    for c in comments:
        who = (c.get("user") or {}).get("name") or (c.get("user") or {}).get("login") or ""
        at = (c.get("created_at") or "")[:16].replace("T", " ")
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
        stamp = f"{r.get('updated_at')}|{ncom}"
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
    return {"state": state, "cls": p.get("cls"), "owner": p.get("owner", ""), "dup_by_dev": p.get("dup", ""),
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
    return items + [c for c in community_items(findings) if c["id"] not in have]


SYNC_REPOS = {"cangjie_compiler", "llvm-project"}  # 编译器领域的公开仓
ISSUE_REF = re.compile(r"^(?:Cangjie/)?([\w-]+)#(\d+)$")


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

    # 先按创建人批量列出（每页 100 个，含负责人），列表里没有的再逐个读
    known = {}
    for name in SYNC_REPOS:
        page = 1
        while True:
            rows = safe("GET", f"/repos/Cangjie/{name}/issues?state=all&per_page=100&page={page}&creator={LIST_CREATOR}")
            if not isinstance(rows, list):
                break
            for r in rows:
                known[(name, str(r.get("number")))] = _login(r.get("assignee"))
            if len(rows) < 100:
                break
            page += 1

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
        explicit = (progress.get(x["id"]) or {}).get("owner") or x.get("_c", {}).get("owner") or ""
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


def build(template: Path, out: Path, cfg, batch, items, password, refreshed_at, progress=None):
    meta = {k: v for k, v in batch.items() if k != "items"}
    meta["staging_repo"] = cfg["staging_repo"]
    enc = encrypt({"items": items, "meta": meta, "refreshed_at": refreshed_at, "progress": progress or {}}, password)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(template.read_text(encoding="utf-8").replace("/*__ENC__*/null", json.dumps(enc)), encoding="utf-8")
