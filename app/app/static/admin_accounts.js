// Окно «Администрирование»: новый логин, роли и сброс пароля. Пункт меню виден только админу; каждый запрос ещё раз проверяет сервер.
(function () {
  if (location.pathname === '/login') return;
  if (localStorage.getItem('primary_analitics_role') !== 'admin') return;
  const $ = (id) => document.getElementById(id);
  const openBtn = $('nav-accounts');
  const form = $('accounts-add-form');
  if (!openBtn || !form || !window.PrimaryAnalitics) return;
  openBtn.classList.remove('d-none');

  const ADD_ROLES = ['manager', 'admin', 'user'];

  function show(id, text) {
    const el = $(id);
    el.textContent = text || '';
    el.classList.toggle('d-none', !text);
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

  function passwordState(item) {
    if (item.reset_pending && !item.has_password) return 'ждёт новый';
    if (item.has_password) return 'задан';
    return 'ещё не задан';
  }

  function render(data) {
    const body = $('accounts-body');
    body.replaceChildren();
    const options = data.role_options || [];
    let rowIndex = 0;
    for (const item of data.items || []) {
      const tr = document.createElement('tr');
      const loginCell = document.createElement('td');
      loginCell.textContent = item.login;
      const rolesCell = document.createElement('td');
      const fieldset = document.createElement('fieldset');
      fieldset.className = 'd-flex flex-wrap gap-2 align-items-center mb-0';
      const legend = document.createElement('legend');
      legend.className = 'visually-hidden';
      legend.textContent = 'Роли ' + item.login;
      fieldset.append(legend);
      const have = new Set(item.roles || []);
      for (const option of options) {
        const wrap = document.createElement('div');
        wrap.className = 'form-check form-check-inline mb-0';
        const input = document.createElement('input');
        input.type = 'checkbox';
        input.className = 'form-check-input';
        input.value = option.role;
        input.checked = have.has(option.role);
        input.id = 'accounts-row-' + rowIndex + '-' + option.role;
        const label = document.createElement('label');
        label.className = 'form-check-label';
        label.htmlFor = input.id;
        label.textContent = option.label;
        wrap.append(input, label);
        fieldset.append(wrap);
      }
      const save = document.createElement('button');
      save.type = 'button';
      save.className = 'btn btn-sm btn-outline-secondary';
      save.textContent = 'Сохранить';
      save.addEventListener('click', () => saveRoles(item.login, checkedRoles(fieldset), save));
      bindExclusive(fieldset);
      fieldset.append(save);
      rolesCell.append(fieldset);
      const stateCell = document.createElement('td');
      stateCell.textContent = passwordState(item);
      const actionCell = document.createElement('td');
      const reset = document.createElement('button');
      reset.type = 'button';
      reset.className = 'btn btn-sm btn-outline-danger';
      reset.textContent = 'Сбросить пароль';
      const canReset = item.has_password || item.reset_pending;
      reset.disabled = !canReset;
      if (!canReset) reset.title = 'Пароль ещё не задан';
      reset.addEventListener('click', () => resetPassword(item.login, reset));
      actionCell.append(reset);
      tr.append(loginCell, rolesCell, stateCell, actionCell);
      body.append(tr);
      rowIndex += 1;
    }
    $('accounts-loading').classList.add('d-none');
    $('accounts-table').classList.toggle('d-none', !(data.items || []).length);
    if (!(data.items || []).length) {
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
      render(await PrimaryAnalitics.apiJson('/admin/accounts'));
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

  async function saveRoles(login, roles, button) {
    show('accounts-error', '');
    show('accounts-status', '');
    if (!roles.length) return show('accounts-error', 'Выберите хотя бы одну роль');
    button.disabled = true;
    try {
      const body = await PrimaryAnalitics.apiJson('/admin/accounts/roles', {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ login: login, roles: roles }),
      });
      if (leaveIfSelf(body)) return;
      show('accounts-status', body.sessions_closed
        ? 'Роли сохранены. Этому человеку нужно войти снова.'
        : 'Роли сохранены.');
      await load();
    } catch (err) {
      show('accounts-error', apiError(err));
    } finally {
      button.disabled = false;
    }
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
    $('accounts-login').value = '';
    for (const role of ADD_ROLES) {
      const input = $('accounts-role-' + role);
      if (input) input.checked = role === 'manager';
    }
    bootstrap.Modal.getOrCreateInstance($('accountsModal')).show();
    load();
  });
  $('accountsModal').addEventListener('shown.bs.modal', () => $('accounts-login').focus());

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
      show('accounts-status', 'Логин добавлен. Пароль человек задаст сам при регистрации.');
      await load();
    } catch (err) {
      show('accounts-error', apiError(err));
    } finally {
      button.disabled = false;
    }
  });
})();
