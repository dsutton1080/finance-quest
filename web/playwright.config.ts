import { defineTestbedConfig } from '@testbed/playwright';
export default defineTestbedConfig({ testDir: 'tests/e2e', workers: 1, projects: [{ name: 'chromium', use: { viewport: { width: 1280, height: 800 } } }, { name: 'mobile', use: { browserName: 'chromium', viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true } }] });
