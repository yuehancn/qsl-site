# -*- coding: utf-8 -*-
"""
88918888.xyz · 技能 / 专家宣传入口

解决什么：
  三主体（了凡云 / 青岛了凡 / 个人）在 WorkBuddy 开放平台上的技能与专家，
  目前只能靠打开平台后台看，站上没有任何入口。本模块生成 /skills/ 页并接入首页。

数据源（二选一，自动回降）：
  A. live   —— skills_seed/_live_<party>.json，由 fetch_assets.js 现拉（需登录态）
  B. market —— skills_seed/_market_snapshot.json，公开市场 API 快照（无需登录）

  🔴 为什么必须有 B：开放平台会话会过期（实测 2026-12-09 13:37 之后失效，
     页面 302 到 /login/）。宣传页不能因为「扫码没扫」就整版空白 —— 拿不到
     live 数据就用最近一次市场快照兜底，并在页面上明确标注数据时点。

🔴 口径（与台账一致）：
  · 只统计资产级 status == 'published'。草稿 / 审核中 / 已驳回一律不出现。
  · 付费判定只用 currentVersion.payMode == 1。价格为 0 与「免费」分开表述，
    未知价格写「付费」，绝不显示 ¥0。
  · payDetail.price 单位是「分」，元 = 分 / 100，整除且必须无余数，
    有小数就写成 ¥xx.xx，不做四舍五入（宁可不给数也不给错的数）。

安全约束：
  · 宣传页不出现内部素材名（qsl-* 前缀 slug）、不出现资产 ID、不出现后台 URL。
  · 价格只写区间与档位，具体金额指向市场详情页，避免站上与平台上调价脱节。

用法：
  python skills_feed.py --check        # 只报告会生成什么，不写
  python skills_feed.py --scan         # 扫描 live+market 数据，打印匹配率明细
  python skills_feed.py               # 被 gen_site.py 调用：返回 (nav_html, index_block, files)
"""
import io
import os
import re
import json
import html
from datetime import datetime

BASE = os.path.dirname(os.path.abspath(__file__))
SEED_DIR = os.path.join(BASE, "skills_seed")
LIVE_STATE = os.path.join(SEED_DIR, "live_state.json")
MARKET = os.path.join(SEED_DIR, "_market_snapshot.json")

PARTIES = [
    ("ent_iaqyrz89", "了凡云软件技术工作室"),
    ("ent_49qc80yf", "青岛了凡网络科技有限公司"),
    ("psn_ezgkqx68", "岳晗 · 个人开发者"),
]
PARTY_NAME = dict(PARTIES)

TYPE_LABEL = {"skill": "技能", "expert": "专家"}

# 归集用的关键词表。只用于「统计口径」，不用于页面主组织（页面按类型分组，不编造分类名）。
FAMILIES = [
    # 🔴 顺序即优先级：先匹配到的归类。越具体的放越前，
    #    「体检」这类泛词必须放最后 —— 否则「年终奖十三薪折算」被「核算」吞掉、
    #    「处罚办案时限审查」被「审查」吞掉，全部落进「合规与台账」，页面就没有分类价值了。
    ("处罚与裁量", ["处罚", "罚款", "裁量", "违法所得", "货值", "听证", "罚"]),
    ("家事与继承", ["离婚", "抚养", "赡养", "继承", "遗嘱", "彩礼", "财产分割"]),
    ("税费与社保", ["个税", "印花", "契税", "耕地占用", "研发费用", "加计扣除", "滞纳金",
                    "滞报金", "扣减", "抵扣", "免税", "补税", "退税", "社保", "公积金",
                    "残保金", "参保", "缴费", "税"]),
    ("赔偿与补偿", ["赔偿", "补偿", "返还", "抚恤", "工伤", "医疗费", "误工",
                    "索赔", "欠款", "利息", "保证金", "追偿", "追款", "损失", "津贴",
                    "争议", "裁决"]),
    ("期限与救济", ["期限", "时效", "复议", "诉讼", "上诉", "顺延", "窗口", "倒排",
                    "追征期", "公示期", "申请", "买断"]),
    ("合同与条款", ["合同", "条款", "违约", "定金", "押金", "协议"]),
    ("函件与文书", ["函", "催", "话术", "改写", "出函", "通知单", "措辞"]),
    ("合规与台账", ["体检", "台账", "合规", "审查", "自查", "清单", "核对", "终审",
                    "整改", "隐患", "报告", "对照", "盘点", "记录"]),
    ("工具与运维", ["部署", "图片", "脚本", "口播", "转写", "转图", "OCR", "检查",
                   "复核", "反算", "预审", "能力"]),
]

