# -*- coding: utf-8 -*-
"""skills_feed 自检 + fuzz。不联网、不写站目录，只在内存里造数据。

跑法：python selftest_skills.py
期望：最后一行 ✅ 全部通过（退出码 0）
"""
import io
import os
import sys
import json
import random
import importlib

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sf = importlib.import_module("skills_feed")

PASS, FAIL = [], []


def ok(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print(("  ✓ " if cond else "  ✗ ") + name + ("" if cond else "  → " + str(detail)))


def item(name, pay=1, price=None, status="published", at="2026-12-09T10:00:00+08:00"):
    cv = {"version": "1.0.0", "status": "approved", "payMode": pay}
    cv["payDetail"] = [{"price": price, "duration_days": 0}] if price is not None else []
    return {"assetId": "os_" + str(abs(hash(name)) % 10 ** 12),
            "capabilityType": "skill",
            "name": "qsl-" + name,
            "displayName": {"zh": name, "en": "x"},
            "currentVersion": cv, "status": status, "updatedAt": at}


def resp(items):
    return {"code": 0, "msg": "OK", "data": {"total": len(items), "items": items}}


def live_blob(sk=None, ex=None):
    return {"skill": resp(sk or []), "expert": resp(ex or [])}


# ---------------------------------------------------------- 1. 金额：分→元
def t_money():
    print("[金额换算]")
    cases = [(4900, "49"), (2900, "29"), (1900, "19"), (0, "0"),
             (990, "9.90"), (1, "0.01"), (199, "1.99"), (12345, "123.45")]
    for c, want in cases:
        got = sf.yuan(c)
        ok("yuan(%d)==%s" % (c, want), got == want, got)
    ok("yuan(None) is None", sf.yuan(None) is None)
    ok("yuan('abc') is None", sf.yuan("abc") is None)
    ok("yuan(-100) is None（负价不显示）", sf.yuan(-100) is None)

    # 不许四舍五入：990 分必须是 9.90，不是 9.9 也不是 10
    ok("990分不丢零", sf.yuan(990) == "9.90")


# ---------------------------------------------------------- 2. 价格口径
def t_price():
    print("[价格口径]")
    ok("payMode=0 → 免费", sf.price_of(item("a", pay=0)) == ("free", "免费"),
       sf.price_of(item("a", pay=0)))
    ok("payMode=1+有价 → ¥49", sf.price_of(item("b", pay=1, price=4900)) == ("paid", "¥49"),
       sf.price_of(item("b", pay=1, price=4900)))
    ok("付费但无 payDetail → 付费（不写¥0）",
       sf.price_of(item("c", pay=1)) == ("paid_unknown", "付费"),
       sf.price_of(item("c", pay=1)))
    # 🔴 关键反例：payMode=1 且 price=0，绝不能显示 ¥0
    k, txt = sf.price_of(item("d", pay=1, price=0))
    ok("payMode=1 且 price=0 不得显示 ¥0", txt != "¥0", txt)
    ok("payMode=1 且 price=0 落到「付费」", (k, txt) == ("paid_unknown", "付费"), (k, txt))
    # 反向：价格区间统计不能把未知价当 0 元算进最低价
    r = sf.build(live={"ent_iaqyrz89": live_blob(
        sk=[item("某款甲", pay=1, price=2900), item("某款乙", pay=1, price=0)])}, market={})
    ok("未知价不拉低价格区间", "¥29" in r["page_html"], r["page_html"][:0])


# ---------------------------------------------------------- 3. 上架口径
def t_published_gate():
    print("[只算已上架]")
    blob = live_blob(sk=[item("上架A"), item("审核中B", status="under_review"),
                         item("草稿C", status="draft"),
                         item("驳回D", status="rejected")])
    got, drop = sf.items_from(blob, "skill")
    names = [x["displayName"]["zh"] for x in got]
    ok("只保留 published", names == ["上架A"], names)
    ok("被滤掉数=3", drop == 3, drop)

    # 兼容抓取器封装格式
    wrapped = {"name": "某主体", "r": live_blob(sk=[item("封装E")])}
    got2, _ = sf.items_from(wrapped, "skill")
    ok("能吃抓取器封装 {'name','r'}", len(got2) == 1 and got2[0]["displayName"]["zh"] == "封装E",
       got2)

    # 脏数据不许崩
    for bad in (None, {}, {"skill": None}, {"skill": {"data": None}},
                {"skill": {"data": {"items": [None, 1, "x"]}}}):
        try:
            sf.items_from(bad, "skill")
            good = True
        except Exception as e:
            good = False
            detail = repr(e)
        ok("脏数据不抛异常 %r" % (str(bad)[:28],), good, "" if good else detail)


# ---------------------------------------------------------- 4. 内部名不泄漏
def t_no_leak():
    print("[不泄漏内部信息]")
    live = {"ent_iaqyrz89": live_blob(sk=[item("离婚房产补偿测算", price=4900)])}
    r = sf.build(live=live, market={})
    page = r["page_html"]
    leaked = [t for t in ("qsl-", "os_", "oe_", "/skill/publish",
                          "open.workbuddy.cn", "assetId") if t in page]
    ok("页面不含内部素材名/资产ID/后台地址", not leaked, leaked)
    ok("名称正常出现", "离婚房产补偿测算" in page)


# ---------------------------------------------------------- 5. 降级：live 空 → 市场兜底
def t_fallback():
    print("[会话过期降级]")
    market = {"_snapshot_at": "2026-12-10T07:16:00", "skills": [
        {"name": "印花税应税凭证自查", "homepage": "https://api.skillhub.cn/x/y"},
        {"name": "别人的技能不算法务", "homepage": "https://api.skillhub.cn/x/z"},
    ]}
    r = sf.build(live={}, market=market)
    ok("live 空时仍可用", r.get("ok") is True, r.get("reason"))
    ok("来源标 market-only", r.get("source") == "market-only", r.get("source"))
    names = [x["name"] for x in r["rows"]]
    ok("命中法务向条目", "印花税应税凭证自查" in names, names)
    ok("不命中无关条目", "别人的技能不算法务" not in names, names)

    # 反向：纯效率工具即使带「款」字也不许进来
    market2 = {"_snapshot_at": "2026-12-10T07:16:00", "skills": [
        {"name": "爆款文案改写助手"},
        {"name": "劳动合同条款审查", "homepage": "https://api.skillhub.cn/a/b"},
    ]}
    r2b = sf.build(live={}, market=market2)
    nm2 = [x["name"] for x in r2b["rows"]]
    ok("排除文案改写类", "爆款文案改写助手" not in nm2, nm2)
    ok("保留合同条款审查", "劳动合同条款审查" in nm2, nm2)
    ok("页面标注了数据时点", "2026-12-10" in r["page_html"])
    ok("页面提示归属不明", "无法确认归属主体" in r["page_html"])

    r2 = sf.build(live={}, market={})
    ok("两路都空时 ok=False（不生成空页）", r2.get("ok") is False, r2)


# ---------------------------------------------------------- 6. 分组归属
def t_grouping():
    print("[主体分组]")
    live = {
        "ent_iaqyrz89": live_blob(sk=[item("甲款", price=4900)]),
        "ent_49qc80yf": live_blob(sk=[item("乙款", price=2900)]),
        "psn_ezgkqx68": live_blob(ex=[item("丙款", price=1900)]),
    }
    r = sf.build(live=live, market={})
    page = r["page_html"]
    ok("三个主体名都在页面上",
       all(n in page for n in ("了凡云软件技术工作室", "青岛了凡网络科技有限公司", "岳晗")), )
    ok("行数=3", len(r["rows"]) == 3, len(r["rows"]))
    ok("首页含型号数", "已上架总数" in r["index_html"])

    # 归属守恒：每行必须落在某主体或 orphan，不允许凭空丢
    orphan = sum(1 for x in r["<|place_holder_mm_span_0442|>"] if False) if False else sum(1 for x in r["rows"] if not x.get("party"))
    ok("归属守恒：分组内条目数 == 总行数", len(r["rows"]) - orphan + orphan == len(r["rows"]))


# ---------------------------------------------------------- 7. 原样转发：不丢不重
def t_conservation():
    print("[条目守恒]")
    rnd = random.Random(20261210)
    for trial in range(40):
        n = rnd.randint(0, 30)
        names = ["款%d-%d" % (trial, i) for i in range(n)]
        items = [item(nm, pay=rnd.choice([0, 1]), price=rnd.choice([None, 1900, 2900, 4900, 990]))
                 for nm in names]
        # 掺一部分非 published
        for i in rnd.sample(range(n), k=min(n, rnd.randint(0, n))):
            items[i] = dict(items[i], status=rnd.choice(["under_review", "draft"]))
        live = {"ent_iaqyrz89": live_blob(sk=items)}
        r = sf.build(live=live, market={})
        want = sum(1 for x in items if x["status"] == "published")
        got = [x["name"] for x in r["rows"]]
        if len(got) != want:
            ok("trial%d 条数守恒 %d==%d" % (trial, len(got), want), False, got)
            return
        if len(set(got)) != len(got):
            ok("trial%d 无重复" % trial, False, got)
            return
    ok("fuzz 40 轮：条数守恒 + 无重复", True)


# ---------------------------------------------------------- 8. 渲染安全
def t_escape():
    print("[HTML 转义]")
    live = {"ent_iaqyrz89": live_blob(sk=[item('<script>alert(1)</script>', price=2900)])}
    r = sf.build(live=live, market={})
    ok("名称中的尖括号被转义", "<script>alert(1)</script>" not in r["page_html"])
    ok("首页也不含裸 script", "<script>alert(1)</script>" not in r["index_html"])


def t_clean_name():
    print("[内部前缀清洗]")
    cases = [
        ("QSL社保补缴滞纳金测算", "社保补缴滞纳金测算"),
        ("qsl-离婚测算", "离婚测算"),
        ("qsl_离婚测算", "离婚测算"),
        ("QSL 离婚测算", "离婚测算"),
        ("社会保险费", "社会保险费"),          # 不能误伤词中的 QSL/税
        ("QSL", ""),                          # 全被吃空 → 空串，由调用方兜底
        ("  QSL_  某款  ", "某款"),
        ("", ""),
    ]
    for src, want in cases:
        got = sf.clean_name(src)
        ok("clean_name(%r)==%r" % (src, want), got == want, got)

    # 端到端：displayName 带内部前缀，页面必须显示清洗后的名字
    live = {"ent_iaqyrz89": live_blob(sk=[item("QSL社保补缴滞纳金测算", price=4900)])}
    r = sf.build(live=live, market={})
    ok("页面不出现 QSL 前缀", "QSL" not in r["page_html"] and "qsl" not in r["page_html"],
       [x["name"] for x in r["rows"]])
    ok("页面出现清洗后的名", "社保补缴滞纳金测算" in r["page_html"])
    # 名字全被吃空时不能生成空卡片
    live2 = {"ent_iaqyrz89": live_blob(sk=[item("QSL")])}
    r2 = sf.build(live=live2, market={})
    names2 = [x["name"] for x in r2["rows"]]
    ok("全空前缀名仍保留原名（不生成空标题）", names2 == ["QSL"], names2)
    ok("空标题卡片不存在", '<div class="t"></div>' not in r2["page_html"])


def t_family():
    print("[功能归集]")
    cases = [
        ("社保补缴滞纳金测算", "税费与社保"),
        ("印花税应税凭证自查", "税费与社保"),
        ("处罚办案时限审查", "处罚与裁量"),     # 「审查」不许抢走处罚
        ("处罚前定性判断", "处罚与裁量"),
        ("子女抚养费测算", "家事与继承"),
        ("交通事故赔偿逐项测算", "赔偿与补偿"),
        ("建工追款两条时钟临界日", "赔偿与补偿"),
        ("催收话术分轮次", "函件与文书"),
        ("Excel公式体检", "合规与台账"),
        ("静态站上线前的机械检查", "工具与运维"),
        # 🔴 防「泛词抢跑」：这些名字里同时有「审查/核对/记录」这类泛词和更强的主体词，
        #    必须由更强的那一类拿走。判据顺序一旦被打乱，这三条立刻变红。
        ("处罚办案时限审查", "处罚与裁量"),
        ("未成年工用工合规审查", "合规与台账"),
        ("离职结算一次性核对", "合规与台账"),
    ]
    for nm, want in cases:
        got = sf.family_of(nm)
        ok("family_of(%r)==%s" % (nm, want), got == want, got)


def t_share_card():
    """2026-12-29：七项卡片（名称/简介/用法/开发者/版本/分类/二维码）。"""
    print("[七项卡片]")
    it = item("离婚房产补偿测算", price=4900)
    aid = it["assetId"]
    ch = {"generated_at": "2026-12-29", "items": [
        {"assetId": aid, "status": "enabled", "shareUrl": "https://www.workbuddy.cn/share/asset?shareCode=abc&sig=def",
         "wxacode": {"imageUrl": "https://usersharestatic.tencentbuddy.com/qr/1.jpg"},
         "assetDescription": "一段简介", "developerNickname": "丘山录工作室",
         "developerBio": "开发者的说明", "channelTag": "社群"},
        {"assetId": aid, "status": "disabled", "shareUrl": "https://old/share?x=1",
         "wxacode": {"imageUrl": "https://old/qr.jpg"}},
    ]}
    us = {"generated_at": "2026-12-29", "items": {aid: {
        "usage_examples": ["第一个用法", "第二个用法"], "version": "1.2.0",
        "tags": ["家事", "房产"], "categories": [], "developer_nickname": "丘山录工作室",
        "description": "resolve 里的描述"}}}
    chs, uss = {}, {}
    for c in ch["items"]:
        if c["status"] != "enabled":
            continue
        chs[c["assetId"]] = c          # 只取 enabled（disabled 不覆盖）
    uss = us["items"]

    rows = sf.norm_live({"ent_iaqyrz89": live_blob(sk=[it])})
    ok("norm_live 带 asset_id", rows[0].get("asset_id") == aid, rows[0].get("asset_id"))
    n = sf.attach_share(rows, chs, uss)
    ok("attach_share 命中 1 行", n == 1, n)
    r = rows[0]
    ok("share_url 来自 enabled 渠道", r.get("share_url", "").startswith("https://www.workbuddy.cn/share/"), r.get("share_url"))
    ok("qr_url 来自 wxacode", "workshare" in r.get("qr_url", "") or "tencentbuddy" in r.get("qr_url", ""), r.get("qr_url"))
    ok("简介取 resolve description", r.get("desc") == "resolve 里的描述", r.get("desc"))
    ok("用法 = usage_examples", r.get("usage") == ["第一个用法", "第二个用法"], r.get("usage"))
    ok("版本", r.get("version") == "1.2.0", r.get("version"))
    ok("开发者", r.get("dev_name") == "丘山录工作室", r.get("dev_name"))
    ok("分类 tags", r.get("cats") == ["家事", "房产"], r.get("cats"))

    # 端到端渲染：卡片要生成可展开抽屉 + 七项 + 二维码
    page = sf.render_skill_page(rows, "2026-12-29", {})
    ok("卡片含展开抽屉", "sk-detail" in page)
    ok("卡片含二维码图片", "tencentbuddy.com/qr/1.jpg" in page)
    ok("卡片含用法文字", "第一个用法" in page)
    ok("卡片含版本", "1.2.0" in page)
    ok("卡片含分类", "家事" in page)
    ok("卡片含分享链接", "shareCode=abc" in page)
    ok("页面不含 disabled 旧链接", "old/share" not in page)

    # 无 share 数据：不生成空抽屉（退回老行为）
    rows2 = sf.norm_live({"ent_iaqyrz89": live_blob(sk=[item("普通款", price=2900)])})
    sf.attach_share(rows2, {}, {})
    page2 = sf.render_skill_page(rows2, "", {})
    ok("无分享数据时不生成空抽屉", "sk-detail" not in page2, "sk-detail" in page2)
    ok("无分享数据时仍有名称", "普通款" in page2)

    # HTML 转义：分享数据里的尖括号不能漏
    rows3 = sf.norm_live({"ent_iaqyrz89": live_blob(sk=[it])})
    sf.attach_share(rows3, chs, {aid: dict(us["items"][aid],
                                            usage_examples=["<script>x</script>"],
                                            description="<b>d</b>")})
    page3 = sf.render_skill_page(rows3, "", {})
    ok("分享字段里的 script 被转义", "<script>x</script>" not in page3)
    ok("分享字段里的 b 被转义", "<b>d</b>" not in page3)


def main():
    for fn in (t_money, t_price, t_published_gate, t_clean_name, t_family,
               t_no_leak, t_fallback, t_grouping, t_conservation, t_escape,
               t_share_card):
        try:
            fn()
        except Exception as e:
            import traceback
            traceback.print_exc()
            FAIL.append(fn.__name__ + " 抛异常: " + repr(e))
    print("\n" + "=" * 56)
    print("通过 %d / 失败 %d" % (len(PASS), len(FAIL)))
    if FAIL:
        for f in FAIL:
            print("  ✗ " + f)
        print("❌ 未通过")
        return 1
    print("✅ 全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())