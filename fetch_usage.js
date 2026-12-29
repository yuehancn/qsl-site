// -*- coding: utf-8 -*-
/**
 * 采集分享页 resolve 数据：usage_examples（试试这样用）/ version / tags / categories / developer。
 *
 * 为什么需要它：
 *   share/channels/list 的渠道对象里没有 usage_examples 和 version，
 *   只有 share/resolve（分享落地页调用的接口）才有。
 *   resolve 需要 shareUrl 里的 shareCode+sig，可以在匿名浏览器里直接打开分享页拿到
 *   （不需要登录态，但用浏览器上下文更稳）。
 *
 * 用法：
 *   node fetch_usage.js            # 读 skills_seed/_share_channels.json，逐个 resolve，写 _share_usage.json
 *   node fetch_usage.js --limit=5  # 只跑前 5 个测试
 */
const PW = 'C:/Users/yuehancn/.workbuddy/binaries/node/workspace/node_modules/playwright';
const fs = require('fs');
const path = require('path');
const OUT_DIR = path.join(__dirname, 'skills_seed');
const SHARE_FILE = path.join(OUT_DIR, '_share_channels.json');
const OUT_FILE = path.join(OUT_DIR, '_share_usage.json');
const LIMIT = (() => { const a = process.argv.find(x=>x.startsWith('--limit=')); return a ? Number(a.split('=')[1]) : 9999; })();

(async () => {
  const { chromium } = require(PW);
  const sh = JSON.parse(fs.readFileSync(SHARE_FILE, 'utf8'));
  // 每个 assetId 取一条「enabled 且有 shareUrl」的渠道
  const byAsset = {};
  for (const c of sh.items || []) {
    if (c.status !== 'enabled' || !c.shareUrl) continue;
    if (!byAsset[c.assetId]) byAsset[c.assetId] = c;
  }
  const targets = Object.values(byAsset).slice(0, LIMIT);
  console.log('targets:', targets.length, '/', Object.keys(byAsset).length);

  const b = await chromium.launch({ headless: true, channel: 'msedge', args: ['--no-proxy-server'] });
  const ctx = await b.newContext({ viewport: { width: 1200, height: 800 } });
  const p = await ctx.newPage();
  const out = {};
  let i = 0, ok = 0, fail = 0;
  for (const c of targets) {
    i++;
    let payload = null;
    const onResp = async r => { if (r.url().includes('/share/resolve')) { try { payload = await r.json(); } catch(e){} } };
    p.on('response', onResp);
    await p.goto(c.shareUrl, { waitUntil: 'domcontentloaded', timeout: 45000 }).catch(()=>{});
    // 等 resolve 响应（最多 8s）
    for (let k = 0; k < 40 && !payload; k++) await p.waitForTimeout(200);
    p.off('response', onResp);
    const a = payload && payload.data && payload.data.asset;
    if (a) {
      out[c.assetId] = {
        usage_examples: a.usage_examples || [],
        version: a.version || null,
        tags: a.tags || [],
        categories: a.categories || [],
        developer_nickname: a.developer_nickname || c.developerNickname || null,
        description: a.description || null,
      };
      ok++;
    } else { fail++; }
    if (i % 20 === 0) console.log(`  ${i}/${targets.length} ok=${ok} fail=${fail}`);
  }
  fs.writeFileSync(OUT_FILE, JSON.stringify({ generated_at: new Date().toISOString(), items: out }, null, 1), 'utf8');
  console.log(`OK ${ok} fail ${fail} -> ${OUT_FILE}`);
  await b.close();
})().catch(e => { console.error('ERR', e.message); process.exit(2); });
