// Платежи, база знаний и комплекты ГРМ. Использует $, el, button, api, safe, data из index.html.
const sections = {
  payments: {add: 'Новый платёж', fields: [['date', 'Дата', 'date', true], ['client', 'Клиент или поставщик', 'text', true],
    ['amount', 'Сумма, ₽', 'number', true], ['status', 'Статус', ['Ожидается', 'Оплачен', 'Отменён'], true], ['note', 'Комментарий', 'text']]},
  articles: {add: 'Новая статья', fields: [['title', 'Название', 'text', true], ['body', 'Текст', 'area', true]]},
  kits: {add: 'Новый комплект', fields: [['brand', 'Марка', 'text', true], ['model', 'Модель', 'text', true], ['engine', 'Двигатель', 'text'],
    ['years', 'Годы выпуска', 'text'], ['article', 'Артикул комплекта', 'text', true], ['contents', 'Состав комплекта', 'area'], ['note', 'Примечание', 'area']]}
};
let extraRows = [], extraName = '', query = '';
const money = n => n.toLocaleString('ru', {maximumFractionDigits: 2}) + ' ₽';
const plain = s => String(s ?? '').toLowerCase().replaceAll('ё', 'е');

async function openExtra(name) {
  if (name !== extraName) query = '';
  extraName = name;
  $('#extra').replaceChildren();
  await safe(async () => {
    const rows = await api('x/' + name);
    if (tab !== name) return;
    extraRows = rows;
    renderExtra();
  })();
}

function editForm(name, row = {}) {
  const form = el('form');
  for (const [key, title, type, required] of sections[name].fields) {
    let input;
    if (Array.isArray(type)) { input = el('select'); input.append(...type.map(o => new Option(o, o))); }
    else if (type === 'area') { input = el('textarea'); input.rows = 4; }
    else { input = el('input'); input.type = type; if (type === 'number') { input.step = '0.01'; input.min = '0.01'; } }
    input.name = key; input.required = !!required; input.ariaLabel = title;
    if (type !== 'date' && !Array.isArray(type)) input.placeholder = title;
    if (row[key] !== undefined) input.value = row[key];
    else if (type === 'date') input.value = new Date().toLocaleDateString('sv');
    form.append(input);
  }
  form.append(el('button', '', 'Сохранить'));
  form.onsubmit = safe(async e => {
    e.preventDefault();
    await api('x/' + name, {...Object.fromEntries(new FormData(form)), id: row.id});
    $('#msg').textContent = 'Сохранено'; await openExtra(name);
  });
  return form;
}

function collapsible(title, content) {
  const box = el('details', 'tile ad');
  box.append(el('summary', '', title), content);
  return box;
}

function rowButtons(name, row, card) {
  const actions = el('div', 'actions');
  actions.append(button('Изменить', 'Изменить запись', () => card.replaceWith(editForm(name, row))));
  if (data.me === 0) actions.append(button('Удалить', 'Удалить запись', safe(async () => {
    if (confirm('Удалить запись?')) { await api('x/' + name + '/delete', {id: row.id}); await openExtra(name); }
  })));
  return actions;
}

function renderExtra() {
  const name = extraName, search = el('input'), list = el('div');
  search.type = 'search'; search.placeholder = name === 'kits' ? 'Марка, модель, двигатель или артикул' : 'Поиск';
  search.ariaLabel = 'Поиск'; search.value = query;
  search.oninput = () => { query = search.value; drawList(list); };
  const top = [collapsible('+ ' + sections[name].add, editForm(name))];
  if (name === 'kits') top.push(collapsible('Загрузить список из Excel (CSV)', importBox()));
  if (name === 'payments') top.push(button('Скачать для Excel', 'Скачать платежи', downloadPayments));
  $('#extra').replaceChildren(...top, search, list);
  drawList(list);
}

