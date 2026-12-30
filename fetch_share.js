// -*- coding: utf-8 -*-
/**
 * 88918888.xyz · 技能/专家分享渠道：补建 + 导出
 *
 * 解决什么：
 *   /skills/ 页面要展示「名称/简介/用法/开发者信息/版本/分类/二维码」七项，
 *   这些字段的最佳来源是开放平台的「推广管理 → 分享渠道」接口
 *   （share/channels/list 返回的渠道对象里就带 shareCode/shareUrl/assetDescription/
 *     developerNickname/developerBio/channelTag 等）。
 *   但 371 款已上架资产里绝大部分没建过渠道（截至 2026-12-29 只有 39 条），
 *   所以本脚本先补建缺口，再导出全量渠道对象到 skills_seed/_share_channels.json。
 *
 * 🔴 登录态（实测 2026-12-29）：
 *   open-state.json 的会话只在 **headful（有界面）** 模式下有效；
 *   headless 会 302 到 Keycloak 登录页。必须 headless:false。
 *
 * 🔴 batch-create 上限 20 个资产/次（实测：20 个 OK，30 个报 100001 invalid parameters）。
 *   返回 created[] 里就是完整渠道对象，直接落盘即可。
 *
 * 用法：
 *   node fetch_share.js              # 只读：列出缺口 + 导出当前渠道到 _share_channels.json
 *   node fetch_share.js --build      # 补建缺口（每批 20 个），再导出
 *
 * 退出码：0 成功 / 3 登录态过期 / 2 其它异常
 */
const PW = 'C:/Users/yuehancn/.workbuddy/binaries/node/workspace/node_modules/playwright';
const STATE = process.env.WB_STATE
  || 'E:/WorkBuddy/WorkBuddy开放平台/.playwright-cli/open-state.json';
const fs = require('fs');
const path = require('path');

const OUT_DIR = path.join(__dirname, 'skills_seed');
const SHARE_FILE = path.join(OUT_DIR, '_share_channels.json');
const LIVE_FILE = path.join(OUT_DIR, '_live_all.json');

const PARTIES = [
  ['ent_iaqyrz89', '了凡云软件技术工作室'],
  ['ent_49qc80yf', '青岛了凡网络科技有限公司'],
  ['psn_ezgkqx68', '岳晗 · 个人开发者'],
];

const BATCH_SIZE = 20;

const API_LIST = '/api/v2/open-platform/share/channels/list';
const API_CREATE = '/api/v2/open-platform/share/channels/batch-create';

const BUILD = process.argv.includes('--build');

function readJson(p, def) {
  try { return JSON.parse(fs.readFileSync(p, 'utf8')); } catch (e) { return def; }
}

