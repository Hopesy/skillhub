// The user has requested reuse of their report dashboard for this workflow.
const normalize = value => decodeURI(value.split('#')[0].split('?')[0]).toLowerCase();
const spaces = await listTaskSpaces();
const named = spaces.filter(s => s.name === config.spaceName);
const candidates = named.length ? named : spaces.filter(s => s.recentTabTitles?.includes('项目工作报告 · 日报与周报'));
if (candidates.length > 1) throw new Error('找到多个报告工作空间，请按本次用户指定的现有看板选择空间后复用。');
const existing = candidates[0];
const task = existing ? (existing.ownership === 'user' ? await claimTaskSpace(existing.id) : await taskSpace(existing.id)) : await taskSpace(config.spaceName);
const tabs = await task.tabs();
const matching = tabs.filter(t => normalize(t.url || '') === normalize(config.url) || normalize(t.url || '') === normalize(config.fileUrl) || (existing?.name === config.spaceName && t.title === '项目工作报告 · 日报与周报'));
let page;
if (matching.length) {
  const tab = matching.find(t => t.active) || matching[0];
  page = tab.label ? task.page(tab.label) : await task.adopt(tab.page);
} else if (!existing) {
  page = task.page('p1');
} else {
  throw new Error('报告工作空间中的文件路径已变化，请按实际报告入口定位现有标签页。');
}
const target = config.url + (config.day ? '#daily=' + encodeURIComponent(config.day) : '');
await page.goto(target);
if (matching.length) await page.reload();
await page.waitForSelector('loc=css:#reader-content', { state: 'visible' });
const payload = await page.evaluate(() => document.getElementById('report-data').textContent);
const dataHash = (await import('node:crypto')).createHash('sha256').update(payload, 'utf8').digest('hex');
if (dataHash !== config.dataHash) throw new Error('现有页面仍显示旧数据，请检查当前文件和页面加载结果。');
await page.cdp('Page.bringToFront');
const opened = { spaceId: task.spaceId, page: page.label, reused: matching.length > 0, verifiedData: true, url: config.fileUrl, ...await page.evaluate(() => ({title: document.querySelector('.reader-title')?.textContent, sections: Array.from(document.querySelectorAll('.section-label')).map(e=>e.textContent)})) };
if (config.finish) await task.finish({ keep: [page.label] });
await (await import('node:fs/promises')).writeFile(config.receipt, JSON.stringify(opened), 'utf8');
console.log(opened);
