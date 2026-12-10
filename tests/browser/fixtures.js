import { mkdir } from 'node:fs/promises';
import { join } from 'node:path';
import { test as base, expect } from '@playwright/test';
import { credentials, stand } from './stand.js';

const users = {
  ivan: ['ivan@example.local', 'RFA_PW_IVAN'],
  maria: ['maria@example.local', 'RFA_PW_MARIA'],
  viewer: ['viewer@example.local', 'RFA_PW_VIEWER'],
  admin: ['Administrator', 'ADMIN_PASSWORD'],
};

export const test = base.extend({
  login: async ({ browser }, use) => {
    const env = credentials();
    const contexts = [];
    try {
      await use(async (role, syntheticManager) => {
        if (syntheticManager && !(role === 'manager' && stand.variant === 'red')) {
          throw new Error('Именованная учётка System Manager создаётся только на red');
        }
        const [defaultLogin, passwordKey] = users[role] ?? [];
        const login = syntheticManager?.login ?? defaultLogin;
        const password = syntheticManager?.password ?? env[passwordKey];
        if (!login || !password) throw new Error(`Сначала bootstrap: нет учётных данных роли ${role}`);
        const context = await browser.newContext({
          baseURL: stand.origin,
          ignoreHTTPSErrors: true, // Локальный CA Caddy, только внутри этого контекста.
          locale: 'en-US',
          timezoneId: env.RFA_TIMEZONE || 'Europe/Moscow',
          viewport: { width: 1440, height: 1000 },
          serviceWorkers: 'block',
        });
        contexts.push(context);
        context.setDefaultNavigationTimeout(90_000);
        await context.route(/^https?:/, route => new URL(route.request().url()).origin === stand.origin
          ? route.continue() : route.abort());
        const page = await context.newPage();
        await page.goto('/login', { waitUntil: 'domcontentloaded' });
        const form = page.locator('form.form-login');
        await form.locator('#login_email').fill(login);
        // Ошибка заполнения Playwright может включать переданное значение в call log.
        try {
          await form.locator('#login_password').fill(password);
        } catch {
          throw new Error('Не удалось заполнить поле пароля на странице входа');
        }
        await form.locator('button[type="submit"]').click();
        await expect(page).toHaveURL(/\/(?:desk|app)(?:[/?#]|$)/, { timeout: 90_000 });
        const who = await page.request.get('/api/method/frappe.auth.get_logged_user', { maxRedirects: 0 });
        expect(who.status(), 'Активная браузерная сессия').toBe(200);
        expect((await who.json()).message).toBe(login);
        return page;
      });
    } finally {
      await Promise.all(contexts.map(context => context.close()));
    }
  },
});

// Штатный API, когда по правилам UI не должен предлагать действие. Cookie не экспортируются.
export async function postAs(page, path, data) {
  await page.waitForFunction(() => Boolean(window.frappe?.csrf_token));
  const csrf = await page.evaluate(() => window.frappe.csrf_token);
  if (!csrf) throw new Error('На странице Desk отсутствует CSRF-токен');
  return page.request.post(path, { data, headers: { 'X-Frappe-CSRF-Token': csrf }, maxRedirects: 0 });
}

export async function screenshot(page, name) {
  if (process.env.RFA_BROWSER_SCREENSHOTS !== '1') return;
  await mkdir(stand.screenshots, { recursive: true });
  await page.screenshot({ path: join(stand.screenshots, `${name}.png`), animations: 'disabled' });
}

export { expect };
