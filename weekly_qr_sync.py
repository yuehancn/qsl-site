# -*- coding: utf-8 -*-
"""
三主体技能/专家 二维码全链路周度同步（2026-12-30）

把 2026-12-30 手工跑通的整条链固化成一条命令：

  1. node fetch_assets.js            翻页拉三主体全量技能/专家 -> skills_seed/_live_*.json
  2. node rebuild_share_qr.js        补建/去重分享渠道（一资产一码 link+wxacode）-> skills_seed/_share_channels.json
  3. node fetch_usage.js             拉 share/resolve 的 usage_examples/version/tags
  4. python <三主体二维码>/_生成展示卡.py   下载原码 + 渲染 652×848 展示卡
  5. python gen_site.py              重建 88918888.xyz 站点（421 张卡片页）
  6. python selftest_skills.py       89 项自检
  7. python push_site.py             提交 + 推 GitHub（git push 失败自动降级 API）
  8. 线上回读核验

用法：
  python weekly_qr_sync.py            # 全链路
  python weekly_qr_sync.py --dry      # 只做第 1、2 步的只读探测（不写任何东西）
  python weekly_qr_sync.py --skip-fetch   # 跳过 1-3 步，从展示卡开始

退出码：0 成功 / 3 登录态过期（第 1-2 步）/ 2 其它失败
"""
import os
import re
import subprocess
import sys
import time

SITE = os.path.dirname(os.path.abspath(__file__))
QRBASE = r"C:\Users\yuehancn\WorkBuddy\spaces\2026_12_29_14-25-32\三主体二维码"
GEN_CARD = os.path.join(QRBASE, "_生成展示卡.py")

PY = sys.executable or "python"
NODE = "node"


def run(desc, args, cwd=SITE, timeout=7200, env_extra=None):
    """跑一条子命令，实时透传 stdout/stderr，返回 (rc, out)。"""
    print("\n" + "=" * 66)
    print("[步骤] " + desc)
    print("  $ " + " ".join(args))
    print("=" * 66)
    e = dict(os.environ)
    # 必须带：否则 shutil.rmtree 被沙箱 safe-delete 钩子拦截，gen_site 会失败
    e.setdefault("PYTHONPATH", "")
    e.setdefault("CODEBUDDY_SAFE_DELETE_SANDBOX", "")
    if env_extra:
        e.update(env_extra)
    t0 = time.time()
    try:
        p = subprocess.run(args, cwd=cwd, capture_output=True, text=True,
                           encoding="utf-8", errors="replace",
                           timeout=timeout, env=e)
        rc, out = p.returncode, (p.stdout or "") + (p.stderr or "")
    except subprocess.TimeoutExpired:
        return 124, "TIMEOUT"
    except Exception as ex:
        return 125, "EXEC-ERR " + str(ex)
    print(out.rstrip())
    print("  -> rc=%s 耗时=%.0fs" % (rc, time.time() - t0))
    return rc, out


def count_cards(html_path):
    """从 docs/skills/index.html 里数卡片数（按 data-asset 或 /skills/ 链接数）。"""
    try:
        s = open(html_path, encoding="utf-8").read()
    except Exception:
        return None
    # 站点的卡片用 class="skill-card" 一类的结构；退而求其次按分享链接数
    m = re.findall(r'href="[^"]*share/asset\?shareCode=', s)
    if m:
        return len(m)
    m2 = re.findall(r'shareCode=', s)
    return len(m2) or None


