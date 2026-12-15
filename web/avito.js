// Раздел «Авито»: объявления, чаты и CRM. Использует $, el, button, api, safe из index.html.
let sub = 'ads', report = {ads: [], goods: []}, crm = {stages: [], leads: []}, chatList = [], openChat = null, stageFilter = '';

const say = text => { $('#msg').textContent = text; };

async function openAvito(name) {
  sub = name;
  const root = $('#avito'), menu = el('nav'), body = el('div');
  for (const [id, title] of [['ads', 'Объявления'], ['chats', 'Чаты'], ['crm', 'CRM']]) {
    const b = button(title, title, () => { openChat = null; say(''); openAvito(id); });
    if (id === sub) b.className = 'on';
    menu.append(b);
  }
  root.replaceChildren(menu, body);
  await safe(async () => {
    if (sub === 'ads') { report = await api('avito'); renderAds(body); }
    else if (sub === 'crm') { crm = await api('avito/leads'); renderCrm(body); }
    else if (openChat) await renderChat(body);
    else { chatList = await api('avito/chats'); renderChats(body); }
  })();
}

const goodLabel = g => (g.article ? g.article + ' — ' : '') + g.name;

function editor(ad, field, title, current, path) {
  const row = el('div', 'setting'), label = el('label', '', title + ' '), input = el('input');
  input.type = 'number'; input.min = field === 'price' ? 1 : 0; input.step = 1;
  input.value = current ?? ''; input.ariaLabel = title + ': ' + ad.title;
  label.append(input);
  const save = button('Отправить', 'Отправить на Авито: ' + title + ', ' + ad.title, safe(async () => {
    const value = Number(input.value);
    if (input.value === '' || !Number.isInteger(value)) throw Error('Введите целое число');
    if (!confirm(`Изменить на Авито «${ad.title}»?\n${title}: ${current ?? '—'} → ${value}`)) return;
    await api(path, {id: ad.id, value}); say('Изменено на Авито'); await openAvito('ads');
  }));
  row.append(label, save);
  return row;
}

function renderAds(body) {
  const labels = new Map();
  for (const g of report.goods) {
    let label = goodLabel(g);
    while (labels.has(label)) label += ' *';
    labels.set(label, g.ref);
  }
  $('#goods').replaceChildren(...[...labels.keys()].map(l => new Option(l, l)));
  const bad = report.ads.filter(a => a.problems.length).length;
  const update = button('Обновить из 1С и Авито', 'Обновить из 1С и Авито', safe(async () => {
    say('Загружаю…');
    const r = await api('avito/sync', {});
    say(Object.entries(r).map(([k, v]) => k + ' — ' + v).join('; '));
    await openAvito('ads');
  }));
  body.replaceChildren(update, el('p', '', `Активных объявлений: ${report.ads.length}, требуют внимания: ${bad}`),
    ...report.ads.map(a => {
      const card = el('div', 'tile ad'), title = el('a', '', a.title), input = el('input');
      if (a.url.startsWith('https://')) title.href = a.url;
      title.target = '_blank'; title.rel = 'noopener';
      input.setAttribute('list', 'goods');
      input.placeholder = 'Товар из 1С'; input.ariaLabel = 'Товар для объявления ' + a.title;
      const current = [...labels].find(([, ref]) => ref === a.good_ref);
      input.value = current ? current[0] : '';
      input.onchange = safe(async () => {
        const value = input.value.trim();
        if (value && !labels.has(value)) throw Error('Выберите товар из списка');
        await api('avito/link', {id: a.id, ref: labels.get(value) || ''}); await openAvito('ads');
      });
      card.append(title, el('div', '', `1С: цена ${a.price_1c ?? '—'} ₽, остаток ${a.stock ?? '—'}`),
        el('div', '', a.problems.length ? '⚠ ' + a.problems.join(', ') : '✓ совпадает'), input);
      if (can('avito_edit')) card.append(editor(a, 'price', 'Цена, ₽', a.price, 'avito/price'),
        editor(a, 'quantity', 'Остаток', a.quantity, 'avito/quantity'));
      else card.append(el('div', '', `Авито: ${a.price ?? '—'} ₽, остаток ${a.quantity ?? '—'}`));
      return card;
    }));
}

