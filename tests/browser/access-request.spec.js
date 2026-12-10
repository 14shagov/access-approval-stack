import { randomBytes, randomUUID } from 'node:crypto';
import { expect, postAs, screenshot, test } from './fixtures.js';
import { stand } from './stand.js';

const add = /^(?:Add (?:Access Request|Заявка на доступ)|Создать(?: .+)?|Добавить(?: .+)?|Новая заявка)$/i;
const save = /^(?:Save|Сохранить)$/i;
const decisionRoute = '/api/method/rfa_access.api.decide_access_request';
const resource = '/api/resource/Access%20Request';
const field = (page, name) => page.locator(`.frappe-control[data-fieldname="${name}"]:visible`);
const toolbar = page => page.locator('.page-head:visible');
const saveButton = page => toolbar(page).getByRole('button', { name: save });
const employee = page => field(page, 'employee').locator('input:visible');
const validUntil = page => field(page, 'valid_until').locator('input:visible');
const futureDate = () => new Date(Date.now() + 28 * 86_400_000).toISOString().slice(0, 10);

function listRoute(page) {
  return `/${new URL(page.url()).pathname.split('/')[1]}/access-request`;
}

async function openNew(page) {
  await page.goto(listRoute(page));
  const button = toolbar(page).getByRole('button', { name: add });
  await expect(button, 'В списке доступна кнопка добавления заявки').toBeVisible();
  await button.click();
  await expect(page).toHaveURL(/\/access-request\/new-access-request(?:[-/?#]|$)/i);
  await expect(page.locator('.form-layout:visible'), 'Открылась форма заявки, а не отказ').toBeVisible();
}

async function expectNewEditable(page) {
  await expect.soft(employee(page), 'Поле employee в новой заявке').toBeEditable({ timeout: 2500 });
  await expect.soft(validUntil(page), 'Поле valid_until в новой заявке').toBeEditable({ timeout: 2500 });
  await expect.soft(saveButton(page), 'Кнопка Save в новой заявке').toBeVisible({ timeout: 2500 });
}

for (const role of ['ivan', 'maria']) {
  test(`${role}: сотрудник, срок и Save доступны в новой форме`, async ({ login }) => {
    const page = await login(role);
    await openNew(page);
    await expectNewEditable(page);
    await screenshot(page, `new-${role}`);
  });
}

test.describe('Контрольные проверки red', () => {
  test.skip(stand.variant !== 'red', 'Контроль только для режима red');

  test('Administrator и System Manager: новая форма имеет оба поля и Save', async ({ login }) => {
    const admin = await login('admin');
    await openNew(admin);
    await expectNewEditable(admin);
    await screenshot(admin, 'new-administrator');

    const meta = await admin.request.get('/api/resource/DocType/Access%20Request', { maxRedirects: 0 });
    expect(meta.status()).toBe(200);
    expect((await meta.json()).data.permissions).toContainEqual(expect.objectContaining({
      role: 'System Manager', create: 1, write: 1,
    }));

    const email = `browser-manager-${randomUUID()}@example.local`;
    const password = `${randomBytes(24).toString('base64url')}Aa4!`;
    const user = await postAs(admin, '/api/resource/User', {
      email, first_name: 'Browser System Manager', user_type: 'System User',
      send_welcome_email: 0, new_password: password, roles: [{ role: 'System Manager' }],
    });
    expect(user.status(), 'Создана отдельная синтетическая учётка System Manager').toBe(200);
    const manager = await login('manager', { login: email, password });
    await openNew(manager);
    await expectNewEditable(manager);
    await screenshot(manager, 'new-system-manager');
  });

  test('ivan: REST создаёт заявку, несмотря на проблему формы', async ({ login }) => {
    const admin = await login('admin');
    const fixture = await admin.request.get('/api/resource/Employee', { params: {
      fields: JSON.stringify(['name']),
      filters: JSON.stringify([['user_id', '=', 'ivan@example.local']]),
    }, maxRedirects: 0 });
    expect(fixture.status()).toBe(200);
    const rows = (await fixture.json()).data;
    expect(rows).toHaveLength(1);

    const ivan = await login('ivan');
    const response = await postAs(ivan, resource, {
      employee: rows[0].name,
      valid_until: futureDate(),
      services: [{ service: 'Jira' }],
    });
    expect(response.status(), 'Результат штатного REST create').toBe(200);
    expect((await response.json()).data).toMatchObject({ owner: 'ivan@example.local', status: 'Pending' });
  });
});

async function readRequest(page, name) {
  const response = await page.request.get(`${resource}/${encodeURIComponent(name)}`, { maxRedirects: 0 });
  expect(response.status()).toBe(200);
  return (await response.json()).data;
}

async function chooseService(page, row, service) {
  const grid = field(page, 'services');
  const entry = grid.locator(`.grid-row[data-idx="${row}"]`);
  if (await entry.count() === 0) {
    await grid.getByRole('button', { name: /^(?:Add Row|Добавить строку)$/i }).click();
  }
  const cell = entry.locator('[data-fieldname="service"].grid-static-col');
  await cell.click();
  await cell.locator('select:visible').selectOption({ label: service });
}

test('ivan создаёт заявку через форму, maria согласует, viewer только читает', async ({ login }) => {
  test.skip(stand.variant === 'red', 'В режиме red проверяется доступность полей');
  const ivan = await login('ivan');
  const expires = futureDate();
  const newcomer = 'Олег Петров';
  let name;

  await test.step('ivan выбирает новичка, два сервиса, срок и сохраняет', async () => {
    await openNew(ivan);
    await employee(ivan).fill(newcomer);
    const item = ivan.getByRole('listbox').getByRole('option', { name: /^Олег Петров(?:\s|$)/u });
    await expect(item).toBeVisible();
    await item.click();

    await chooseService(ivan, 1, 'Jira');
    await chooseService(ivan, 2, 'GitLab');
    // Формат даты — настройка сайта. Выбираем через обычный текстовый контрол Frappe.
    const formatted = await ivan.evaluate(date => window.frappe.datetime.str_to_user(date), expires);
    await validUntil(ivan).fill(formatted);
    await validUntil(ivan).press('Tab');
    await screenshot(ivan, '01-ivan-before-save');
    await saveButton(ivan).click();
    await expect(ivan).toHaveURL(/\/access-request\/ACC-\d+(?:[/?#]|$)/);
    name = new URL(ivan.url()).pathname.split('/').pop();
    const stored = await readRequest(ivan, name);
    expect(stored).toMatchObject({ employee_name: newcomer, valid_until: expires,
      owner: 'ivan@example.local', approver: 'maria@example.local', status: 'Pending' });
    expect(stored.services.map(row => row.service)).toEqual(['Jira', 'GitLab']);
    await ivan.goto(listRoute(ivan));
    const requestLink = ivan.getByRole('link', { name, exact: true });
    await expect(requestLink, 'Сохранённая заявка появляется в списке ivan').toBeVisible();
    await requestLink.click();
  });

  await test.step('ivan не может согласовать свою заявку', async () => {
    await expect(ivan).toHaveURL(new RegExp(`/access-request/${name}(?:[/?#]|$)`));
    await expect(field(ivan, 'status')).toContainText('В работе');
    await expect(saveButton(ivan), 'Сохранённая заявка не редактируется').toBeHidden();
    await expect(ivan.getByRole('button', { name: /^(?:Согласовать|Решение)$/ })).toBeHidden();
    const denial = await postAs(ivan, decisionRoute, { name, decision: 'Approved' });
    expect(denial.status(), 'Сервер отказал браузерной сессии ivan').toBe(403);
    expect((await denial.json()).exc_type).toMatch(/^AccessRequest(?:Forbidden|SelfDecision)$/);
    expect((await readRequest(ivan, name)).status).toBe('Pending');
    await screenshot(ivan, '02-ivan-pending');
  });

  const maria = await login('maria');
  await test.step('maria нажимает «Согласовать» и видит новое состояние', async () => {
    await maria.goto(`${listRoute(maria)}/${name}`);
    await expect(field(maria, 'status')).toContainText('В работе');
    const decide = maria.getByRole('button', { name: 'Решение', exact: true });
    await expect(decide).toBeVisible();
    await decide.click();
    const approve = maria.getByText('Согласовать', { exact: true }).filter({ visible: true });
    await expect(approve).toBeVisible();
    await screenshot(maria, '03-maria-can-approve');
    const response = maria.waitForResponse(res => new URL(res.url()).pathname === decisionRoute
      && res.request().method() === 'POST');
    await approve.click();
    expect((await response).status()).toBe(200);
    await expect(field(maria, 'status')).toContainText('Согласовано');
    expect(await readRequest(maria, name)).toMatchObject({ status: 'Approved', decided_by: 'maria@example.local' });
    await screenshot(maria, '04-maria-approved');
  });

  const viewer = await login('viewer');
  await test.step('viewer читает заявку, но не видит Add/Edit', async () => {
    await viewer.goto(listRoute(viewer));
    const requestLink = viewer.getByRole('link', { name, exact: true });
    await expect(requestLink).toBeVisible();
    await expect(toolbar(viewer).getByRole('button', { name: add })).toBeHidden();
    await requestLink.click();
    await expect(field(viewer, 'status')).toContainText('Согласовано');
    await expect(toolbar(viewer).getByRole('button', { name: /^(?:Edit|Редактировать|Изменить|Save|Сохранить)$/i }))
      .toBeHidden();
    await expect(employee(viewer)).toBeHidden();
    await expect(validUntil(viewer)).toBeHidden();
    await screenshot(viewer, '05-viewer-readonly');
  });
});

test('viewer: стартовый Workspace с карточками и отчётом, без «Новая заявка»', async ({ login }) => {
  test.skip(stand.variant === 'red', 'Workspace проверяется на чистом стенде новой версии');
  const viewer = await login('viewer');
  const fresh = process.env.RFA_BROWSER_FRESH_WORKSPACE === '1';
  await expect(viewer).toHaveURL(url => decodeURIComponent(url.pathname).endsWith('/заявки-на-доступ'));
  for (const label of ['Заявки в работе', 'Согласовано', 'Отклонено', 'Согласовано за 30 дней']) {
    const card = viewer.locator('.number-widget-box:visible').filter({ has: viewer.getByText(`RFA · ${label}`, { exact: true }) });
    await expect(card.locator('.widget-body'), `Карточка «${label}» показывает ${fresh ? 'ноль' : 'число'}`)
      .toHaveText(fresh ? '0' : /^\d+$/, { timeout: 60_000 });
  }
  const chart = viewer.locator('.dashboard-widget-box:visible')
    .filter({ has: viewer.getByText('RFA · Заявки по статусам', { exact: true }) });
  // Отчёт может рисовать подписи осей даже для набора с одними нулями.
  const chartOutput = chart.getByText('No data yet', { exact: true })
    .or(chart.getByText('В работе', { exact: true })).filter({ visible: true }).first();
  await expect(chartOutput, 'График загрузился, а не завершился ошибкой').toBeVisible({ timeout: 60_000 });
  await expect(viewer.getByText('Новая заявка', { exact: true }).filter({ visible: true })).toHaveCount(0);
  await screenshot(viewer, fresh ? 'viewer-workspace-fresh' : 'viewer-workspace');
  await viewer.getByText('Отчёт по заявкам', { exact: true }).filter({ visible: true }).first().click();
  await expect(viewer).toHaveURL(/\/query-report\/Access%20Request%20Summary(?:[/?#]|$)/);
  await expect(viewer.getByText('Согласовано (всего)', { exact: true })).toBeVisible();
  await screenshot(viewer, 'viewer-report');
});

const preview = process.env.RFA_BROWSER_LOCALE_PREVIEW;
if (preview) {
  test('Изолированное сравнение локали формы (только скриншот)', async ({ login }) => {
    if (stand.variant !== 'clean' || !['before', 'after'].includes(preview)
        || process.env.RFA_BROWSER_SCREENSHOTS !== '1') {
      throw new Error('Сравнение локали: clean + RFA_BROWSER_LOCALE_PREVIEW=before|after + скриншоты');
    }
    const ivan = await login('ivan');
    await openNew(ivan);
    await expect(toolbar(ivan).getByRole('button', {
      name: preview === 'before' ? 'Save' : 'Сохранить', exact: true,
    })).toBeVisible();
    await expect(toolbar(ivan)).toContainText(preview === 'before' ? /Access Request/i : /Заявка на доступ/i);
    await screenshot(ivan, `locale-${preview}`);
  });
}
