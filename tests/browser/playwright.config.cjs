// BROWSER is chromium, firefox or webkit. Chromium means the installed Chrome, or BROWSER_CHANNEL=msedge for Edge.
const browserName = process.env.BROWSER || 'chromium';
module.exports = {
  testDir: '.', workers: process.env.CI ? 2 : 4, reporter: 'list', fullyParallel: true, timeout: 45000, forbidOnly: !!process.env.CI,
  use: {
    browserName, ...(browserName === 'chromium' && { channel: process.env.BROWSER_CHANNEL || 'chrome' }), actionTimeout: 8000,
    timezoneId: 'America/Costa_Rica', viewport: { width: 1440, height: 1000 }, trace: 'retain-on-failure', screenshot: 'only-on-failure',
  },
};
