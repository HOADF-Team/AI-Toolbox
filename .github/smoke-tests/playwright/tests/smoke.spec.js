const { test, expect } = require('@playwright/test');

test('Chromium renders a page and handles a user interaction', async ({ page }) => {
  await page.setContent(`
    <!doctype html>
    <html lang="en">
      <head><title>AI-Toolbox Playwright Smoke Test</title></head>
      <body>
        <main>
          <h1>Browser is running</h1>
          <button type="button" id="action">Run interaction</button>
          <output id="result">Not clicked</output>
        </main>
        <script>
          document.querySelector('#action').addEventListener('click', () => {
            document.querySelector('#result').textContent = 'Interaction passed';
          });
        </script>
      </body>
    </html>
  `);

  await expect(page).toHaveTitle('AI-Toolbox Playwright Smoke Test');
  await expect(page.getByRole('heading', { name: 'Browser is running' })).toBeVisible();
  await page.getByRole('button', { name: 'Run interaction' }).click();
  await expect(page.locator('#result')).toHaveText('Interaction passed');
});
