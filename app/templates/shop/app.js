'use strict';
const $ = id => document.getElementById(id);
const WORDS = {
  en: {skip:'Skip to products',shop:'Shop',favourites:'Favourites',orders:'Orders',cart:'Cart',banner:'Demo store · local backend · no real payments',
       new:'New collection',browse:'Browse products',all:'All products',yourFavourites:'Your favourites',search:'Search',searchPlaceholder:'Search products…',
       category:'Category',allCategories:'All categories',any:'Any',sort:'Sort',featured:'Featured',priceLow:'Price: low to high',priceHigh:'Price: high to low',
       name:'Name: A–Z',reset:'Reset',loading:'Loading the store…',retry:'Retry',emptyTitle:'No products found',emptyBody:'Try another search or reset the filters.',
       orderHistory:'Order history',noPayment:'No payment taken',footer:'Demo prototype with original illustrations. No real payment, accounts or delivery.',
       add:'Add to cart',total:'Total',customer:'Fictional customer name',checkoutNote:'Demo order only. Do not enter payment details.',confirm:'Confirm demo order',
       products:n=>n+(n===1?' product':' products'),inStock:n=>n>0?n+' in stock':'Out of stock',choose:l=>'Choose a '+l.toLowerCase()+' first',
       added:'Added to cart',fav:'♡ Favourite',unfav:'♥ Saved',emptyCart:'Your cart is empty. Add something you like.',remove:'Remove',
       noOrders:'No demo orders yet.',order:'Order',placed:'Demo order confirmed — no payment taken',timeout:'The local store timed out. Retry.',
       failed:'Could not update the store.',details:'View details',soldOut:'Sold out',qty:'Quantity'},
  ar: {skip:'انتقل إلى المنتجات',shop:'المتجر',favourites:'المفضلة',orders:'الطلبات',cart:'السلة',banner:'متجر تجريبي · خادم محلي · بدون دفع حقيقي',
       new:'تشكيلة جديدة',browse:'تصفح المنتجات',all:'كل المنتجات',yourFavourites:'مفضلتك',search:'بحث',searchPlaceholder:'ابحث عن منتج…',
       category:'الفئة',allCategories:'كل الفئات',any:'الكل',sort:'الترتيب',featured:'المميز',priceLow:'السعر: من الأقل',priceHigh:'السعر: من الأعلى',
       name:'الاسم: أ–ي',reset:'إعادة ضبط',loading:'جارٍ تحميل المتجر…',retry:'إعادة المحاولة',emptyTitle:'لا توجد منتجات',emptyBody:'جرّب بحثًا آخر أو أعد ضبط التصفية.',
       orderHistory:'سجل الطلبات',noPayment:'بدون دفع',footer:'نموذج تجريبي برسومات أصلية. لا يوجد دفع حقيقي أو حسابات أو توصيل.',
       add:'أضف إلى السلة',total:'الإجمالي',customer:'اسم وهمي للطلب',checkoutNote:'طلب تجريبي فقط. لا تكتب أي بيانات دفع.',confirm:'تأكيد الطلب التجريبي',
       products:n=>n+' منتج',inStock:n=>n>0?'المتوفر: '+n:'نفدت الكمية',choose:l=>'اختر '+l+' أولًا',
       added:'تمت الإضافة إلى السلة',fav:'♡ أضف للمفضلة',unfav:'♥ في المفضلة',emptyCart:'السلة فارغة. أضف شيئًا يعجبك.',remove:'حذف',
       noOrders:'لا توجد طلبات تجريبية بعد.',order:'طلب',placed:'تم تأكيد الطلب التجريبي — بدون دفع',timeout:'انتهت مهلة المتجر المحلي. أعد المحاولة.',
       failed:'تعذر تحديث المتجر.',details:'عرض التفاصيل',soldOut:'نفدت',qty:'الكمية'}
};
let state, view = 'catalogue', pending = false, toastTimer, current = null, chosen = '', lang = 'en';
const t = key => (WORDS[lang] || WORDS.en)[key];
const money = cents => new Intl.NumberFormat(lang === 'ar' ? 'ar-SA' : 'en-SA', {style: 'currency', currency: 'SAR'}).format(cents / 100);
function node(tag, text, cls) { const n = document.createElement(tag); if (text !== undefined) n.textContent = text; if (cls) n.className = cls; return n; }
function toast(text) { clearTimeout(toastTimer); $('toast').textContent = text; $('toast').hidden = false; toastTimer = setTimeout(() => { $('toast').hidden = true; }, 3200); }
async function api(path, data) {
  const response = await fetch(path, {method: data ? 'POST' : 'GET', body: data ? new URLSearchParams(data) : undefined, signal: AbortSignal.timeout(30000)});
  const value = await response.json();
  if (!response.ok) throw Error(value.error || value.detail || t('failed'));
  return value;
}
async function update(path, data, success) {
  if (pending) return false;
  pending = true; document.body.setAttribute('aria-busy', 'true'); $('error').hidden = true;
  try { state = await api(path, data); render(); if (success) toast(success); return true; }
  catch (e) { const text = e.name === 'TimeoutError' ? t('timeout') : e.message; toast(text); if (current) $('detail-hint').textContent = text; return false; }
  finally { pending = false; document.body.removeAttribute('aria-busy'); }
}
function applyLanguage() {
  lang = state.language === 'ar' ? 'ar' : 'en';
  document.documentElement.lang = lang;
  document.documentElement.dir = lang === 'ar' ? 'rtl' : 'ltr';
  document.querySelectorAll('[data-i18n]').forEach(el => { const value = t(el.dataset.i18n); if (typeof value === 'string') el.textContent = value; });
  $('search').placeholder = t('searchPlaceholder');
  $('variant-filter-label').textContent = state.variant_label;
  const keep = {category: $('category').value, variant: $('variant').value, sort: $('sort').value || 'featured'};
  $('category').replaceChildren(new Option(t('allCategories'), ''), ...state.categories.map(c => new Option(c, c)));
  const variants = [...new Set(state.products.flatMap(p => p.variants))];
  $('variant').replaceChildren(new Option(state.variant_label + ': ' + t('any'), ''), ...variants.map(v => new Option(v, v)));
  $('variant').parentElement.hidden = !variants.length;
  $('sort').replaceChildren(...[['featured', t('featured')], ['price-low', t('priceLow')], ['price-high', t('priceHigh')], ['title', t('name')]].map(([v, l]) => new Option(l, v)));
  $('category').value = keep.category; $('variant').value = keep.variant; $('sort').value = keep.sort;
}
function setView(value) {
  view = value;
  document.querySelectorAll('[data-view]').forEach(b => { b.classList.toggle('active', b.dataset.view === view); b.setAttribute('aria-current', b.dataset.view === view ? 'page' : 'false'); });
  render();
}
function visible() {
  const q = $('search').value.trim().toLocaleLowerCase(), cat = $('category').value, size = $('variant').value;
  const list = state.products.filter(p => (view !== 'favourites' || state.favourites.includes(p.id))
    && (!q || (p.title + ' ' + p.description + ' ' + p.category).toLocaleLowerCase().includes(q))
    && (!cat || p.category === cat) && (!size || p.variants.includes(size)));
  const sort = $('sort').value;
  if (sort === 'price-low') list.sort((a, b) => a.price_cents - b.price_cents);
  if (sort === 'price-high') list.sort((a, b) => b.price_cents - a.price_cents);
  if (sort === 'title') list.sort((a, b) => a.title.localeCompare(b.title, lang));
  return list;
}
function render() {
  if (!state) return;
  document.title = state.title; $('brand').textContent = state.title; $('footer-brand').textContent = state.title;
  $('hero-title').textContent = state.hero_title; $('tagline').textContent = state.tagline;
  $('hero').hidden = view !== 'catalogue'; $('catalogue').hidden = view === 'orders'; $('order-section').hidden = view !== 'orders';
  $('section-title').textContent = view === 'favourites' ? t('yourFavourites') : t('all');
  $('fav-count').textContent = state.favourites.length;
  $('cart-count').textContent = state.cart.reduce((sum, line) => sum + line.quantity, 0);
  const chips = [['', t('all')], ...state.categories.map(c => [c, c])].map(([value, label]) => {
    const chip = node('button', label, 'chip' + ($('category').value === value ? ' active' : '')); chip.type = 'button';
    chip.setAttribute('aria-pressed', String($('category').value === value));
    chip.onclick = () => { $('category').value = value; render(); }; return chip;
  });
  $('category-chips').replaceChildren(...chips);
  const list = visible();
  $('result-count').textContent = t('products')(list.length); $('empty').hidden = !!list.length;
  $('products').replaceChildren(...list.map(card));
  renderCart(); renderOrders();
  if (current) openDetails(current.id, true);
}
function card(product) {
  const item = node('article', undefined, 'product');
  const open = node('button', undefined, 'product-open'); open.type = 'button'; open.setAttribute('aria-label', t('details') + ': ' + product.title);
  const img = node('img'); img.src = product.image; img.alt = product.title; img.loading = 'lazy'; img.width = 300; img.height = 360;
  open.append(img); open.onclick = () => openDetails(product.id);
  const fav = node('button', state.favourites.includes(product.id) ? '♥' : '♡', 'fav'); fav.type = 'button';
  fav.setAttribute('aria-label', (state.favourites.includes(product.id) ? t('unfav') : t('fav')) + ': ' + product.title);
  fav.setAttribute('aria-pressed', String(state.favourites.includes(product.id)));
  fav.onclick = () => update('api/favourite', {id: product.id});
  const body = node('div', undefined, 'product-body');
  body.append(node('span', product.category, 'eyebrow'), node('h3', product.title));
  if (product.variants.length) body.append(node('p', product.variants.join(' · '), 'sizes'));
  const row = node('div', undefined, 'product-row');
  row.append(node('strong', money(product.price_cents), 'price'), node('span', product.stock > 0 ? '' : t('soldOut'), 'sold'));
  body.append(row);
  item.append(open, fav, body);
  if (product.stock <= 0) item.classList.add('out');
  return item;
}
function openDetails(id, refresh) {
  const product = state.products.find(p => p.id === id); if (!product) return;
  if (!refresh || !current || current.id !== id) chosen = product.variants.length === 1 ? product.variants[0] : '';
  current = product;
  $('detail-image').src = product.image; $('detail-image').alt = product.title;
  $('detail-category').textContent = product.category; $('detail-title').textContent = product.title;
  $('detail-description').textContent = product.description; $('detail-price').textContent = money(product.price_cents);
  $('detail-stock').textContent = t('inStock')(product.stock);
  $('detail-variants').hidden = !product.variants.length; $('detail-variant-label').textContent = state.variant_label;
  $('variant-options').replaceChildren(...product.variants.map(v => {
    const b = node('button', v, 'variant' + (chosen === v ? ' active' : '')); b.type = 'button'; b.setAttribute('aria-pressed', String(chosen === v));
    b.onclick = () => { chosen = v; $('detail-hint').textContent = ''; openDetails(id, true); }; return b;
  }));
  $('detail-fav').textContent = state.favourites.includes(id) ? t('unfav') : t('fav');
  $('detail-add').disabled = product.stock <= 0;
  if (!refresh) $('detail-hint').textContent = '';
  if (!$('details').open) $('details').showModal();
}
async function addCurrent() {
  if (!current) return;
  if (current.variants.length && !chosen) { $('detail-hint').textContent = t('choose')(state.variant_label); return; }
  const line = state.cart.find(l => l.id === current.id && l.variant === chosen);
  if (await update('api/cart', {id: current.id, variant: chosen, quantity: (line ? line.quantity : 0) + 1}, t('added'))) $('detail-hint').textContent = t('added');
}
function renderCart() {
  const items = state.cart.map(line => {
    const product = state.products.find(p => p.id === line.id);
    const row = node('div', undefined, 'cart-line');
    const img = node('img'); img.src = product.image; img.alt = ''; img.width = 64; img.height = 76;
    const info = node('div'); info.append(node('strong', line.title), node('span', (line.variant ? state.variant_label + ': ' + line.variant + ' · ' : '') + money(line.unit_price_cents), 'muted'));
    const qty = node('div', undefined, 'qty');
    const set = n => update('api/cart', {id: line.id, variant: line.variant, quantity: n});
    const minus = node('button', '−'); minus.type = 'button'; minus.setAttribute('aria-label', t('qty') + ' −'); minus.onclick = () => set(line.quantity - 1);
    const plus = node('button', '+'); plus.type = 'button'; plus.setAttribute('aria-label', t('qty') + ' +'); plus.onclick = () => set(line.quantity + 1);
    qty.append(minus, node('span', String(line.quantity)), plus);
    const remove = node('button', t('remove'), 'link'); remove.type = 'button'; remove.onclick = () => set(0);
    row.append(img, info, qty, node('strong', money(line.line_total_cents)), remove);
    return row;
  });
  $('cart-items').replaceChildren(...(items.length ? items : [node('p', t('emptyCart'), 'muted')]));
  $('cart-total').textContent = money(state.total_cents);
  $('checkout-button').disabled = !state.cart.length;
}
function renderOrders() {
  const orders = [...state.orders].reverse().map(order => {
    const box = node('article', undefined, 'order');
    box.append(node('h3', t('order') + ' #' + order.id + ' · ' + order.customer),
      node('p', order.lines.map(l => l.quantity + ' × ' + l.title + (l.variant ? ' (' + l.variant + ')' : '')).join(lang === 'ar' ? '، ' : ', ')),
      node('strong', money(order.total_cents)), node('span', t('noPayment'), 'pill'));
    return box;
  });
  $('orders').replaceChildren(...(orders.length ? orders : [node('p', t('noOrders'), 'muted')]));
}
function hero() {
  $('hero-gallery').replaceChildren(...state.products.slice(0, 3).map(p => { const img = node('img'); img.src = p.image; img.alt = ''; return img; }));
}
async function start() {
  $('loading').hidden = false; $('retry').hidden = true; $('error').hidden = true;
  try { state = await api('api/state'); applyLanguage(); hero(); render(); }
  catch (e) { $('error').textContent = e.name === 'TimeoutError' ? t('timeout') : e.message; $('error').hidden = false; $('retry').hidden = false; }
  finally { $('loading').hidden = true; }
}
document.querySelectorAll('[data-view]').forEach(b => { b.onclick = () => setView(b.dataset.view); });
$('home-link').onclick = e => { e.preventDefault(); setView('catalogue'); };
['search', 'category', 'variant', 'sort'].forEach(id => $(id).addEventListener('input', render));
$('reset').onclick = () => { $('search').value = ''; $('category').value = ''; $('variant').value = ''; $('sort').value = 'featured'; render(); };
$('retry').onclick = start;
$('details-close').onclick = () => $('details').close();
$('details').addEventListener('close', () => { current = null; });
$('detail-add').onclick = addCurrent;
$('detail-fav').onclick = () => current && update('api/favourite', {id: current.id});
$('cart-open').onclick = () => $('cart-dialog').showModal();
$('cart-close').onclick = () => $('cart-dialog').close();
$('checkout').onsubmit = async e => {
  e.preventDefault();
  if (await update('api/checkout', {customer: $('customer').value}, t('placed'))) { $('customer').value = ''; $('cart-dialog').close(); setView('orders'); }
};
start();