function renderChats(body) {
  body.replaceChildren(button('Обновить', 'Обновить чаты', () => openAvito('chats')),
    ...(chatList.length ? chatList.map(c => {
      const card = el('div', 'tile ad');
      card.append(el('strong', '', c.client), el('div', '', c.ad), el('div', '', c.last),
        button('Открыть', 'Открыть чат с ' + c.client, () => { openChat = c; openAvito('chats'); }));
      return card;
    }) : [el('p', '', 'Чатов нет')]));
}

async function loadThread(box) {
  const chat = openChat.id, list = await api('avito/messages?chat=' + encodeURIComponent(chat));
  box.replaceChildren(...list.map(m => el('div', m.out ? 'tile ad bubble mine' : 'tile ad bubble',
    `${m.out ? 'Вы' : openChat.client}, ${new Date(m.created * 1000).toLocaleString('ru')}\n${m.text}`)));
}

async function renderChat(body) {
  const box = el('div'), form = el('form'), text = el('textarea'), send = el('button', '', 'Отправить');
  text.required = true; text.maxLength = 1000; text.rows = 3; text.placeholder = 'Ответ покупателю';
  form.append(text, send);
  form.onsubmit = safe(async e => {
    e.preventDefault(); send.disabled = true;
    try { await api('avito/send', {chat: openChat.id, text: text.value}); text.value = ''; await loadThread(box); }
    finally { send.disabled = false; }
  });
  body.replaceChildren(button('← Все чаты', 'Все чаты', () => { openChat = null; openAvito('chats'); }),
    el('h2', '', openChat.client), el('p', '', openChat.ad), box, form);
  await loadThread(box);
}

function renderCrm(body) {
  const add = el('form'), filter = el('select');
  add.innerHTML = '<input name="client" placeholder="Имя клиента" required><input name="ad" placeholder="Что интересует"><button>Добавить клиента</button>';
  add.onsubmit = safe(async e => {
    e.preventDefault();
    await api('avito/leads', Object.fromEntries(new FormData(add))); await openAvito('crm');
  });
  const count = stage => crm.leads.filter(l => l.stage === stage).length;
  filter.ariaLabel = 'Этап';
  filter.append(new Option(`Все этапы (${crm.leads.length})`, ''), ...crm.stages.map(s => new Option(`${s} (${count(s)})`, s)));
  filter.value = stageFilter;
  filter.onchange = () => { stageFilter = filter.value; renderCrm(body); };
  body.replaceChildren(add, el('p'), filter, ...crm.leads.filter(l => !stageFilter || l.stage === stageFilter).map(l => {
    const card = el('div', 'tile ad'), stage = el('select'), note = el('textarea');
    stage.ariaLabel = 'Этап: ' + l.client; stage.append(...crm.stages.map(s => new Option(s, s))); stage.value = l.stage;
    note.value = l.note; note.placeholder = 'Заметка'; note.ariaLabel = 'Заметка: ' + l.client; note.maxLength = 2000;
    card.append(el('strong', '', l.client), el('div', '', l.ad), el('div', '', l.last), stage, note,
      button('Сохранить', 'Сохранить: ' + l.client, safe(async () => {
        await api('avito/lead', {chat: l.chat_id, stage: stage.value, note: note.value});
        l.stage = stage.value; l.note = note.value; say('Сохранено'); renderCrm(body);
      })));
    if (!l.chat_id.startsWith('manual-')) card.append(button('Открыть чат', 'Открыть чат: ' + l.client, () => {
      openChat = {id: l.chat_id, client: l.client, ad: l.ad}; openAvito('chats');
    }));
    return card;
  }));
}