(async () => {
  const { chromium } = require(PW);
  if (!fs.existsSync(STATE)) {
    console.error('ERR 找不到登录态文件：' + STATE);
    process.exit(2);
  }
  const b = await chromium.launch({ headless: false, channel: 'msedge', args: ['--no-proxy-server'] });
  const ctx = await b.newContext({ storageState: STATE, viewport: { width: 1400, height: 900 } });
  const p = await ctx.newPage();

  await p.goto('https://open.workbuddy.cn/skill/all', { waitUntil: 'domcontentloaded' }).catch(() => {});
  await p.waitForTimeout(7000);

  // 登录态检查：页面被 302 到登录页就是过期了
  const alive = await p.evaluate(async () => {
    try {
      const r = await fetch('/api/v2/open-platform/share/channels/list', {
        method: 'POST', credentials: 'include',
        headers: { 'Content-Type': 'application/json', 'x-party-id': 'ent_iaqyrz89' },
        body: JSON.stringify({ page: 1, pageSize: 1, filters: [] }),
      });
      const t = await r.text();
      return t.trim().startsWith('{');
    } catch (e) { return false; }
  });
  if (!alive) {
    console.error('❌ 登录态已过期（或 headless：本脚本必须 headful）');
    await b.close();
    process.exit(3);
  }

  const live = readJson(LIVE_FILE, {});
  const out = { generated_at: new Date().toISOString(), parties: {}, items: [] };
  let createdTotal = 0;
  let failedBatches = 0;

  for (const [party, pname] of PARTIES) {
    // 1) 拉当前渠道（pageSize 100 足够；实测单主体最多 19 条）
    // 🔴 pageSize 上限 100（实测：传 200/300 仍只返回 100），必须翻页
    // 🔴 2026-12-30 修：total 可能为 0/字符串，pageSize 上限 100。
    //    改为「拿满 total 或本页不足 100 条才停」，上限放到 50 页兜底。
    const listAll = async (party) => {
      const acc = [];
      for (let page = 1; page <= 50; page++) {
        const r = await p.evaluate(async ({ party, page }) => {
          const res = await fetch('/api/v2/open-platform/share/channels/list', {
            method: 'POST', credentials: 'include',
            headers: { 'Accept': 'application/json', 'Content-Type': 'application/json', 'x-party-id': party },
            body: JSON.stringify({ page, pageSize: 100, filters: [] }),
          });
          const j = await res.json();
          const d = (j && j.data) || {};
          return { items: d.items || [], total: Number(d.total) || 0 };
        }, { party, page });
        if (!r.items.length) break;
        acc.push(...r.items);
        if (r.total > 0 && acc.length >= r.total) break;
        if (r.items.length < 100) break;
        await p.waitForTimeout(150);
      }
      return acc;
    };
    const lst = await listAll(party);
    const have = new Set(lst.map(x => x.assetId));

    // 2) 已上架但没渠道的
    const assets = [];
    const blob = live[party] || {};
    for (const t of ['skill', 'expert']) {
      const items = ((blob[t] || {}).data || {}).items || [];
      for (const it of items) {
        if (it.status === 'published' && !have.has(it.assetId)) {
          assets.push({ capabilityType: t, assetId: it.assetId });
        }
      }
    }
    console.log(`== ${pname} (${party}): 已有渠道 ${lst.length}，缺口 ${assets.length}`);

    // 3) 补建（--build）
    const created = [];
    if (BUILD && assets.length) {
      for (let i = 0; i < assets.length; i += BATCH_SIZE) {
        const batch = assets.slice(i, i + BATCH_SIZE);
        const r = await p.evaluate(async ({ party, batch }) => {
          const res = await fetch('/api/v2/open-platform/share/channels/batch-create', {
            method: 'POST', credentials: 'include',
            headers: { 'Accept': 'application/json', 'Content-Type': 'application/json', 'x-party-id': party },
            // 🔴 2026-12-30 修：必须一次带 ['link','wxacode']，只建 link 的话资产没有二维码
          body: JSON.stringify({ channelTag: '社群', shareWays: ['link', 'wxacode'], assets: batch }),
          });
          const txt = await res.text();
          let j = null;
          try { j = JSON.parse(txt); } catch (e) {}
          return { status: res.status, code: j && j.code, msg: j && j.msg,
                   created: (j && j.data && j.data.created) || [] };
        }, { party, batch });
        if (r.code !== 0) {
          failedBatches++;
          console.error(`  ⚠️ 批 ${i / BATCH_SIZE + 1} 失败 code=${r.code} ${r.msg || ''}`);
          continue;
        }
        created.push(...r.created);
        createdTotal += r.created.length;
        console.log(`  批 ${i / BATCH_SIZE + 1}: +${r.created.length}`);
        await p.waitForTimeout(600);
      }
      // 4) 补建后再拉一次全量渠道，保证落盘完整
      const lst2 = await listAll(party);
      out.parties[party] = { name: pname, count: lst2.length };
      out.items.push(...lst2);
    } else {
      out.parties[party] = { name: pname, count: lst.length };
      out.items.push(...lst);
    }
  }

  fs.writeFileSync(SHARE_FILE, JSON.stringify(out, null, 1), 'utf8');
  console.log(`\nOK 渠道总数=${out.items.length} 新建=${createdTotal} 失败批=${failedBatches}`);
  console.log('落盘: ' + SHARE_FILE);
  await b.close();
  process.exit(failedBatches ? 2 : 0);
})().catch(e => { console.error('ERR', e.message); process.exit(2); });
