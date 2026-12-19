// З кореня проєкту, з доступними playwright-core та Chrome: node tests/analytics.cjs
const assert = require('node:assert/strict');
const { chromium } = require('playwright-core');

async function check(browser, width) {
  const mobile = width === 390;
  const page = await browser.newPage({ viewport: { width, height: 844 }, hasTouch: mobile });
  page.setDefaultTimeout(5000);
  const errors = [];
  page.on('pageerror', error => errors.push(error.message));
  // Жодних запитів у GA, до реальних календарів або зовнішніх сервісів.
  await page.route('**/*', route => {
    const url = new URL(route.request().url());
    if (url.hostname !== 'vatra.test') return route.abort();
    const path = url.pathname.slice(1) || 'index.html';
    if (['index.html', 'script.js', 'style.css'].includes(path) || path.startsWith('images/')) {
      return route.fulfill({ path });
    }
    return route.abort();
  });
  await page.goto('https://vatra.test/?email=test@example.org#private');
  await page.evaluate(() => {
    document.querySelectorAll('a').forEach(link => {
      link.addEventListener('click', e => e.preventDefault());
    });
    document.addEventListener('click', e => {
      if (e.target.closest('#mapLink, a[href^="viber:"], a[href^="tel:"]')) {
        throw new Error('Contact link reached automatic tracking');
      }
    });
    Object.defineProperty(navigator, 'clipboard', {
      value: { writeText: async () => { throw new Error('denied'); } }
    });
  });
  const expected = [];
  async function click(selector, name, placement, cottage_id) {
    await page.locator(selector).first().click();
    if (name) expected.push(['event', name, { placement, ...(cottage_id && { cottage_id }) }]);
  }
  async function close(selector) {
    await click(selector);
    await page.waitForTimeout(350);
  }
  if (mobile) {
    await click('#heroCallButton', 'phone_click', 'hero');
  } else {
    await click('#phoneFlip', 'phone_reveal', 'hero');
    await click('#phoneFlip');
    await page.locator('#manualPhone').waitFor();
    await page.evaluate(() => { navigator.clipboard.writeText = async () => {}; });
    await click('#phoneFlip', 'phone_copy', 'hero');
  }
  await click('#faqBtn', 'faq_open', 'hero');
  await close('#faqLightboxClose');
  for (const id of ['1', '2']) {
    const card = '.card:has(.price-btn[data-cottage="' + id + '"]) ';
    await click(card + '.price-btn', 'prices_open', 'card', id);
    await close('#priceLightboxClose');
    await click(card + '.calendar-btn', 'calendar_open', 'card', id);
    await click('#calendarLightboxContent button');
    await close('#calendarLightboxClose');
    await click(card + '.next');
    await click(card + 'img.active', 'gallery_open', 'card', id);
    await close('#lightboxClose');
  }
  await click('#galleryGrid img', 'gallery_open', 'gallery');
  await page.keyboard.press('ArrowRight');
  await close('#lightboxClose');
  await click('#contacts a[href^="tel:"] svg', 'phone_click', 'contacts');
  await click('a[href^="viber:"] span', 'viber_click', 'contacts');
  await click('#mapLink', 'map_click', 'contacts');
  await click('#privacyLink');
  await page.locator('.privacy-card').waitFor();
  assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
  const commands = await page.evaluate(() => dataLayer.map(item => [...item]));
  assert.deepEqual(commands[0], ['consent', 'default', {
    ad_storage: 'denied', ad_user_data: 'denied', ad_personalization: 'denied'
  }]);
  assert.deepEqual(commands.map(c => c[0]), ['consent', 'js', 'config', ...expected.map(() => 'event')]);
  assert.deepEqual(commands[2][2], {
    allow_google_signals: false, allow_ad_personalization_signals: false,
    page_location: 'https://vatracottage.com.ua/', page_referrer: ''
  });
  assert.deepEqual(commands.slice(3), expected);
  assert.deepEqual(errors, []);
  await page.close();
  console.log(width, expected.length, 'events OK');
}

(async () => {
  const browser = await chromium.launch({ channel: 'chrome' });
  try {
    await Promise.all([390, 1440].map(width => check(browser, width)));
  } finally {
    await browser.close();
  }
})();