function drawList(list) {
  const name = extraName, words = plain(query).split(/\s+/).filter(Boolean);
  const found = extraRows.filter(r => { const text = plain(Object.values(r).join(' ')); return words.every(w => text.includes(w)); });
  if (!found.length) { list.replaceChildren(el('p', '', extraRows.length ? 'Ничего не найдено' : 'Пока нет записей')); return; }
  if (name === 'payments') {
    const total = status => found.filter(r => r.status === status).reduce((sum, r) => sum + r.amount, 0);
    const wrap = el('div', 'tile scroll'), table = el('table'), head = table.insertRow();
    head.append(...['Дата', 'Клиент', 'Сумма', 'Статус', 'Комментарий', ''].map(t => el('th', '', t)));
    for (const r of found) {
      const tr = table.insertRow();
      for (const v of [r.date.split('-').reverse().join('.'), r.client, money(r.amount), r.status, r.note]) tr.insertCell().textContent = v;
      // форма правки появляется над таблицей
      const actions = rowButtons(name, r, {replaceWith: form => { list.prepend(form); form.scrollIntoView(); }});
      tr.insertCell().append(actions);
    }
    wrap.append(table);
    list.replaceChildren(el('p', '', `Оплачено: ${money(total('Оплачен'))} · Ожидается: ${money(total('Ожидается'))}`), wrap);
    return;
  }
  const cards = found.slice(0, 100).map(r => {
    const card = el('div', 'tile ad');
    if (name === 'articles') {
      const box = el('details');
      box.append(el('summary', '', r.title), el('div', '', r.body));
      card.append(box, rowButtons(name, r, card));
    } else {
      card.append(el('strong', '', `${r.brand} ${r.model}`), el('div', '', [r.engine, r.years].filter(Boolean).join(' · ')),
        el('div', '', 'Артикул: ' + r.article));
      if (r.contents) card.append(el('div', '', 'Состав: ' + r.contents));
      if (r.note) card.append(el('div', '', r.note));
      if (r.price !== null || r.stock !== null) card.append(el('div', '', `1С: цена ${r.price ?? '—'} ₽, остаток ${r.stock ?? '—'}`));
      card.append(rowButtons(name, r, card));
    }
    return card;
  });
  if (found.length > 100) cards.push(el('p', '', `Показаны 100 из ${found.length}. Уточните поиск.`));
  list.replaceChildren(...cards);
}

function importBox() {
  const box = el('div', 'ad'), file = el('input');
  file.type = 'file'; file.accept = '.csv'; file.ariaLabel = 'Файл CSV';
  file.onchange = safe(async () => {
    const bytes = await file.files[0].arrayBuffer();
    let text;
    try { text = new TextDecoder('utf-8', {fatal: true}).decode(bytes); }
    catch (e) { text = new TextDecoder('windows-1251').decode(bytes); }  // обычный CSV из русского Excel
    const r = await api('x/kits/import', {csv: text});
    $('#msg').textContent = `Добавлено: ${r.added}, пропущено: ${r.skipped}`; await openExtra('kits');
  });
  box.append(el('div', '', 'Столбцы: Марка;Модель;Двигатель;Годы;Артикул;Состав;Примечание'), file);
  return box;
}

function downloadPayments() {
  // апостроф не даёт Excel выполнить текст как формулу
  const cell = v => '"' + String(v).replace(/^[=+\-@\t]/, "'$&").replaceAll('"', '""') + '"';
  const lines = [['Дата', 'Клиент', 'Сумма', 'Статус', 'Комментарий'],
    ...extraRows.map(r => [r.date, r.client, String(r.amount).replace('.', ','), r.status, r.note])];
  const link = el('a');
  link.href = URL.createObjectURL(new Blob(['﻿' + lines.map(l => l.map(cell).join(';')).join('\r\n')], {type: 'text/csv'}));
  link.download = 'payments.csv'; link.click();
  URL.revokeObjectURL(link.href);
}
