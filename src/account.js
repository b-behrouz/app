function HamghadamAccountIcon() {
  return C.createElement('svg', {
    width: 24, height: 24, viewBox: '0 0 24 24', fill: 'none',
    stroke: 'currentColor', strokeWidth: 1.75, strokeLinecap: 'round',
    strokeLinejoin: 'round', 'aria-hidden': true, focusable: false
  },
  C.createElement('circle', {cx: 12, cy: 7, r: 3.5}),
  C.createElement('path', {d: 'M4 21v-2a5 5 0 0 1 5-5h6a5 5 0 0 1 5 5v2'}));
}

const HamghadamAccountCategories = [
  ['nurse', 'پرستار'], ['pharmacy', 'داروخانه'],
  ['hospital', 'بیمارستان'], ['service_center', 'مرکز خدماتی']
];
const HamghadamAccountUnavailable = 'سرویس حساب در دسترس نیست.';
const HamghadamAccountNetworkError = 'ارتباط با سرویس حساب برقرار نشد. دوباره تلاش کنید.';

async function HamghadamAccountRequest(operation, data, signal) {
  if (location.protocol === 'file:') throw new Error(HamghadamAccountUnavailable);
  const timeout = setTimeout(() => signal.abort(), 12000);
  try {
    const options = { credentials: 'same-origin', cache: 'no-store', signal: signal.signal,
      redirect: 'error', headers: { Accept: 'application/json' } };
    if (data !== undefined) {
      options.method = 'POST';
      options.headers['Content-Type'] = 'application/json';
      options.body = JSON.stringify(data);
    }
    let response;
    try {
      response = await fetch('/api/auth/' + operation, options);
    } catch {
      throw new Error(HamghadamAccountNetworkError);
    }
    if (!response.headers.get('Content-Type')?.includes('application/json')) {
      throw new Error(HamghadamAccountUnavailable);
    }
    let payload;
    try {
      payload = await response.json();
    } catch {
      throw new Error(HamghadamAccountNetworkError);
    }
    if (!payload || typeof payload !== 'object' || Array.isArray(payload)) {
      throw new Error(HamghadamAccountNetworkError);
    }
    return { status: response.status, ok: response.ok, data: payload,
      expiresAt: Number(response.headers.get('X-Session-Expires')) * 1000 };
  } finally {
    clearTimeout(timeout);
  }
}

