// -*- coding: utf-8 -*-
/**
 * 重建渠道（link+wxacode）并停用旧的仅 link 渠道。
 * 目标：每款已上架资产 1 条渠道，且含二维码（wxacode）。
 *
 * 流程（逐资产的幂等判断）：
 *   1. 拉该主体全部渠道
 *   2. 找出「已上架且当前没有任何含 wxacode 的 enabled 渠道」的资产
 *   3. 用 batch-create shareWays=link+wxacode 新建（每批 20）
 *   4. 新建成功后 disable 旧的仅 link 渠道
 *   5. 全部导盘到 skills_seed/_share_channels.json
 */
const PW = 'C:/Users/yuehancn/.workbuddy/binaries/node/workspace/node_modules/playwright';
const STATE = 'E:/workbuddy/WorkBuddy开放平台/.playwright-cli/open-state.json';
const fs = require('fs');
const path = require('path');
const OUT_DIR = path.join(__dirname, 'skills_seed');
const SHARE_FILE = path.join(OUT_DIR, '_share_channels.json');
const LIVE_FILE = path.join(OUT_DIR, '_live_all.json');
const PARTIES = ['ent_iaqyrz89','ent_49qc80yf','psn_ezgkqx68'];
const BATCH = 20;

(async () => {
  const { chromium } = require(PW);
  const b = await chromium.launch({ headless: false, channel: 'msedge', args: ['--no-proxy-server'] });
  const ctx = await b.newContext({ storageState: STATE, viewport: { width: 1400, height: 900 } });
  const p = await ctx.newPage();
  await p.goto('https://open.workbuddy.cn/skill/all', { waitUntil: 'domcontentloaded' }).catch(()=>{});
  await p.waitForTimeout(6000);

  const live = JSON.parse(fs.readFileSync(LIVE_FILE,'utf8'));
  let createdTotal = 0, disabledTotal = 0, failed = 0;

  // 🔴 2026-12-30 修：total 可能是 0/字符串，pageSize 上限 100。
  //    改成「本页不足 100 条、或拿满 total 才停」，上限 50 页兜底。
  const listAll = async (party) => {
    const acc = [];
    for (let page=1; page<=50; page++) {
      const r = await p.evaluate(async ({party,page}) => {
        const res = await fetch('/api/v2/open-platform/share/channels/list', { method:'POST', credentials:'include',
          headers:{'Accept':'application/json','Content-Type':'application/json','x-party-id':party},
          body: JSON.stringify({page, pageSize:100, filters:[]}) });
        const j = await res.json();
        const d = (j && j.data) || {};
        return { items:d.items||[], total:Number(d.total)||0 };
      }, {party, page});
      if (!r.items.length) break;
      acc.push(...r.items);
      if (r.total > 0 && acc.length >= r.total) break;
      if (r.items.length < 100) break;
      await p.waitForTimeout(150);
    }
    return acc;
  };

  for (const party of PARTIES) {
    const chs = await listAll(party);
    const byAsset = {};
    for (const c of chs) { (byAsset[c.assetId] = byAsset[c.assetId] || []).push(c); }
    // 该主体已上架资产
    const pubAssets = [];
    for (const t of ['skill','expert']) {
      for (const it of ((live[party]||{})[t]||{}).data?.items || []) {
        if (it.status === 'published') pubAssets.push({ capabilityType:t, assetId:it.assetId });
      }
    }
    // 需要重建的：没有任何 enabled+wxacode 渠道的
    const need = pubAssets.filter(a => {
      const arr = byAsset[a.assetId] || [];
      return !arr.some(c => c.status==='enabled' && c.shareWays && c.shareWays.includes('wxacode') && c.wxacode && c.wxacode.imageUrl);
    });

    // 🔴 2026-12-30 修：一资产多码去重 —— 同一资产若有多条 enabled+wxacode，
    //    只保留 channelId 最新的一条，其余 disable（防止留一堆重复码）。
    //    只在「该资产已有可用带码渠道」时做，不影响上面的新建流程。
    const hasQr = (c) => c.status==='enabled' && c.shareWays && c.shareWays.includes('wxacode') && c.wxacode && c.wxacode.imageUrl;
    for (const a of pubAssets) {
      const qrs = (byAsset[a.assetId] || []).filter(hasQr);
      if (qrs.length <= 1) continue;
      qrs.sort((x, y) => Number(y.channelId) - Number(x.channelId));
      for (const extra of qrs.slice(1)) {
        const r = await p.evaluate(async ({party, cid}) => {
          const res = await fetch('/api/v2/open-platform/share/channels/disable', { method:'POST', credentials:'include',
            headers:{'Accept':'application/json','Content-Type':'application/json','x-party-id':party},
            body: JSON.stringify({ channelId: cid }) });
          const t = await res.text();
          let j=null; try{j=JSON.parse(t);}catch(e){}
          return { status:res.status, code:j&&j.code, msg:j&&j.msg };
        }, {party, cid: extra.channelId});
        if (r.code === 0) disabledTotal++;
        console.log(`  去重 disable 渠道 ${extra.channelId}（资产 ${a.assetId} 保留 ${qrs[0].channelId}）`);
        await p.waitForTimeout(120);
      }
    }
    console.log(`== ${party}: 已上架 ${pubAssets.length}，已有二维码渠道 ${pubAssets.length-need.length}，待重建 ${need.length}`);

    // 1) 批量新建 link+wxacode
    const created = [];
    for (let i=0; i<need.length; i+=BATCH) {
      const batch = need.slice(i, i+BATCH);
      const r = await p.evaluate(async ({party, batch}) => {
        const res = await fetch('/api/v2/open-platform/share/channels/batch-create', { method:'POST', credentials:'include',
          headers:{'Accept':'application/json','Content-Type':'application/json','x-party-id':party},
          body: JSON.stringify({ channelTag:'社群', shareWays:['link','wxacode'], assets: batch }) });
        const t = await res.text();
        let j=null; try{j=JSON.parse(t);}catch(e){}
        return { status:res.status, code:j&&j.code, msg:j&&j.msg, created:(j&&j.data&&j.data.created)||[] };
      }, {party, batch});
      if (r.code !== 0) { failed++; console.error(`  批 ${i/BATCH+1} 失败 code=${r.code} ${r.msg||''}`); continue; }
      created.push(...r.created);
      createdTotal += r.created.length;
      await p.waitForTimeout(500);
    }
    console.log(`  新建 ${created.length} 条 link+wxacode 渠道`);

    // 2) 新建成功后，disable 旧的仅 link 渠道（只 disable 已有新渠道的资产）
    const newAssetIds = new Set(created.map(c=>c.assetId));
    for (const a of need.filter(a=>newAssetIds.has(a.assetId))) {
      const olds = (byAsset[a.assetId]||[]).filter(c => c.status==='enabled' && !(c.shareWays||[]).includes('wxacode'));
      for (const old of olds) {
        const r = await p.evaluate(async ({party, cid}) => {
          const res = await fetch('/api/v2/open-platform/share/channels/disable', { method:'POST', credentials:'include',
            headers:{'Accept':'application/json','Content-Type':'application/json','x-party-id':party},
            body: JSON.stringify({ channelId: cid }) });
          const t = await res.text();
          let j=null; try{j=JSON.parse(t);}catch(e){}
          return { status:res.status, code:j&&j.code, msg:j&&j.msg };
        }, {party, cid: old.channelId});
        if (r.code === 0) disabledTotal++;
        await p.waitForTimeout(120);
      }
    }
    console.log(`  已 disable 旧渠道，累计 ${disabledTotal}`);
  }

  // 3) 导出全量渠道
  const out = { generated_at: new Date().toISOString(), items: [] };
  for (const party of PARTIES) {
    const chs = await listAll(party);
    out.items.push(...chs);
    console.log(`导出 ${party} ${chs.length} 条`);
  }
  fs.writeFileSync(SHARE_FILE, JSON.stringify(out, null, 1), 'utf8');
  console.log(`\nOK 新建=${createdTotal} disable=${disabledTotal} 失败批=${failed} 渠道总数=${out.items.length}`);
  await b.close();
  process.exit(failed ? 2 : 0);
})().catch(e => { console.error('ERR', e.message); process.exit(2); });