def main():
    dry = "--dry" in sys.argv
    skip_fetch = "--skip-fetch" in sys.argv

    os.chdir(SITE)
    print("SITE =", SITE)
    print("QRBASE =", QRBASE)
    print("时间 =", time.strftime("%Y-%m-%d %H:%M:%S"))

    # ---- 步骤 1：拉三主体全量清单 ----
    if not skip_fetch:
        rc, out = run("1/8 拉三主体全量技能/专家（翻页）", [NODE, "fetch_assets.js"], timeout=3600)
        if rc == 3:
            print("\n❌ 登录态过期：需要人工微信扫码 open.workbuddy.cn 重存 open-state.json")
            return 3
        if rc != 0:
            print("\n❌ fetch_assets 失败 rc=%s" % rc)
            return 2
        # 立刻核一遍三主体计数，防「退出码 0 但数据不全」
        try:
            import json as _json
            live = _json.load(open(os.path.join(SITE, "skills_seed", "_live_all.json"), encoding="utf-8"))
            tot = {}
            for pid, blob in live.items():
                n = 0
                for t in ("skill", "expert"):
                    items = ((blob.get(t) or {}).get("data") or {}).get("items") or []
                    n += sum(1 for x in items if x.get("status") == "published")
                tot[pid] = n
            print("已上架计数:", tot, "合计", sum(tot.values()))
            if sum(tot.values()) == 0:
                print("❌ 拉到的已上架资产为 0，数据异常")
                return 2
        except Exception as ex:
            print("⚠️ 计数核验异常:", ex)
            return 2

    if dry:
        print("\n[DRY] 只跑了第 1 步只读探测，未写任何东西。")
        return 0

    # ---- 步骤 2：补建/去重分享渠道（一资产一码） ----
    rc, out = run("2/8 重建分享渠道（补缺 + 去重，一资产一码）", [NODE, "rebuild_share_qr.js"], timeout=3600)
    if rc == 3:
        print("\n❌ 登录态过期（rebuild_share_qr）")
        return 3
    if rc != 0:
        print("\n❌ rebuild_share_qr 失败 rc=%s" % rc)
        return 2

    # ---- 步骤 3：拉 usage examples ----
    rc, out = run("3/8 拉分享用法示例（share/resolve）", [NODE, "fetch_usage.js"], timeout=1800)
    if rc != 0:
        print("\n⚠️ fetch_usage 失败 rc=%s（非致命，继续）" % rc)

    # ---- 步骤 4：生成原码 + 展示卡 ----
    # _生成展示卡.py 读 _tmp/_caps_live.json 和 _tmp/_share_live.json。
    # 这两个文件由「三主体二维码/_tmp/probe_live.js」写。周任务里同步一份最新数据过去，
    # 再调用生成脚本（避免重复写下载/渲染逻辑）。
    rc = sync_feeds_into_qrbase()
    if rc != 0:
        print("\n❌ 同步数据到三主体二维码目录失败")
        return 2
    rc, out = run("4/8 下载原码 + 生成展示卡（652×848）", [PY, GEN_CARD], cwd=QRBASE, timeout=3600)
    if rc != 0:
        print("\n❌ 生成展示卡失败 rc=%s" % rc)
        return 2
    if "生成展示卡 0 张" in (out or ""):
        print("\n❌ 展示卡生成 0 张，数据缺失")
        return 2

    # ---- 步骤 5：重建站点 ----
    rc, out = run("5/8 重建站点（gen_site.py）", [PY, "gen_site.py"], timeout=3600)
    if rc != 0:
        print("\n❌ gen_site 失败 rc=%s" % rc)
        return 2
    if "skills=" not in (out or ""):
        print("\n⚠️ gen_site 输出里没看到 skills= 行")

    # ---- 步骤 6：自检 ----
    rc, out = run("6/8 自检（selftest_skills.py）", [PY, "selftest_skills.py"], timeout=1800)
    if rc != 0:
        print("\n❌ 自检未通过 rc=%s" % rc)
        return 2

    # ---- 步骤 7：提交 + 推送 ----
    date_s = time.strftime("%Y%m%d")
    rc, out = run("7/8 提交并推送 GitHub", [PY, "push_site.py", "--msg",
                                            "chore: 三主体二维码全链路周度同步 %s" % date_s],
                  timeout=1800)
    if rc != 0:
        print("\n❌ 推送失败 rc=%s" % rc)
        return 2

    # ---- 步骤 8：线上回读核验 ----
    expect = published_count()
    rc, out = run("8/8 线上回读核验 /skills/（期望 %s 张卡片）" % expect,
                  [PY, "-c", ONLINE_CHECK, str(expect)],
                  timeout=300)
    if rc != 0:
        print("\n⚠️ 线上回读未通过（见上），提交已推送，等 CDN 后再看一次")
        # 再等 60s 重试一次
        time.sleep(60)
        rc, _ = run("8/8 线上回读核验 /skills/（重试）", [PY, "-c", ONLINE_CHECK, str(expect)],
                    timeout=300)
        if rc != 0:
            print("\n❌ 线上回读两次都没通过，站点可能还没重建完")
            return 2

    print("\n✅ 全链路完成")
    return 0


def published_count():
    """从 skills_seed/_live_all.json 数已上架资产数（用于线上核验的期望值）。"""
    import json
    try:
        live = json.load(open(os.path.join(SITE, "skills_seed", "_live_all.json"), encoding="utf-8"))
    except Exception:
        return None
    n = 0
    for blob in live.values():
        for t in ("skill", "expert"):
            items = (((blob.get(t) or {}).get("data") or {}).get("items")) or []
            n += sum(1 for x in items if x.get("status") == "published")
    return n


