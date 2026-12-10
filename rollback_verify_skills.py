# -*- coding: utf-8 -*-
"""回滚验证：把 skills_feed 的关键判据逐个拆坏，确认自检真的变红且命中期望那条。

做法：备份 skills_feed.py → 逐项打补丁 → 跑 selftest → 记录是否红、红在哪条 →
      还原 → 最后校验 md5 与备份一致（不留改坏的内核）。

跑法：python rollback_verify_skills.py
"""
import io
import os
import sys
import shutil
import hashlib
import subprocess

BASE = os.path.dirname(os.path.abspath(__file__))
TARGET = os.path.join(BASE, "skills_feed.py")
BACKUP = os.path.join(BASE, "_skills_feed.py.orig")
SELF = os.path.join(BASE, "selftest_skills.py")


def md5(p):
    h = hashlib.md5()
    with io.open(p, "rb") as f:
        for c in iter(lambda: f.read(1 << 20), b""):
            h.update(c)
    return h.hexdigest()


def run_selftest():
    p = subprocess.run([sys.executable, SELF], cwd=BASE, capture_output=True,
                       text=True, encoding="utf-8", errors="replace")
    out = (p.stdout or "") + (p.stderr or "")
    fails = [ln.strip()[2:].strip() for ln in out.splitlines()
             if ln.strip().startswith("✗")]
    return p.returncode, out, fails


# (编号, 说明, 原文, 替换, 期望命中的失败关键词)
CASES = [
    ("R1", "放行未上架资产（去掉 status 过滤）",
     'if it.get("status") != "published":',
     'if False:',
     "只保留 published"),
    ("R2", "付费价取 0 也照显示",
     'if y is not None and y != "0":',
     'if y is not None:',
     "不得显示 ¥0"),
    ("R3", "元换算改成四舍五入/丢零",
     'return "%d.%02d" % (c // 100, c % 100)',
     'return "%g" % round(c / 100.0, 2)',
     "990分不丢零"),
    ("R4", "页面不转义名称",
     'def esc(s):\n    return html.escape(str(s if s is not None else ""), quote=True)',
     'def esc(s):\n    return str(s if s is not None else "")',
     "名称中的尖括号被转义"),
    ("R5", "降级阈值放宽成只要有「法」字",
     'if not (STRONG_HINT.search(nm) and not WEAK_DENY.search(nm)):',
     'if not LEGAL_HINT.search(nm):',
     "不命中无关条目"),
    ("R6", "不再标数据时点（悄悄用旧数据）",
     'notes.append("公开市场数据快照 %s，共采样 %s 条"\n                     % (esc(str(market_meta["snapshot_at"])[:10]), market_meta.get("total", 0)))',
     'pass',
     "页面标注了数据时点"),
    ("R7", "不清洗内部前缀（QSL 直接上宣传页）",
     'shown = clean_name(nm) or nm',
     'shown = nm',
     "页面不出现 QSL 前缀"),
    ("R8", "归集顺序被打乱（具体类被挤到泛类后面）",
     '("家事与继承", ["离婚", "抚养", "赡养", "继承", "遗嘱", "彩礼", "财产分割"]),',
     '("合规与台账", ["抚养", "审查"]),\n    ("家事与继承", ["离婚", "抚养", "赡养", "继承", "遗嘱", "彩礼", "财产分割"]),',
     "子女抚养费测算"),
    ("R9", "名称清洗吃空后不兜底（生成空标题）",
     'shown = clean_name(nm) or nm',
     'shown = clean_name(nm)',
     "保留原名"),
]

BAD_STATUS_NOTE = ("期望「变红但没命中」时先看是不是这行被别处兜住了："
                   "R1 若只报条数不符而不报状态，说明另有过滤层。")


def main():
    if not os.path.isfile(TARGET):
        print("❌ 找不到 %s" % TARGET)
        return 2
    shutil.copy2(TARGET, BACKUP)
    orig_md5 = md5(BACKUP)
    print("备份 %s  md5=%s" % (BACKUP, orig_md5))

    rc, out, fails = run_selftest()
    print("\n基线：退出码 %d，失败 %d 条 → %s"
          % (rc, len(fails), "✅ 全绿（符合预期）" if rc == 0 else "❌ 基线就红了"))
    if rc != 0:
        print("基线不绿，回滚验证无意义。先修自检。")
        shutil.copy2(BACKUP, TARGET)
        return 2

    results = []
    try:
        src0 = io.open(BACKUP, encoding="utf-8").read()
        for cid, desc, old, new, expect in CASES:
            if old not in src0:
                results.append((cid, desc, "SKIP", "锚点未找到"))
                print("\n%s %s → ⚠️ SKIP（锚点未找到）" % (cid, desc))
                continue
            broken = src0.replace(old, new, 1)
            with io.open(TARGET, "w", encoding="utf-8") as f:
                f.write(broken)
            rc2, out2, fails2 = run_selftest()
            hit = any(expect in x for x in fails2)
            status = "RED-HIT" if (rc2 != 0 and hit) else ("RED-MISS" if rc2 != 0 else "STILL-GREEN")
            results.append((cid, desc, status, fails2[:3]))
            print("\n%s %s" % (cid, desc))
            print("   退出码 %d  失败 %d 条  判定 %s" % (rc2, len(fails2), status))
            for x in fails2[:3]:
                print("     ✗ " + x[:90])
    finally:
        shutil.copy2(BACKUP, TARGET)
        # 语法兜底：万一补丁把文件写坏，这里一定报出来
        try:
            compile(io.open(TARGET, encoding="utf-8").read(), TARGET, "exec")
            syntax_ok = True
        except SyntaxError as e:
            syntax_ok = False
            print("\n❌ 还原后语法错误：%s" % e)
        rc3, _, _ = run_selftest()
        now_md5 = md5(TARGET)
        print("\n" + "=" * 60)
        print("还原校验：md5 %s  → %s" % (now_md5, "✅ 一致" if now_md5 == orig_md5 else "❌ 不一致"))
        print("还原后自检：退出码 %d → %s" % (rc3, "✅ 全绿" if rc3 == 0 else "❌ 仍红"))
        if os.path.isfile(BACKUP):
            os.remove(BACKUP)
            print("已删除备份 %s（不留 .orig 进打包）" % os.path.basename(BACKUP))

    print("\n小结：")
    bad = 0
    for cid, desc, status, extra in results:
        print("  %-3s %-8s %s" % (cid, status, desc))
        if status != "RED-HIT":
            bad += 1
    if bad:
        print("\n⚠️ %d 项未按预期变红 → %s" % (bad, BAD_STATUS_NOTE))
        return 1
    print("\n✅ 全部判据都能被拆坏（无假绿）")
    return 0


if __name__ == "__main__":
    sys.exit(main())