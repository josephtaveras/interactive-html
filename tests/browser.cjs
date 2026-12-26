// Run against the HTML directory created by scripts/smoke_test.py.
const { chromium } = require('playwright');
const assert = require('node:assert/strict');
const { pathToFileURL } = require('node:url');
const path = require('node:path');
const { execFileSync } = require('node:child_process');

async function test(browser) {
  const dir = process.argv[2];
  const url = name => pathToFileURL(path.join(dir, name + '.html')).href;
  const page = await browser.newPage();
  const errors = [];
  page.on('pageerror', e => errors.push(e.message));
  page.setDefaultTimeout(3000);
  for (const name of ['repo-audit','statusline','comparison','workflow-explainer','sample-report','config-preview']) {
    await page.goto(url(name));
    for (const width of [1280,390,320]) {
      await page.setViewportSize({width, height:844});
      assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), name);
      assert(await page.getByText('Demo data', {exact:true}).isVisible());
      if (process.env.SCREENSHOTS) await page.screenshot({path:path.join(dir,name+width+'.png')});
    }
    const theme = page.locator('.rpt-theme select');
    await theme.selectOption('light');
    assert.equal(await page.locator('html').getAttribute('data-theme'), 'light');
    if (process.env.SCREENSHOTS && name === 'repo-audit') {
      await page.setViewportSize({width:1280,height:844});
      await page.screenshot({path:path.join(dir,'light.png')});
      await page.setViewportSize({width:390,height:844});
      await page.locator('[data-component=sourceManifest]').scrollIntoViewIfNeeded();
      await page.screenshot({path:path.join(dir,'manifest.png')});
    }
    await page.emulateMedia({colorScheme:'dark'});
    await theme.selectOption('system');
    assert.equal(await page.locator('html').getAttribute('data-theme'), 'dark');
  }
  assert(await page.locator('[data-codecompare-panel=diff]').isVisible());
  await page.getByRole('tab',{name:'Diff'}).press('ArrowRight');
  assert(await page.locator('[data-codecompare-panel=before]').isVisible());
  await page.evaluate(() => Object.defineProperty(navigator, 'clipboard', {
    value:{writeText: async () => { throw new Error('denied'); }}
  }));
  await page.locator('[data-copy]:visible').click();
  await page.getByText('Press Ctrl/Cmd+C').waitFor();
  assert.match(await page.evaluate(() => getSelection().toString()), /show_hints/);
  await page.goto(url('statusline'));
  await page.getByRole('tab',{name:'Normal'}).press('End');
  assert(await page.getByRole('tabpanel',{name:'Insert'}).isVisible());
  await page.goto(url('repo-audit'));
  await page.locator('[data-filter=high]').click();
  assert.equal(await page.locator('.rpt-count').textContent(), '1 of 3');
  await page.getByRole('searchbox').fill('no-such-finding');
  assert(await page.locator('.rpt-findings-empty').isVisible());
  await page.emulateMedia({media:'print'});
  assert.equal(await page.locator('.rpt-finding:visible').count(), 3);
  await page.emulateMedia({media:null});
  await page.getByRole('searchbox').fill('');
  await page.locator('[data-evidence-link]').click();
  assert.equal(await page.evaluate(() => document.activeElement.id),'evidence-0');
  const tabs = content => ({type:'tabs',tabs:[{label:'A',content},{label:'B',content:'Second panel'}]});
  const fixture = {title:'Controls',mainVisual:tabs(tabs('First panel')),
    findings:[{title:'x'.repeat(160)}],
    evidence:[{type:'details',items:[{summary:'More',content:'PrintMarker'}]},
              {type:'toggles',toggles:[{label:'Show',content:'ToggleMarker'}]}]};
  execFileSync('python3',[path.join(__dirname,'../interactive-html/scripts/render_report.py'),
    '-', '-o',path.join(dir,'controls.html')],{input:JSON.stringify(fixture)});
  await page.goto(url('controls'));
  await page.locator('.rpt-tabs .rpt-tab').last().click();
  assert(await page.locator('.rpt-tabs .rpt-tabs').isVisible());
  assert.equal(await page.locator('[aria-selected=true]').count(),2);
  await page.locator('.rpt-tabs .rpt-tabs .rpt-tab').last().press('Home');
  assert(await page.getByText('First panel').isVisible());
  assert(await page.locator('.rpt-findings').evaluate(e => e.scrollWidth <= e.clientWidth));
  await page.getByText('Show',{exact:true}).click();
  assert(await page.getByText('ToggleMarker').isVisible());
  await page.pdf({path:path.join(dir,'controls.pdf')});
  assert.equal(await page.locator('details').evaluate(d => d.open),false);
  const plain = await browser.newPage({javaScriptEnabled:false});
  await plain.goto(url('controls'));
  assert.equal(await plain.locator('[role=tabpanel]:visible').count(),4);
  assert(await plain.getByText('ToggleMarker').isVisible());
  assert.deepEqual(errors, []);
}
(async () => {
  const browser = await chromium.launch({executablePath:process.env.CHROME});
  try { await test(browser); } finally { await browser.close(); }
})().catch(e => { console.error(e); process.exitCode=1; });
