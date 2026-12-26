/* No server, build, package download or database. Run with the existing modules:
 * NODE_PATH=<npm/node_modules> OUTLINE_EVIDENCE=<scratch> node tests/outline.spec.js
 * The same suite is also available through playwright.outline.config.js. */
if (require.main === module) {
  require('./outline/runner.cjs');
} else {
  const {test, expect} = require('@playwright/test');
  const {spawnSync} = require('child_process');
  test('production outline: prototype and API rulings', () => {
    const result = spawnSync(process.execPath, [__filename], {
      env: process.env,
      encoding: 'utf8',
      timeout: 590000,
      maxBuffer: 2 * 1024 * 1024,
    });
    expect(result.status, result.stdout + result.stderr).toBe(0);
  });
}
