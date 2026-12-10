// Окно «Администрирование»: новый логин, роли и сброс пароля. Пункт меню виден только админу; каждый запрос ещё раз проверяет сервер.
(function () {
  if (location.pathname === '/login') return;
  if (localStorage.getItem('primary_analitics_role') !== 'admin') return;
  const $ = (id) => document.getElementById(id);
  const openBtn = $('nav-accounts');
  const form = $('accounts-add-form');
  // PrimaryAnalitics объявлен через const в app.js: это имя страницы, не свойство window.
  if (!openBtn || !form || typeof PrimaryAnalitics === 'undefined') return;
  openBtn.classList.remove('d-none');

  const ADD_ROLES = ['manager', 'admin', 'user'];

  function show(id, text) {
    const el = $(id);
    el.textContent = text || '';
    el.classList.toggle('d-none', !text);
  }

  function showOk(id, text) {
    const el = $(id);
    el.replaceChildren();
    const mark = document.createElement('span');
    mark.className = 'text-success me-1';
    mark.setAttribute('aria-hidden', 'true');
    mark.textContent = '✓';
    el.append(mark, document.createTextNode(text));
    el.classList.remove('d-none');
  }

  function apiError(err) {
    if (err && window.PrimaryAnaliticsErrors) return PrimaryAnaliticsErrors.text(err.detail || err.message, err.status);
    return (err && err.message) || 'Не удалось выполнить действие.';
  }

  function checkedRoles(root) {
    return [...root.querySelectorAll('input[type="checkbox"]:checked')].map((input) => input.value);
  }

  function exclusiveRole(root, input) {
    if (!input.checked) return;
    const drop = input.value === 'user' ? ['admin', 'manager'] : ['user'];
    for (const value of drop) {
      const other = root.querySelector(`input[value="${value}"]`);
      if (other) other.checked = false;
    }
  }

  function bindExclusive(root) {
    root.querySelectorAll('input[type="checkbox"]').forEach((input) => {
      input.addEventListener('change', () => exclusiveRole(root, input));
    });
  }
  bindExclusive(form);

  const ROLE_LINES = { admin: 'Администратор', manager: 'Менеджер', user: 'Заказчик' };
  const ROLE_ORDER = ['admin', 'manager', 'user'];
  let allItems = [];

  function passwordState(item) {
    if (item.reset_pending && !item.has_password) return 'ждёт новый';
    if (item.has_password) return 'задан';
    return 'ещё не задан';
  }

  function searchNeedle() {
    const text = ($('accounts-search').value || '').trim().toLocaleLowerCase('ru');
    return text.length >= 3 ? text : '';
  }

  function matches(item, needle) {
    const first = item.first_name || '';
    const last = item.last_name || '';
    const hay = [item.login || '', first, last, (last + ' ' + first).trim(), (first + ' ' + last).trim()];
    return hay.some((part) => part.toLocaleLowerCase('ru').includes(needle));
  }

  function visibleItems() {
    const needle = searchNeedle();
    if (!needle) return allItems;
    return allItems.filter((item) => matches(item, needle));
  }

  function render() {
    const body = $('accounts-body');
    const items = visibleItems();
    body.replaceChildren();
    for (const item of items) {
      const tr = document.createElement('tr');
      const loginCell = document.createElement('td');
      const person = document.createElement('div');
      const named = [item.last_name, item.first_name].filter(Boolean).join(' ');
      person.textContent = named || 'ФИО не задано';
      const loginLine = document.createElement('div');
      loginLine.textContent = item.login;
      loginCell.append(person, loginLine);
      const rolesCell = document.createElement('td');
      const have = new Set(item.roles || []);
      for (const role of ROLE_ORDER) {
        if (!have.has(role)) continue;
        const line = document.createElement('div');
        line.textContent = ROLE_LINES[role];
        rolesCell.append(line);
      }
      const stateCell = document.createElement('td');
      stateCell.textContent = passwordState(item);
      const actionCell = document.createElement('td');
      const reset = document.createElement('button');
      reset.type = 'button';
      reset.className = 'btn btn-sm btn-outline-danger';
      reset.textContent = 'Сбросить пароль';
      const canReset = item.has_password || item.reset_pending;
      reset.disabled = !canReset;
      reset.addEventListener('click', () => resetPassword(item.login, reset));
      actionCell.append(reset);
      tr.append(loginCell, rolesCell, stateCell, actionCell);
      body.append(tr);
    }
    $('accounts-loading').classList.add('d-none');
    $('accounts-table').classList.toggle('d-none', !items.length);
    if (!allItems.length) {
      $('accounts-loading').textContent = 'Список входа пуст.';
      $('accounts-loading').classList.remove('d-none');
    }
  }

  async function load() {
    show('accounts-error', '');
    $('accounts-loading').textContent = 'Загружаю список…';
    $('accounts-loading').classList.remove('d-none');
    $('accounts-table').classList.add('d-none');
    try {
      const data = await PrimaryAnalitics.apiJson('/admin/accounts');
      allItems = data.items || [];
      render();
    } catch (err) {
      $('accounts-loading').classList.add('d-none');
      show('accounts-error', apiError(err));
    }
  }

  function leaveIfSelf(body) {
    if (!body || !body.self) return false;
    if (body.sessions_closed === false) return false;
    PrimaryAnalitics.logout();
    return true;
  }

  async function resetPassword(login, button) {
    const question = 'Сбросить пароль «' + login + '»? Его входы закроются. Новый пароль он задаст сам после кода.';
    if (!window.confirm(question)) return;
    show('accounts-error', '');
    show('accounts-status', '');
    button.disabled = true;
    try {
      const body = await PrimaryAnalitics.apiJson('/admin/accounts/reset', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ login: login }),
      });
      if (leaveIfSelf(body)) return;
      show('accounts-status', 'Пароль сброшен. Человек задаст новый после кода.');
      await load();
    } catch (err) {
      show('accounts-error', apiError(err));
      button.disabled = false;
    }
  }

  openBtn.addEventListener('click', () => {
    show('accounts-error', '');
    show('accounts-status', '');
    $('accounts-search').value = '';
    $('accounts-login').value = '';
    for (const role of ADD_ROLES) {
      const input = $('accounts-role-' + role);
      if (input) input.checked = role === 'manager';
    }
    bootstrap.Modal.getOrCreateInstance($('accountsModal')).show();
    load();
  });
  $('accountsModal').addEventListener('shown.bs.modal', () => $('accounts-login').focus());
  $('accounts-search').addEventListener('input', render);

  form.addEventListener('submit', async (event) => {
    event.preventDefault();
    show('accounts-error', '');
    show('accounts-status', '');
    const button = $('accounts-add');
    const login = $('accounts-login').value.trim();
    if (!login) return show('accounts-error', 'Укажите логин');
    const roles = checkedRoles(form);
    button.disabled = true;
    try {
      await PrimaryAnalitics.apiJson('/admin/accounts', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ login: login, roles: roles }),
      });
      $('accounts-login').value = '';
      for (const role of ADD_ROLES) {
        const input = $('accounts-role-' + role);
        if (input) input.checked = role === 'manager';
      }
      showOk('accounts-status', 'Логин добавлен. Пароль человек задаст сам при регистрации.');
      await load();
    } catch (err) {
      show('accounts-error', apiError(err));
    } finally {
      button.disabled = false;
    }
  });
})();
