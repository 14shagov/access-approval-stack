export const code = async (inputs) => {
  const { tg_base, tg_token, erp_base, erp_key, erp_secret, raw } = inputs;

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

  const callTg = async (method, payload, signal) => {
    try {
      const response = await fetch(tgUrl(method), {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
        signal,
      });
      return await response.json().catch(() => ({ ok: false }));
    } catch (error) {
      return { ok: false, error_code: 0 };
    }
  };

  const reply = async (chatId, text, replyMarkup, signal) => callTg('sendMessage', {
    chat_id: chatId,
    text,
    parse_mode: 'HTML',
    reply_markup: replyMarkup,
  }, signal);

  const errorInfo = (result) => {
    const payload = (result && result.data) || {};
    return {
      type: payload.exc_type || (result && result.error) || 'unknown',
      message: payload.exception || '',
    };
  };

  const escapeHtml = (value) =>
    String(value ?? '').replace(/[&<>"]/g, (ch) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[ch]));

  const buttons = (name, prefix, label = '') => [
    { text: `${label}Согласовать`, callback_data: `${prefix}:${name}:a` },
    { text: `${label}Отклонить`, callback_data: `${prefix}:${name}:r` },
  ];

  const deliverBacklog = async (telegramId, chatId) => {
    const pending = await callErp('telegram_pending', {
      telegram_user_id: telegramId, chat_id: String(chatId), undelivered: true,
    });
    if (!pending.ok || !pending.data.bound) return { sent: 0, failed: 1, hasMore: false };
    let sent = 0;
    let failed = 0;
    for (const item of (pending.data.requests || []).slice(0, 10)) {
      const payload = { name: item.name, chat_id: String(chatId) };
      const claim = await callErp('claim_telegram_notification', payload);
      if (!claim.ok) { failed++; continue; }
      if (!claim.data.claimed) continue;
      await sleep(1050); // Telegram ограничивает частоту отправки в один чат.
      const text =
        `<b>Заявка ${escapeHtml(item.name)}</b>\n` +
        `Сотрудник: ${escapeHtml(item.employee)}\n` +
        `Сервисы: ${(item.services || []).map(escapeHtml).join(', ')}\n` +
        `Доступ до: ${escapeHtml(item.valid_until)}\n` +
        `Автор: ${escapeHtml(item.author)}`;
      const result = await reply(chatId, text, { inline_keyboard: [buttons(item.name, 'd')] }, AbortSignal.timeout(10_000));
      const messageId = result.result && result.result.message_id;
      if (!result.ok || !messageId) { failed++; continue; }
      sent++;
      const registered = await callErp('register_telegram_message', { ...payload, message_id: String(messageId) });
      if (!registered.ok) failed++;
    }
    return { sent, failed, hasMore: pending.data.has_more };
  };

  let update = {};
  try { update = JSON.parse(raw || '{}'); } catch (e) { return { ok: false, reason: 'bad_json' }; }

  if (update.callback_query) {
    const query = update.callback_query;
    const data = String(query.data || '');
    const parts = data.split(':');
    const fromId = String((query.from && query.from.id) || '');
    const isPendingPage = parts[0] === 'p';
    const valid = fromId && parts.length === 3 && parts[1] && (parts[0] === 'd' || isPendingPage) &&
      (parts[2] === 'a' || parts[2] === 'r');

    if (!valid) {
      await callTg('answerCallbackQuery', { callback_query_id: query.id, text: 'Сообщение устарело.', show_alert: false });
      return { ok: true, action: 'callback_invalid' };
    }

    const name = parts[1];
    const decision = parts[2] === 'a' ? 'Approved' : 'Rejected';
    const decided = await callErp('decide_access_request', {
      name,
      decision,
      telegram_user_id: fromId,
    });

    const texts = {
      applied: decision === 'Approved' ? 'Готово: согласовано.' : 'Готово: отклонено.',
      already_applied: 'Это решение уже было применено.',
      AccessRequestAlreadyDecided: 'Заявка уже обработана.',
      AccessRequestSelfDecision: 'Нельзя решать по собственной заявке или по заявке на себя.',
      AccessRequestNotApprover: 'Вы не назначены согласующим по этой заявке.',
      AccessRequestNotBound: 'Telegram не привязан. Отправьте /start КОД.',
      AccessRequestNotFound: 'Заявка не найдена.',
      AccessRequestForbidden: 'Нет прав на решение.',
    };

    let answerText = 'Не удалось применить решение.';
    let isError = false;
    let applied = false;
    let finalStatus = decision;
    let decidedBody = {};

    if (decided.status === 0) {
      answerText = 'Сервис временно недоступен, нажмите ещё раз.';
      isError = true;
    } else if (decided.ok) {
      decidedBody = decided.data || {};
      const result = decidedBody.result || 'applied';
      finalStatus = decidedBody.status || decision;
      applied = result === 'applied' || result === 'already_applied';
      answerText = texts[result] || answerText;
      isError = result !== 'applied' && result !== 'already_applied';
    } else {
      const info = errorInfo(decided);
      answerText = texts[info.type] || 'Не удалось применить решение.';
      isError = true;
    }

    await callTg('answerCallbackQuery', {
      callback_query_id: query.id,
      text: answerText,
      show_alert: isError,
    });

    let edited = 0;
    let msgsOk = false;
    let rowsCount = 0;
    if (applied) {
      const menu = query.message;
      const keyboard = menu?.reply_markup?.inline_keyboard;
      if (isPendingPage && menu?.chat?.type === 'private' && Array.isArray(keyboard)) {
        await callTg('editMessageReplyMarkup', {
          chat_id: menu.chat.id,
          message_id: menu.message_id,
          reply_markup: { inline_keyboard: keyboard.filter((row) => !row.some((button) =>
            button.callback_data === `p:${name}:a` || button.callback_data === `p:${name}:r`)) },
        });
      }
      const messages = await callErp('get_telegram_messages', { name });
      msgsOk = !!(messages && messages.ok);
      const rows = (messages.ok && messages.data && messages.data.messages) || [];
      rowsCount = rows.length;
      const label = finalStatus === 'Approved' ? 'Согласовано' : 'Отклонено';
      const byName = decidedBody.decided_by_name || '';
      const byEmail = decidedBody.decided_by || '';
      const who = byName && byEmail && byName !== byEmail
        ? `${byName} (${byEmail})`
        : (byName || byEmail || '—');
      const when = decidedBody.decided_at_display || decidedBody.decided_at || '—';
      let details = '';
      const summary = messages.ok && messages.data && messages.data.summary;
      if (summary && summary.employee) {
        const svcs = (summary.services || []).map(escapeHtml).join(', ');
        details =
          `Сотрудник: ${escapeHtml(summary.employee)}\n` +
          `Сервисы: ${svcs}\n` +
          `Доступ до: ${escapeHtml(summary.valid_until || '')}\n`;
      }
      const finalText =
        `<b>${label}</b>\n` +
        `Заявка: ${escapeHtml(name)}\n` +
        details +
        `Кем: ${escapeHtml(who)}\n` +
        `Когда: ${escapeHtml(when)}`;
      for (const row of rows) {
        const edit = await callTg('editMessageText', {
          chat_id: row.chat_id,
          message_id: row.message_id,
          text: finalText,
          parse_mode: 'HTML',
          reply_markup: { inline_keyboard: [] },
        });
        if (edit && edit.ok) edited++;
      }
    }

    return { ok: true, action: 'callback', result: answerText, applied, edited, msgsOk, rows: rowsCount };
  }

  const message = update.message || {};
  const chat = message.chat || {};
  const text = String(message.text || '').trim();
  const fromId = String((message.from && message.from.id) || '');
  const userName = (message.from && message.from.username) || null;

  if (chat.type !== 'private') {
    return { ok: true, action: 'ignored_group' };
  }

  const send = async (body) => reply(chat.id, body);

  if (text.startsWith('/start')) {
    const code = text.split(/\s+/).slice(1).join('').trim();
    if (!code) {
      await send('Отправьте /start КОД — код выдаёт администратор.');
      return { ok: true, action: 'start_hint' };
    }
    const bound = await callErp('telegram_bind', {
      code,
      telegram_user_id: fromId,
      chat_id: String(chat.id),
      chat_type: 'private',
      telegram_username: userName,
    });
    if (bound.ok) {
      const result = (bound.data && bound.data.result) || 'bound';
      const textOut = result === 'already_bound'
        ? 'Вы уже привязаны к этому аккаунту.'
        : 'Готово: Telegram привязан. Теперь вы будете получать заявки.';
      await send(textOut);
      const backlog = await deliverBacklog(fromId, chat.id);
      if (backlog.hasMore || backlog.failed) {
        await sleep(1050);
        await send('Все назначенные вам заявки в ожидании доступны через /pending.');
      }
      return { ok: true, action: 'bind', result, backlog };
    }
    if (bound.status === 0) {
      await send('Сервис временно недоступен, попробуйте позже.');
      return { ok: false, action: 'bind_unavailable' };
    }
    const info = errorInfo(bound);
    const known = {
      TelegramBindError: 'Не удалось привязаться. Проверьте код или обратитесь к администратору.',
      TelegramRateLimited: 'Слишком много попыток. Попробуйте позже.',
    };
    await send(known[info.type] || 'Не удалось привязаться. Проверьте код.');
    return { ok: true, action: 'bind_failed', result: info.type };
  }

  if (text === '/whoami') {
    const who = await callErp('telegram_whoami', { telegram_user_id: fromId });
    if (who.status === 0) {
      await send('Сервис временно недоступен, попробуйте позже.');
      return { ok: false, action: 'whoami_unavailable' };
    }
    const body = (who.ok && who.data) || {};
    if (!body.bound) {
      await send('Telegram не привязан. Отправьте /start КОД.');
      return { ok: true, action: 'whoami_unbound' };
    }
    await send(`Вы: ${escapeHtml(body.user)}\nЗаявок в ожидании: ${body.pending_requests || 0}`);
    return { ok: true, action: 'whoami' };
  }

  if (text.split(/\s+/, 1)[0] === '/pending') {
    const match = /^\/pending(?:\s+([1-9][0-9]{0,5}))?$/.exec(text);
    if (!match) {
      await send('Используйте /pending или /pending 2 (номер страницы).');
      return { ok: true, action: 'pending_hint' };
    }
    const page = Number(match[1] || 1);
    const pending = await callErp('telegram_pending', { telegram_user_id: fromId, chat_id: String(chat.id), page });
    if (!pending.ok) {
      const error = errorInfo(pending);
      await send(error.type === 'AccessRequestForbidden'
        ? 'Нет прав на просмотр заявок согласующего.'
        : 'Не удалось получить список. Попробуйте позже.');
      return { ok: false, action: 'pending_failed' };
    }
    if (!pending.data.bound) {
      await send('Telegram не привязан. Отправьте /start КОД.');
      return { ok: true, action: 'pending_unbound' };
    }
    const requests = pending.data.requests || [];
    if (!requests.length) {
      await send(page === 1 ? 'Назначенных вам заявок в ожидании нет.' : 'На этой странице нет заявок. Начните с /pending.');
      return { ok: true, action: 'pending_empty' };
    }
    const lines = requests.map((item, i) => `${i + 1}. ${escapeHtml(item.name)} — ${escapeHtml(String(item.employee || '—').slice(0, 120))}`);
    const more = pending.data.has_more ? `\nСледующая страница: /pending ${page + 1}` : '';
    const result = await reply(chat.id, `<b>Заявки в ожидании (стр. ${page})</b>\n${lines.join('\n')}${more}`, {
      inline_keyboard: requests.map((item, i) => buttons(item.name, 'p', `${i + 1}. `)),
    });
    return { ok: !!result.ok, action: 'pending', count: requests.length };
  }

  if (text === '/unbind') {
    const result = await callErp('telegram_unbind', { telegram_user_id: fromId });
    if (result.status === 0) {
      await send('Сервис временно недоступен, попробуйте позже.');
      return { ok: false, action: 'unbind_unavailable' };
    }
    const kind = (result.data && result.data.result) || '';
    await send(kind === 'unbound' ? 'Привязка отключена.' : 'Активной привязки не было.');
    return { ok: true, action: 'unbind', result: kind };
  }

  await send('Команда не распознана. Доступны /start КОД, /whoami, /pending, /unbind.');
  return { ok: true, action: 'unknown' };
};
