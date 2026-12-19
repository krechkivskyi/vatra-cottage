// З кореня проєкту з Chrome, playwright-core і fullcalendar@6.1.11: node tests/calendar.cjs
const assert = require('node:assert/strict');
const { dirname, join } = require('node:path');
const { chromium } = require('playwright-core');
const bundle = join(dirname(require.resolve('fullcalendar')), 'index.global.min.js');

async function check(browser, width) {
  const page = await browser.newPage({ viewport: { width, height: 844 }, hasTouch: width === 390 });
  page.setDefaultTimeout(5000);
  const errors = [];
  page.on('pageerror', error => errors.push(error.message));
  let downloads = 0;
  let requests = 0;
  let release;
  const delay = new Promise(resolve => { release = resolve; });
  await page.route('**/*', async route => {
    const url = new URL(route.request().url());
    if (url.href === 'https://cdn.jsdelivr.net/npm/fullcalendar@6.1.11/index.global.min.js') {
      if (++downloads === 1) return route.abort();
      await delay;
      return route.fulfill({ path: bundle });
    }
    if (url.hostname !== 'vatra.test') return route.abort();
    if (url.pathname === '/data/calendar-availability.json') {
      requests++;
      return route.fulfill({ json: { cottages: {
        1: [], 2: [{ start: '2020-01-01', end: '2099-01-01' }]
      } } });
    }
    const path = url.pathname.slice(1) || 'index.html';
    if (['index.html', 'script.js', 'style.css'].includes(path)) return route.fulfill({ path });
    return route.abort();
  });
  await page.goto('https://vatra.test/');
  assert.equal(downloads, 0);
  assert.equal(requests, 0);
  const open = id => page.locator(`.calendar-btn[data-cottage="${id}"]`).click();
  const close = () => page.locator('#calendarLightboxClose').click();
  await open(1);
  await page.getByText('Не вдалося завантажити календар.', { exact: false }).waitFor();
  await page.getByRole('button', { name: 'Спробувати ще раз' }).click();
  await page.getByText('Завантаження календаря...').waitFor();
  await close();
  await open(2);
  await page.getByText('Календар Котеджу #2').waitFor();
  await page.getByText('Завантаження календаря...').waitFor();
  release();
  await page.locator('#calendar .fc-daygrid-day.occupied').first().waitFor();
  assert.equal(await page.locator('#calendar .fc-header-toolbar').count(), 1);
  await close();
  await open(1);
  await page.locator('#calendar .fc-daygrid-day').first().waitFor();
  assert.equal(await page.locator('#calendar .occupied').count(), 0);
  assert.equal(requests, 4);
  assert.equal(downloads, 2);
  assert.deepEqual(errors, []);
  await page.close();
  console.log(width, 'calendar OK');
}

(async () => {
  const browser = await chromium.launch({ channel: 'chrome' });
  try {
    await Promise.all([390, 1440].map(width => check(browser, width)));
  } finally {
    await browser.close();
  }
})();