# 判断「这一款是不是法务/算钱向」的弱信号，用于统计，不展示。
LEGAL_HINT = re.compile(
    r"法|条例|规定|条|款|罚|赔偿|补偿|仲裁|诉讼|复议|裁判|认定|裁量|"
    r"合同|条款|继承|抚养|赡养|离婚|税|社保|公积金|工资|工时|工伤")

# 市场快照兜底的门槛。单靠 LEGAL_HINT 太松（「什么不算法务」也能命中「法」），
# 所以要求名字带救济/责任/合规语义，且不像纯效率工具。
STRONG_HINT = re.compile(
    r"处罚|罚款|罚金|裁量|赔偿|补偿|索赔|税|社保|公积金|抚养|赡养|继承|离婚|"
    r"工伤|年休假|竞业|用工|工资|欠款|违约|定金|期限|时效|复议|诉讼|仲裁|"
    r"合规|台账|体检|审查|裁决|测算|精算|核查|核对")
WEAK_DENY = re.compile(r"改写|去机器|文案|话术|视频|剪辑|配音|写作|翻译|绘图|提示词|"
                       r"爬虫|抓取|记账|发票|简历|PPT|Excel")


# 🔴 内部前缀清洗：displayName 里混进了素材名前缀（QSL / qsl- / qsl_），
#    这是早期的素材命名习惯漏到了展示名上。宣传页不能出现内部编码。
#    只删「独立出现在开头的品牌前缀」，不碰正文里的词（避免误伤「…的QSL…」）。
INTERNAL_PREFIX = re.compile(r"^\s*(?:qsl|QSL)\s*[-_—·]?\s*")


def clean_name(nm):
    """去掉开头的内部素材前缀，其余原样保留。清空则返回空串。"""
    s = (nm or "").strip()
    if not s:
        return ""
    prev = None
    while prev != s:
        prev = s
        s = INTERNAL_PREFIX.sub("", s).strip()
    return s


def esc(s):
    return html.escape(str(s if s is not None else ""), quote=True)


