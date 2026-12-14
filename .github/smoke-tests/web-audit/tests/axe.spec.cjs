const { test, expect } = require('@playwright/test');

test('axe-core finds no WCAG A/AA violations on the local fixture', async ({ page }) => {
  await page.goto('http://127.0.0.1:4173/');
  await expect(page).toHaveTitle('AI-Toolbox Web Audit Fixture');
  await page.addScriptTag({ path: require.resolve('axe-core/axe.min.js') });

  const results = await page.evaluate(async () => axe.run(document, {
    runOnly: {
      type: 'tag',
      values: ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa']
    }
  }));

  expect(results.violations, JSON.stringify(results.violations, null, 2)).toEqual([]);
});
