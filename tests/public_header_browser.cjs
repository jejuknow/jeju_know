/* Run against a test server with a public NEW place and visible header links. */
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const assert = require('node:assert/strict');
const base = process.env.HEADER_TEST_URL || 'http://127.0.0.1:8957';

(async () => {
  const browser = await chromium.launch({executablePath:process.env.CHROME_PATH || 'C:/Program Files/Google/Chrome/Application/chrome.exe'});
  try {
    const page = await browser.newPage({viewport:{width:1280,height:900}});
    await page.route('**/api/analytics/events', route => route.fulfill({status:204}));
    await page.goto(base + '/new', {waitUntil:'domcontentloaded'});
    const place = await page.locator('#allPlaceGrid .detail-link').first().getAttribute('href');
    await page.goto(new URL(place, base).href, {waitUntil:'domcontentloaded'});
    await page.evaluate(() => document.fonts.ready);
    const toggle = page.locator('#navToggle');
    const menu = page.locator('#siteNav');
    const links = page.locator('.member-bar .utility-brand a');
    const labels = await links.allTextContents();
    assert.ok(labels.length);
    for (const [width,height] of [[320,568],[390,844],[640,360]]) {
      await page.setViewportSize({width,height});
      await toggle.click();
      assert.equal(await toggle.getAttribute('aria-expanded'), 'true');
      assert.equal(await page.locator('.utility-account').count(), 1);
      assert.deepEqual(await menu.locator('a').allTextContents(),
        ['FIND','NEW','EVENT','MAP','BEST','로그인','회원가입',...labels]);
      // A visible bounding box can still be behind the fixed buttons on place details.
      const last = menu.locator('a').last();
      await last.focus();
      await last.click({trial:true,timeout:3000});
      await page.keyboard.press('Escape');
      assert.equal(await toggle.getAttribute('aria-expanded'), 'false');
      assert.ok(await toggle.evaluate(n => n === document.activeElement));
    }
    await toggle.click();
    await page.setViewportSize({width:1280,height:900});
    await links.first().waitFor();
    assert.deepEqual(await links.allTextContents(), labels);
    assert.equal(await toggle.getAttribute('aria-expanded'), 'false');
    console.log('Header menu order, landscape hit target, focus and desktop restore passed');
  } finally {
    await browser.close();
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