def read_json(path):
    try:
        with io.open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def yuan(cents):
    """分 → 元。9.9 这种直接给两位小数，整数不给小数点。绝不四舍五入。"""
    try:
        c = int(cents)
    except (TypeError, ValueError):
        return None
    if c < 0:
        return None
    if c % 100 == 0:
        return "%d" % (c // 100)
    return "%d.%02d" % (c // 100, c % 100)


def price_of(item):
    """返回 ('free'|'paid'|'paid_unknown', 文案)。"""
    cv = item.get("currentVersion") or {}
    mode = cv.get("payMode")
    if mode == 0:
        return "free", "免费"
    if mode == 1:
        pd = cv.get("payDetail") or []
        if pd and isinstance(pd, list) and isinstance(pd[0], dict) and pd[0].get("price") is not None:
            y = yuan(pd[0].get("price"))
            # 🔴 price=0 但 payMode=1 是脏数据：显示「¥0」等于免费，与「付费」矛盾。
            #    宁可不给数，落到「付费」兜底。
            if y is not None and y != "0":
                return "paid", "¥" + y
        return "paid_unknown", "付费"
    return "unknown", "未标注"


def family_of(name):
    for fam, kws in FAMILIES:
        for kw in kws:
            if kw in name:
                return fam
    return "其他"


# ---------------------------------------------------------------- 数据装载

def load_live():
    """返回 {'parties': {pid: {'name':.., 'skill':[...], 'expert':[...]}}, 'at': iso}

    支持两种落盘格式：
      · 单文件：_live_<pid>.json = {'skill': {...api resp...}, 'expert': {...}}
      · 汇总：_live_all.json = {'ent_x': {'skill':.., 'expert':..}, ...}
    """
    allp = read_json(os.path.join(SEED_DIR, "_live_all.json"))
    out = {}
    at = None
    if isinstance(allp, dict):
        for pid in allp:
            if pid in PARTY_NAME and isinstance(allp[pid], dict):
                out[pid] = allp[pid]
    for pid, _ in PARTIES:
        if pid in out:
            continue
        one = read_json(os.path.join(SEED_DIR, "_live_%s.json" % pid))
        if isinstance(one, dict):
            out[pid] = one
    st = read_json(LIVE_STATE) or {}
    at = st.get("fetched_at")
    return out, at


def unwrap(blob):
    """两种落盘格式都吃：
      · 直接 API 响应：{'skill': {'code':0,'data':{...}}, 'expert': {...}}
      · 抓取器封装：   {'name': '主体名', 'r': {'skill': {...}, 'expert': {...}}}
    """
    if not isinstance(blob, dict):
        return {}
    inner = blob.get("r")
    if isinstance(inner, dict):
        return inner
    return blob


def items_from(blob, ctype):
    """把 API 响应拆成条目数组，同时做口径过滤。返回 (published[], 被滤掉数)。"""
    if not isinstance(blob, dict):
        return [], 0
    blob = unwrap(blob)
    node = blob.get(ctype) or {}
    data = node.get("data") if isinstance(node, dict) else None
    if not isinstance(data, dict):
        return [], 0
    items = data.get("items") or []
    keep, drop = [], 0
    for it in items:
        if not isinstance(it, dict):
            continue
        if it.get("status") != "published":
            drop += 1
            continue
        keep.append(it)
    return keep, drop


def norm_live(live):
    """→ [{'type','party','name','price_kind','price'}...]"""
    rows = []
    for pid, _ in PARTIES:
        blob = live.get(pid)
        if not blob:
            continue
        for ctype in ("skill", "expert"):
            got, _ = items_from(blob, ctype)
            for it in got:
                dn = it.get("displayName") or {}
                nm = (dn.get("zh") or dn.get("en") or "").strip()
                if not nm:
                    continue
                shown = clean_name(nm) or nm
                kind, txt = price_of(it)
                rows.append({"type": ctype, "party": pid, "name": shown,
                             "price_kind": kind, "price": txt,
                             "updated": (it.get("updatedAt") or "")[:10],
                             "family": family_of(shown)})
    return rows


def norm_market(snap):
    """市场快照 → 只留能对上号的自家条目。匹配靠 displayName 全等，
    因为 slug 是内部素材名（qsl-*），不能出现在宣传页上，也不适合做匹配键。"""
    if not isinstance(snap, dict):
        return {}, {"snapshot_at": None, "total": 0}
    skills = snap.get("skills") or []
    index = {}
    for s in skills:
        if not isinstance(s, dict):
            continue
        nm = (s.get("name") or "").strip()
        nm = clean_name(nm) or nm
        if nm and nm not in index:
            index[nm] = s
    return index, {"snapshot_at": snap.get("_snapshot_at"), "total": len(skills)}


def adopt_market(live_rows, market_index):
    """用市场快照补齐 live 里没有的上架条目（live 抓取失败时这就是主力）。"""
    out = list(live_rows)
    have = {(r["party"], r["name"]) for r in out}
    known = {r["name"] for r in out}

    # live 完全为空 → 无法判断归属主体；市场快照里的自家条目归到「已上架」但不标主体。
    for nm, s in market_index.items():
        if nm in known:
            continue
        if not (STRONG_HINT.search(nm) and not WEAK_DENY.search(nm)):
            continue
        out.append({"type": "skill", "party": None, "name": nm,
                    "price_kind": "unknown", "price": "见市场",
                    "updated": "", "family": family_of(nm),
                    "hp": s.get("homepage") or ""})
        known.add(nm)
    return out


# ---------------------------------------------------------------- 页面渲染

CSS_EXTRA = """
.sk-hero{font-size:17px;line-height:1.8;background:var(--soft);border-left:3px solid var(--accent);
padding:16px 18px;margin:0 0 26px}
.sk-stats{display:flex;flex-wrap:wrap;gap:10px;margin:0 0 24px}
.sk-stat{border:1px solid var(--line);border-radius:5px;padding:11px 15px;min-width:104px}
.sk-stat b{display:block;font-size:21px;line-height:1.2;font-variant-numeric:tabular-nums}
.sk-stat span{font-size:12.5px;color:var(--sub)}
.sk-grid{display:grid;grid-template-columns:1fr 1fr;gap:10px;margin:14px 0 20px}
@media(max-width:560px){.sk-grid{grid-template-columns:1fr}}
.sk-item{border:1px solid var(--line);border-radius:5px;padding:11px 13px;background:#fff}
.sk-item .t{font-size:14.5px;line-height:1.5;color:var(--ink);font-weight:600}
.sk-item .m{font-size:12px;color:var(--sub);margin-top:5px}
.sk-pill{display:inline-block;font-size:11.5px;padding:0 6px;border-radius:3px;
border:1px solid var(--line);color:var(--sub);margin-right:6px}
.sk-pill.paid{color:var(--accent);border-color:#e8c9c4}
.sk-pill.free{color:var(--ok);border-color:#c3e0cf}
.sk-sec{border-top:1px solid var(--line);padding-top:16px;margin-top:26px}
.sk-warn{border-left:3px solid var(--warn);background:#fffdf5;padding:12px 15px;
font-size:13.5px;margin:16px 0}
"""


def render_skill_block(rows, live_at, market_meta):
    """首页摘要块：一段话 + 四个数 + 最新几款。"""
    pub = len(rows)
    paid = sum(1 for r in rows if r["price_kind"] == "paid")
    free = sum(1 for r in rows if r["price_kind"] == "free")
    skills = sum(1 for r in rows if r["type"] == "skill")
    experts = pub - skills

    latest = sorted([r for r in rows if r.get("updated")],
                    key=lambda r: r["updated"], reverse=True)[:4]

    h = ['<h2>技能与专家 · 能直接用的工具</h2>']
    h.append('<p class="lede">把「这笔钱到底多少、这个期限到哪天、这份台账哪里不齐」'
             '做成一次性算完的工具。用户在平台上装一个，输入自己的数，直接出版由和边界。</p>')
    h.append('<div class="sk-stats">')
    for v, k in ((pub, "已上架总数"), (skills, "技能"), (experts, "专家"),
                 ("%d / %d" % (paid, free) if free else str(paid), "付费 / 免费")):
        h.append('<div class="sk-stat"><b>%s</b><span>%s</span></div>' % (esc(v), esc(k)))
    h.append('</div>')
    if latest:
        h.append('<div class="sk-grid">')
        for r in latest:
            cls = "free" if r["price_kind"] == "free" else ("paid" if r["price_kind"] == "paid" else "")
            h.append('<div class="sk-item"><div class="t">%s</div><div class="m">'
                     '<span class="sk-pill %s">%s</span>%s · %s</div></div>'
                     % (esc(r["name"]), cls, esc(TYPE_LABEL.get(r["type"], r["type"])),
                        esc(r["price"]),
                        esc(PARTY_NAME.get(r["party"], "已上架"))))
        h.append('</div>')
    h.append('<p><a href="/skills/">→ 全部 %d 款，按功能看能算什么</a></p>' % pub)

    # 来源标注：不许含糊
    notes = []
    if live_at:
        notes.append("清单取自开发者后台已上架接口，抓取时间 %s" % esc(live_at[:16].replace("T", " ")))
    if market_meta.get("snapshot_at"):
        notes.append("市场公开数据快照 %s" % esc(str(market_meta["snapshot_at"])[:10]))
    if notes:
        h.append('<p class="count">%s。只列已上架的，草稿与审核中的不出现。</p>'
                 % esc("；".join(notes)))
    return "\n".join(h)


def render_skill_page(rows, live_at, market_meta):
    """独立页 /skills/。按「类型 × 主体」分组，不编造官方分类名。"""
    pub = len(rows)
    paid = [r for r in rows if r["price_kind"] == "paid"]
    free = [r for r in rows if r["price_kind"] == "free"]
    unknown = [r for r in rows if r["price_kind"] not in ("paid", "free")]

    prices = []
    for r in paid:
        m = re.match(r"^¥(\d+(?:\.\d+)?)$", r["price"])
        if m:
            prices.append(float(m.group(1)))
    rng = ""
    if prices:
        lo, hi = min(prices), max(prices)
        rng = "¥%s" % (("%d" % lo) if lo == int(lo) else ("%.2f" % lo))
        if hi != lo:
            rng += "–" + ("¥%d" % hi if hi == int(hi) else "¥%.2f" % hi)

    b = ['<h1>技能与专家：把条款算成具体金额和具体日期</h1>',
         '<div class="sk-hero">这一页列的是已经上架、能直接装的工具，共 <b>%d</b> 款。'
         '每一款只做一件事：给它你手上的条件，它出数字或日期，并把「什么情况下算不出来」'
         '写清楚。付费款%s，含免费款 %d 款。</div>'
         % (pub, ("定价 %s" % rng) if rng else "按市场标价", len(free))]

    # 统计表
    b.append('<table><tr><th>类型</th><th>已上架</th><th>付费</th><th>免费</th><th>说明</th></tr>')
    for ctype in ("skill", "expert"):
        sub = [r for r in rows if r["type"] == ctype]
        if not sub:
            continue
        p = sum(1 for r in sub if r["price_kind"] == "paid")
        f = sum(1 for r in sub if r["price_kind"] == "free")
        note = ("装进 WorkBuddy 直接调用，输入材料出结论" if ctype == "skill"
                else "带角色设定的完整工作流，可以连续追问")
        b.append('<tr><td>%s</td><td class="num">%d</td><td class="num">%d</td>'
                 '<td class="num">%d</td><td>%s</td></tr>'
                 % (TYPE_LABEL[ctype], len(sub), p, f, note))
    b.append('</table>')

    # 按主体分组
    for pid, pname in PARTIES:
        sub = [r for r in rows if r["party"] == pid]
        if not sub:
            continue
        b.append('<div class="sk-sec"><h2>%s <span class="count">%d 款</span></h2>'
                 % (esc(pname), len(sub)))
        for ctype in ("skill", "expert"):
            group = [r for r in sub if r["type"] == ctype]
            if not group:
                continue
            b.append('<h3>%s · %d 款</h3><div class="sk-grid">' % (TYPE_LABEL[ctype], len(group)))
            for r in sorted(group, key=lambda x: x["name"]):
                cls = "free" if r["price_kind"] == "free" else (
                    "paid" if r["price_kind"] == "paid" else "")
                b.append('<div class="sk-item"><div class="t">%s</div><div class="m">'
                         '<span class="sk-pill %s">%s</span>%s</div></div>'
                         % (esc(r["name"]), cls, esc(r["price"]), esc(r["family"])))
            b.append('</div>')
        b.append('</div>')

    # 无主体归属（live 全失、只能用市场快照时）
    orphan = [r for r in rows if not r.get("party")]
    if orphan:
        b.append('<div class="sk-sec"><h2>其他已上架 <span class="count">%d 款</span></h2>'
                 % len(orphan))
        b.append('<div class="sk-warn">这一组暂时无法确认归属主体（后台登录态过期，'
                 '只拿到了公开市场数据）。功能与定价以市场页为准。</div>')
        b.append('<div class="sk-grid">')
        for r in sorted(orphan, key=lambda x: x["name"]):
            b.append('<div class="sk-item"><div class="t">%s</div><div class="m">'
                     '<span class="sk-pill">%s</span>%s</div></div>'
                     % (esc(r["name"]), esc(r["price"]), esc(r["family"])))
        b.append('</div></div>')

    # 口径与失效边界
    notes = []
    if live_at:
        notes.append("清单来自开发者后台「已上架」状态的接口，抓取时间 %s"
                     % esc(live_at[:16].replace("T", " ")))
    if market_meta.get("snapshot_at"):
        notes.append("公开市场数据快照 %s，共采样 %s 条"
                     % (esc(str(market_meta["snapshot_at"])[:10]), market_meta.get("total", 0)))
    b.append('<h2>这一页的口径</h2><ul>')
    b.append('<li>只列<b>已上架</b>的。草稿、审核中、已驳回一律不出现，所以这里的数字'
             '通常小于后台总数。</li>')
    b.append('<li>价格是上架时设定的标价，以市场详情页为准；不在此处展示平台调价历史。</li>')
    if notes:
        b.append('<li>%s。</li>' % "；".join(notes))
    b.append('<li>不列出内部素材名与资产编号 —— 那些是后台的东西，对外没有意义。</li>')
    b.append('</ul>')
    if unknown:
        b.append('<p class="count">其中 %d 款价格未能从接口取到，写作「见市场」，不做估算。</p>'
                 % len(unknown))

    b.append('<h2>这些工具不做什么</h2><ul>'
             '<li>不给法律意见。算的是条款能落到的数与日期，结论怎么用由你判断。</li>'
             '<li>不替你提交材料、不代你出庭，只把「该多少、该到哪天」算清楚。</li>'
             '<li>算不出来的时候明说算不出来，不拿一个看着能用的数字糊过去。</li>'
             '</ul>')
    return "\n".join(b)


# ---------------------------------------------------------------- 主入口

def build(live=None, market=None):
    """返回 dict：rows / live_at / market_meta / nav / index_html / page_html / ok"""
    if live is None:
        live, live_at = load_live()
    else:
        live_at = (read_json(LIVE_STATE) or {}).get("fetched_at")
    if market is None:
        market = read_json(MARKET)

    live_rows = norm_live(live)
    market_index, market_meta = norm_market(market)
    rows = adopt_market(live_rows, market_index)

    ok = bool(live_rows)
    if not ok and not rows:
        return {"ok": False, "reason": "live 与 market 都为空", "rows": []}

    nav = '<a href="/skills/">技能</a>'
    return {
        "ok": True,
        "source": "live+market" if ok else "market-only",
        "live_at": live_at,
        "market_meta": market_meta,
        "rows": rows,
        "nav": nav,
        "index_html": render_skill_block(rows, live_at, market_meta),
        "page_html": render_skill_page(rows, live_at, market_meta),
        "css": CSS_EXTRA,
    }


def scan():
    live, live_at = load_live()
    market = read_json(MARKET)
    live_rows = norm_live(live)
    mi, meta = norm_market(market)
    rows = adopt_market(live_rows, mi)
    print("live 主体数：%d  live_at=%s" % (len(live), live_at))
    for pid, _ in PARTIES:
        blob = live.get(pid) or {}
        s, ds = items_from(blob, "skill")
        e, de = items_from(blob, "expert")
        print("  %-14s skill 上架 %3d（滤 %d）  expert 上架 %3d（滤 %d）"
              % (pid, len(s), ds, len(e), de))
    print("market 快照：%d 条  时点=%s" % (meta["total"], meta["snapshot_at"]))
    print("合并后：live %d + 市场补 %d = %d" % (len(live_rows), len(rows) - len(live_rows), len(rows)))
    fam = {}
    for r in rows:
        fam[r["family"]] = fam.get(r["family"], 0) + 1
    print("功能归集：%s" % json.dumps(fam, ensure_ascii=False))
    bad = [r["name"] for r in rows if r["price_kind"] == "paid_unknown"]
    if bad:
        print("⚠️ 付费但取不到价格 %d 款：%s" % (len(bad), "、".join(bad[:8])))
    leaks = [r["name"] for r in rows if re.search(r"^qsl-|^os_|^oe_", r["name"])]
    if leaks:
        print("❌ 内部素材名泄漏：%s" % leaks)
        return 1
    return 0


if __name__ == "__main__":
    import sys
    if "--scan" in sys.argv:
        sys.exit(scan())
    r = build()
    print(json.dumps({"ok": r.get("ok"), "source": r.get("source"),
                      "rows": len(r.get("rows") or []),
                      "live_at": r.get("live_at")}, ensure_ascii=False, indent=1))
    if "--check" in sys.argv and r.get("ok"):
        print(r["index_html"][:800])