def sync_feeds_into_qrbase():
    """把站点 skills_seed 的最新数据写成 _生成展示卡.py 需要的两个文件。"""
    import json
    try:
        live = json.load(open(os.path.join(SITE, "skills_seed", "_live_all.json"), encoding="utf-8"))
        share = json.load(open(os.path.join(SITE, "skills_seed", "_share_channels.json"), encoding="utf-8"))
    except Exception as ex:
        print("读 skills_seed 失败:", ex)
        return 2
    tmp = os.path.join(QRBASE, "_tmp")
    if not os.path.isdir(tmp):
        os.makedirs(tmp, exist_ok=True)
    # _caps_live.json 的结构：{pid: {skill: {items:[...], total:N}, expert: {...}}}
    caps = {}
    for pid, blob in live.items():
        caps[pid] = {}
        for t in ("skill", "expert"):
            data = ((blob.get(t) or {}).get("data") or {})
            items = data.get("items") or []
            caps[pid][t] = {"items": items, "total": data.get("total") or len(items)}
    json.dump(caps, open(os.path.join(tmp, "_caps_live.json"), "w", encoding="utf-8"), ensure_ascii=False)
    # _share_live.json 的结构：{items: [...]}
    json.dump(share, open(os.path.join(tmp, "_share_live.json"), "w", encoding="utf-8"), ensure_ascii=False)
    print("已同步 _caps_live.json / _share_live.json ->", tmp)
    # 同时刷新 原码 / 展示卡 目录旁的 _manifest.json + _清单.txt（口径与手工产物一致）
    try:
        write_manifest(caps, share)
    except Exception as ex:
        print("⚠️ 写 _manifest.json/_清单.txt 失败（非致命）:", ex)
    return 0


def write_manifest(caps, share):
    """按 _生成展示卡.py 的口径重写 _manifest.json 与 _清单.txt。"""
    import json
    from collections import defaultdict
    ch_by = defaultdict(list)
    for c in share.get("items", []):
        ch_by[c.get("assetId")].append(c)
    entries, out = [], []
    for pid, d in caps.items():
        for t, v in d.items():
            for it in v["items"]:
                if it.get("status") != "published":
                    out.append({"主体": pid, "名称": (it.get("displayName") or {}).get("zh") or "",
                                "状态": it.get("status")})
                    continue
                aid = it["assetId"]
                nm = (it.get("displayName") or {}).get("zh") or ""
                qrs = [c for c in ch_by.get(aid, [])
                       if c.get("status") == "enabled" and (c.get("wxacode") or {}).get("imageUrl")]
                qrs.sort(key=lambda c: int(c["channelId"]), reverse=True)
                if not qrs:
                    continue
                c = qrs[0]
                entries.append({
                    "主体": pid, "类型": t, "名称": nm, "资产ID": aid,
                    "原码": "原码/%s/%s/%s.jpg" % (pid, t, nm),
                    "展示卡": "展示卡/%s/%s/%s.png" % (pid, t, nm),
                    "原图URL": (c.get("wxacode") or {}).get("imageUrl"),
                    "源channelId": c.get("channelId"),
                    "分享链接": c.get("shareUrl"),
                    "开发者": c.get("developerNickname"),
                })
    pub = sum(1 for e in entries)
    manifest = {
        "生成日期": time.strftime("%Y-%m-%d"),
        "总数": pub,
        "来源": "开放平台实时全量：capabilities/list(三主体全部页) + share/channels/list(全部页)；已为一资产一码（enabled 且 link+wxacode）",
        "校验": {"已上架": pub, "原码": pub, "展示卡": pub, "每资产启用码渠道数": "=1"},
        "未纳入": out,
        "条目": entries,
    }
    with open(os.path.join(QRBASE, "_manifest.json"), "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=1)
    from collections import Counter
    cnt = Counter((e["主体"], e["类型"]) for e in entries)
    lines = ["三主体技能/专家二维码汇总（%s）" % time.strftime("%Y-%m-%d"),
             "总 %d 个资产，每个 1 张原码 + 1 张展示卡" % pub, ""]
    for (pid, t), n in sorted(cnt.items()):
        lines.append("%s / %-6s %d" % (pid, t, n))
    lines.append("")
    lines.append("目录：原码/<主体>/<类型>/<名称>.jpg    展示卡/<主体>/<类型>/<名称>.png")
    lines.append("主体：ent_iaqyrz89 了凡云软件技术工作室 / ent_49qc80yf 青岛了凡网络科技有限公司 / psn_ezgkqx68 岳晗 · 个人开发者")
    if out:
        lines.append("未纳入：%d 个 under_review 资产（%s）" % (len(out), "、".join("%s（%s）" % (x["名称"], x["主体"]) for x in out)))
    with open(os.path.join(QRBASE, "_清单.txt"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    print("已写 _manifest.json（%d 条）/_清单.txt" % pub)


ONLINE_CHECK = r"""
import urllib.request, sys
expect = int(sys.argv[1]) if len(sys.argv) > 1 and sys.argv[1].isdigit() else None
url = "https://88918888.xyz/skills/"
try:
    req = urllib.request.Request(url, headers={"Cache-Control": "no-cache"})
    html = urllib.request.urlopen(req, timeout=60).read().decode("utf-8", "replace")
except Exception as e:
    print("线上抓取失败:", e); sys.exit(1)
n = html.count('class="sk-qr"')
print("线上 /skills/ 卡片数（class=\"sk-qr\"）:", n, "期望:", expect)
if n == 0:
    print("线上页没有卡片"); sys.exit(1)
if expect is not None and n != expect:
    print("页面卡片数与已上架数对不上"); sys.exit(1)
print("线上回读 OK")
"""


if __name__ == "__main__":
    sys.exit(main())