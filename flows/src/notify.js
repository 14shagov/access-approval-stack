export const code = async (inputs) => {
  const { erp_base, erp_key, erp_secret, tg_base, tg_token, raw } = inputs;

  let request_name = '';
  try {
    const parsed = JSON.parse(raw || '{}');
    request_name = parsed.name || '';
  } catch (e) {
    return { ok: false, reason: 'bad_json' };
  }

  const erpHeaders = {
    'Content-Type': 'application/json',
    Authorization: `token ${erp_key}:${erp_secret}`,
  };
  const tgUrl = (method) => `${tg_base}/bot${tg_token}/${method}`;

  const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

  const callErp = async (method, payload) => {
    let lastError = 'unknown';
    for (let attempt = 1; attempt <= 3; attempt++) {
      try {
        const response = await fetch(`${erp_base}/api/method/rfa_access.api.${method}`, {
          method: 'POST',
          headers: erpHeaders,
          body: JSON.stringify(payload),
        });
        const text = await response.text();
        let data = {};
        try { data = JSON.parse(text); } catch (e) { data = {}; }
        if (response.status >= 500) {
          lastError = `http_${response.status}`;
        } else {
          return { ok: response.ok, status: response.status, data: data.message ?? data };
        }
      } catch (error) {
        lastError = 'network';
      }
      if (attempt < 3) await sleep(attempt === 1 ? 800 : 2500);
    }
    return { ok: false, status: 0, data: {}, error: lastError };
  };

  const callTg = async (method, payload, attempts = 2) => {
    for (let attempt = 1; attempt <= attempts; attempt++) {
      try {
        const response = await fetch(tgUrl(method), {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(payload),
          signal: AbortSignal.timeout(10_000),
        });
        const data = await response.json().catch(() => ({}));
        if (!data.ok && data.error_code === 429 && attempt < attempts) {
          const wait = Number(data.parameters && data.parameters.retry_after ? data.parameters.retry_after : 1);
          await sleep(Math.min(wait, 5) * 1000);
          continue;
        }
        return data;
      } catch (error) {
        // Telegram мог принять POST до обрыва. Повторяем только явный HTTP 429.
        return { ok: false, error_code: 0, description: 'network' };
      }
    }
    return { ok: false, error_code: 0, description: 'network' };
  };

  if (!request_name) return { ok: false, reason: 'no_request_name' };

  const prepared = await callErp('prepare_notification', { name: request_name });
  if (!prepared.ok) {
    return { ok: false, reason: 'prepare_failed', error: prepared.error || 'bad_response' };
  }

  const chatIds = (prepared.data && prepared.data.chat_ids) || [];
  const message = (prepared.data && prepared.data.message) || {};
  if (!chatIds.length) return { ok: true, sent: 0, skipped: 0, failed: 0, reason: 'no_recipients' };

  const escapeHtml = (value) =>
    String(value ?? '').replace(/[&<>"]/g, (ch) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[ch]));

  const services = (message.services || []).map(escapeHtml).join(', ');
  const text =
    `<b>Заявка ${escapeHtml(message.name)}</b>\n` +
    `Сотрудник: ${escapeHtml(message.employee)}\n` +
    `Сервисы: ${services}\n` +
    `Доступ до: ${escapeHtml(message.valid_until)}\n` +
    `Автор: ${escapeHtml(message.author)}`;

  const replyMarkup = {
    inline_keyboard: [[
      { text: 'Согласовать', callback_data: `d:${message.name}:a` },
      { text: 'Отклонить', callback_data: `d:${message.name}:r` },
    ]],
  };

  let sent = 0;
  let skipped = 0;
  const failed = [];

  for (const chatId of chatIds) {
    const payload = { name: request_name, chat_id: String(chatId) };
    const claim = await callErp('claim_telegram_notification', payload);
    if (!claim.ok) { failed.push({ chat_id: String(chatId), stage: 'claim' }); continue; }
    if (!claim.data.claimed) { skipped++; continue; }
    const result = await callTg('sendMessage', {
      chat_id: chatId,
      text,
      parse_mode: 'HTML',
      reply_markup: replyMarkup,
    });
    const messageId = result && result.result && result.result.message_id;
    if (result && result.ok && messageId) {
      sent++;
      const registered = await callErp('register_telegram_message', {
        ...payload, message_id: String(messageId),
      });
      if (!registered.ok) failed.push({ chat_id: String(chatId), stage: 'register' });
    } else {
      failed.push({ chat_id: String(chatId), error: (result && result.error_code) || 0 });
    }
  }

  return { ok: true, sent, skipped, failed, total: chatIds.length };
};
