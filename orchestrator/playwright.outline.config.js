const {defineConfig} = require('@playwright/test');

module.exports = defineConfig({
  testDir: 'tests',
  testMatch: 'outline.spec.js',
  workers: 1,
  timeout: 600000,
  reporter: 'list',
  outputDir: process.env.OUTLINE_EVIDENCE,
});