function HamghadamAccountPage() {
  const h = C.createElement;
  const offline = location.protocol === 'file:';
  const [phase, setPhase] = C.useState(offline ? 'guest' : 'checking');
  const [mode, setMode] = C.useState('login');
  const [account, setAccount] = C.useState(null);
  const [expiresAt, setExpiresAt] = C.useState(0);
  const [busy, setBusy] = C.useState(false);
  const [visible, setVisible] = C.useState(false);
  const [message, setMessage] = C.useState('');
  const [errors, setErrors] = C.useState({});
  const [values, setValues] = C.useState({name: '', phone: '', category: '', password: ''});
  const form = C.useRef(null);
  const heading = C.useRef(null);
  const request = C.useRef(null);
  const registering = mode === 'register';

  function clearAccount(expired = false) {
    setAccount(null);
    setExpiresAt(0);
    setPhase('guest');
    setMode('login');
    setVisible(false);
    setErrors({});
    setValues({name: '', phone: '', category: '', password: ''});
    setMessage(expired ? 'نشست به پایان رسید. دوباره وارد شوید.' : '');
  }

  async function perform(operation, data) {
    if (request.current) return;
    const controller = new AbortController();
    request.current = controller;
    setMessage('');
    setErrors({});
    setBusy(true);
    if (operation === 'me') setPhase('checking');
    try {
      const result = await HamghadamAccountRequest(operation, data, controller);
      if (request.current !== controller) return;
      if (operation === 'me' && result.status === 401) {
        clearAccount();
      } else if (!result.ok) {
        setErrors(result.data.fields || {});
        setMessage(result.data.message || HamghadamAccountNetworkError);
        if (operation === 'me') setPhase('unavailable');
      } else if (operation === 'logout') {
        clearAccount();
      } else {
        setAccount(result.data);
        setExpiresAt(result.expiresAt);
        setValues({name: '', phone: '', category: '', password: ''});
        setVisible(false);
        setPhase('account');
      }
    } catch (error) {
      if (request.current === controller) {
        setMessage(error.message || HamghadamAccountNetworkError);
        if (operation === 'me') setPhase('unavailable');
      }
    } finally {
      if (request.current === controller) {
        request.current = null;
        setBusy(false);
      }
    }
  }

  C.useEffect(() => {
    if (!offline) perform('me');
    return () => {
      const controller = request.current;
      request.current = null;
      controller?.abort();
    };
  }, [offline]);
  C.useEffect(() => {
    if (phase !== 'account' || !expiresAt) return;
    const expire = () => {
      if (Date.now() < expiresAt) return;
      request.current?.abort();
      request.current = null;
      setBusy(false);
      clearAccount(true);
    };
    const timer = setTimeout(expire, Math.max(0, expiresAt - Date.now()));
    window.addEventListener('focus', expire);
    return () => {
      clearTimeout(timer);
      window.removeEventListener('focus', expire);
    };
  }, [phase, expiresAt]);
  C.useEffect(() => {
    if (Object.keys(errors).length) form.current?.querySelector('[aria-invalid="true"]')?.focus();
  }, [errors]);
  C.useEffect(() => {
    if (phase === 'account') heading.current?.focus();
  }, [phase]);

  function change(field) {
    return event => {
      setValues(previous => ({...previous, [field]: event.target.value}));
      if (errors[field]) setErrors(previous => ({...previous, [field]: undefined}));
    };
  }
  function switchMode() {
    setMode(registering ? 'login' : 'register');
    setValues(previous => ({...previous, password: ''}));
    setErrors({});
    setMessage('');
    setVisible(false);
  }
  function submit(event) {
    event.preventDefault();
    const phone = HamghadamNormalizePhone(values.phone);
    perform(mode, registering ? {...values, phone} : {phone, password: values.password});
  }
  function field(key, label, props) {
    const id = 'account-' + key;
    const control = { id, name: key, required: true, value: values[key], onChange: change(key),
      'aria-invalid': Boolean(errors[key]), 'aria-describedby': errors[key] ? id+'-error' : undefined, ...props };
    const input = key === 'category' ? h('select', control,
      h('option', {value: '', disabled: true}, 'انتخاب دسته‌بندی'),
      ...HamghadamAccountCategories.map(([value, text]) => h('option', {key: value, value}, text))
    ) : h(cb, control);
    return h('div', {className: 'account-field'},
      h('label', {htmlFor: id}, label),
      key === 'password' ? h('div', {className: 'account-password-row'}, input,
        h(Um, {type: 'button', variant: 'outline', onClick: () => setVisible(!visible),
          'aria-controls': id, 'aria-pressed': visible}, visible ? 'پنهان‌کردن رمز' : 'نمایش رمز')) : input,
      errors[key] && h('p', {id: id+'-error', className: 'account-field-error'}, errors[key]));
  }

  let content;
  if (phase === 'checking') {
    content = h('p', {role: 'status'}, 'در حال بررسی نشست…');
  } else if (phase === 'unavailable') {
    content = h(Um, {type: 'button', disabled: busy, onClick: () => perform('me')}, 'تلاش دوباره');
  } else if (phase === 'account') {
    const category = HamghadamAccountCategories.find(([key]) => key === account.category)?.[1];
    const items = [['نام', account.name], ['شماره تماس', h('bdi', {dir: 'ltr'}, account.phone)], ['دسته‌بندی', category]];
    content = h(C.Fragment, null,
      h('dl', {className: 'account-details'}, ...items.map(([label, value]) =>
        h('div', {key: label}, h('dt', null, label), h('dd', null, value)))),
      h(Um, {type: 'button', variant: 'outline', disabled: busy, onClick: () => perform('logout', {})},
        busy ? 'در حال خروج…' : 'خروج از حساب'));
  } else {
    content = h('form', {onSubmit: submit, ref: form, noValidate: true, 'data-matomo-ignore': true,
      className: 'account-form matomo_ignore'},
      h('h2', null, registering ? 'ثبت‌نام' : 'ورود'),
      registering && field('name', 'نام', {type: 'text', autoComplete: 'name'}),
      field('phone', 'شماره تماس', {type: 'tel', autoComplete: 'username', dir: 'ltr'}),
      registering && field('category', 'دسته‌بندی', {}),
      field('password', 'رمز عبور', {type: visible ? 'text' : 'password',
        autoComplete: registering ? 'new-password' : 'current-password'}),
      h(Um, {type: 'submit', disabled: busy}, busy ? 'در حال ارسال…' : registering ? 'ثبت‌نام' : 'ورود'),
      h('button', {type: 'button', className: 'account-switch', onClick: switchMode, disabled: busy},
        registering ? 'حساب داری؟ ورود' : 'حساب نداری؟ ثبت‌نام'));
  }
  return h(C.Fragment, null,
    h(Gm, {title: 'پروفایل', back: false, brand: false}),
    h('main', {className: 'page-main account-page', dir: 'rtl', 'data-matomo-ignore': true},
      h('section', {className: 'account-card', 'aria-label': 'حساب کاربری',
        ref: heading, tabIndex: -1, 'aria-busy': busy},
        message && h('p', {role: 'alert', className: 'account-error'}, message),
        content)));
}
