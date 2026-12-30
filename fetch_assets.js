// -*- coding: utf-8 -*-
/**
 * 拉三主体技能/专家清单（开放平台开放接口，只读）
 *
 * 为什么单独一个脚本：开放平台的清单接口必须带登录态（x-party-id 只是主体，
 * 真正鉴权靠 cookie）。所以走 Playwright 复用 open-state.json 的会话，
 * 在页面内 p.evaluate 里 fetch —— 手写 node fetch 会 403。
 *
 * 会话会过期（实测 2026-12-09 之后页面 302 到 /login/）。过期时本脚本
 * **不静默成功**：退出码 3，并且不覆盖上一次的成功数据，让上层的
 * skills_feed 去用市场快照兜底。
 *
 * 用法：
 *   node fetch_assets.js            # 拉三主体 → skills_seed/_live_<pid>.json
 *   node fetch_assets.js --all      # 另写一份 skills_seed/_live_all.json
 *
 * 退出码：0 成功 / 3 登录态过期 / 2 其它异常
 */
const PW = 'C:/Users/yuehancn/.workbuddy/binaries/node/workspace/node_modules/playwright';
const STATE = process.env.WB_STATE
  || 'E:/WorkBuddy/WorkBuddy开放平台/.playwright-cli/open-state.json';
const fs = require('fs');
const path = require('path');

// 🔴 必须与 skills_feed.py 的 SEED_DIR 一致（skills_seed/）。
//    2026-12-11 修：原为 __dirname，数据落在工程根目录，skills_feed 读不到，
//    导致每天抓的新数据白抓、页面一直用旧快照。
const OUT_DIR = path.join(__dirname, 'skills_seed');
const STATE_FILE = path.join(OUT_DIR, 'live_state.json');
if (!fs.existsSync(OUT_DIR)) fs.mkdirSync(OUT_DIR, { recursive: true });

const PARTIES = [
  ['ent_iaqyrz89', '了凡云软件技术工作室'],
  ['ent_49qc80yf', '青岛了凡网络科技有限公司'],
  ['psn_ezgkqx68', '岳晗 · 个人开发者'],
];

const API = '/api/v2/open-platform/capabilities/list';
const BODY = (t) => JSON.stringify({
  page: 1, pageSize: 200,
  filters: [{ name: 'capability_type', values: [t] }],
  withTrace: false,          // 🔴 关掉 trace，减少响应体积
});

(async () => {
  const { chromium } = require(PW);
  if (!fs.existsSync(STATE)) {
    console.error('ERR 找不到登录态文件：' + STATE);
    process.exit(2);
  }
  const b = await chromium.launch({ headless: false, channel: 'msedge', args: ['--no-proxy-server'] });
  const ctx = await b.newContext({ storageState: STATE });
  const p = await ctx.newPage();
  await p.goto('https://open.workbuddy.cn/skill/all', { waitUntil: 'domcontentloaded' });
  await p.waitForTimeout(5000);

  // 先判定登录态：过期时页面会被 302 到 /login/，此时任何 fetch 都返回 HTML
  const url = p.url();
  const gone = /\/login/.test(url);
  const probe = await p.evaluate(async () => {
    const r = await fetch('/api/v2/open-platform/capabilities/list', {
      method: 'POST', credentials: 'include',
      headers: { 'Content-Type': 'application/json', 'x-party-id': 'ent_iaqyrz89' },
      body: JSON.stringify({ page: 1, pageSize: 1, filters: [],
        withTrace: false }),
    });
    const t = await r.text();
    return { status: r.status, head: t.slice(0, 40) };
  }).catch(e => ({ status: -1, head: 'ERR ' + e.message }));

  const alive = probe.status === 200 && probe.head.trim().startsWith('{');
  if (!alive || gone) {
    console.error('❌ 登录态已过期（url=' + url + ' status=' + probe.status + '）');
    console.error('   需要人工打开 open.workbuddy.cn 微信扫码，然后重存 open-state.json。');
    console.error('   本次不覆盖已有数据。');
    await b.close();
    process.exit(3);
  }

  const all = {};
  const summary = [];
  // 🔴 2026-12-30 修：capabilities/list 的 pageSize 上限 100（传 200 仍只返回 100），
  //    以前只拉 page:1 → 超过 100 件的技能清单被截断（实测 ent_iaqyrz89 133 件、
  //    ent_49qc80yf 117 件都只拿到 100 件）。改成翻页拉完，total 按数字比较。
  const PAGE_SIZE = 100;
  for (const [pid, pname] of PARTIES) {
    const out = {};
    for (const t of ['skill', 'expert']) {
      const acc = [];
      let total = 0, first = null;
      for (let page = 1; page <= 50; page++) {
        const body = JSON.stringify({
          page, pageSize: PAGE_SIZE,
          filters: [{ name: 'capability_type', values: [t] }],
          withTrace: false,
        });
        const r = await p.evaluate(async ({ pid, body }) => {
          const res = await fetch('/api/v2/open-platform/capabilities/list', {
            method: 'POST', credentials: 'include',
            headers: { 'Content-Type': 'application/json', 'x-party-id': pid },
            body,
          });
          const txt = await res.text();
          try { return JSON.parse(txt); } catch (e) { return { code: -1, msg: '非 JSON', raw: txt.slice(0, 200) }; }
        }, { pid, body });
        if (!r || r.code !== 0) {
          console.error(`⚠️ ${pname} ${t} page=${page} 返回异常 code=${r && r.code} msg=${r && r.msg}`);
          if (page === 1) first = r || {};
          break;
        }
        if (page === 1) first = r;
        const items = (r.data && r.data.items) || [];
        total = Number(r.data && r.data.total) || 0;
        acc.push(...items);
        if (items.length === 0 || (total > 0 && acc.length >= total)) break;
        await p.waitForTimeout(150);
      }
      // 保留与原先一致的数据结构：data.items 为全量、data.total 为真实总数
      out[t] = {
        ...(first || {}),
        data: { ...((first && first.data) || {}), items: acc, total: total || acc.length },
      };
      const pub = acc.filter(x => x.status === 'published').length;
      summary.push(`${pname} ${t}: total=${total || acc.length} got=${acc.length} published=${pub}`);
    }
    all[pid] = out;
    // 逐主体落盘，避免一个主体失败污染全部
    fs.writeFileSync(path.join(OUT_DIR, `_live_${pid}.json`),
      JSON.stringify(out, null, 1), 'utf8');
  }
  fs.writeFileSync(path.join(OUT_DIR, '_live_all.json'),
    JSON.stringify(all, null, 1), 'utf8');

  const at = new Date().toISOString();
  fs.writeFileSync(STATE_FILE, JSON.stringify({
    fetched_at: at,
    parties: PARTIES.map(([id, n]) => ({ id, name: n })),
    counts: Object.fromEntries(PARTIES.map(([id]) => [id, {
      skill: ((all[id].skill.data || {}).total) || 0,
      expert: ((all[id].expert.data || {}).total) || 0,
    }])),
  }, null, 1), 'utf8');

  summary.forEach(s => console.log('  ' + s));
  console.log('OK fetched_at=' + at);
  await b.close();
})().catch(e => { console.error('ERR ' + e.message); process.exit(2); });