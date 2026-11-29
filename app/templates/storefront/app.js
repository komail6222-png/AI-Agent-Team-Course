'use strict';
const $ = id => document.getElementById(id);
let state,view='catalogue',pending=false,toastTimer;
const money = cents => new Intl.NumberFormat('en-SA',{style:'currency',currency:'SAR'}).format(cents/100);
function node(tag,text,cls){const n=document.createElement(tag);if(text!==undefined)n.textContent=text;if(cls)n.className=cls;return n;}
function toast(text){clearTimeout(toastTimer);$('toast').textContent=text;$('toast').hidden=false;toastTimer=setTimeout(()=>$('toast').hidden=true,3500);}
async function api(path,data){
    const response=await fetch(path,{method:data?'POST':'GET',body:data?new URLSearchParams(data):undefined,signal:AbortSignal.timeout(30000)});
    const value=await response.json();
    if(!response.ok)throw Error(value.error||value.detail||'The demo request failed. Try again.');
    return value;
}
async function update(path,data,success){
    if(pending)return;
    pending=true;document.body.setAttribute('aria-busy','true');
    $('error').hidden=true;
    try{state=await api(path,data);render();if(success)toast(success);}
    catch(e){$('error').textContent=e.name==='TimeoutError'?'The local backend timed out. Retry or reopen the preview.':e.message;$('error').hidden=false;toast('Could not update the store. Check the error message.');}
    finally{pending=false;document.body.removeAttribute('aria-busy');}
}
function setView(value){view=value;document.querySelectorAll('[data-view]').forEach(b=>{b.classList.toggle('active',b.dataset.view===view);b.setAttribute('aria-current',b.dataset.view===view?'page':'false');});render();}
function render(){
    if(!state)return;
    document.title=state.title+' · Demo store';$('brand').textContent=state.title;$('footer-brand').textContent=state.title;
    $('hero-title').textContent=state.hero_title;$('tagline').textContent=state.tagline;
    $('hero').hidden=view!=='catalogue';$('catalogue').hidden=view==='orders';$('order-section').hidden=view!=='orders';
    $('section-title').textContent=view==='favourites'?'Your favourites':'Discover the collection';
    $('fav-count').textContent=state.favourites.length;$('cart-count').textContent=Object.values(state.cart).reduce((a,b)=>a+b,0);
    const q=$('search').value.trim().toLocaleLowerCase();
    let list=state.products.filter(p=>(view!=='favourites'||state.favourites.includes(p.id))&&(!q||(p.title+' '+p.description+' '+p.genre+' '+p.platform).toLocaleLowerCase().includes(q))&&(!$('genre').value||p.genre===$('genre').value)&&(!$('platform').value||p.platform===$('platform').value));
    if($('sort').value==='price-low')list.sort((a,b)=>a.price_cents-b.price_cents);
    if($('sort').value==='price-high')list.sort((a,b)=>b.price_cents-a.price_cents);
    if($('sort').value==='title')list.sort((a,b)=>a.title.localeCompare(b.title));
    $('result-count').textContent=list.length+' games';$('empty').hidden=!!list.length;
    $('games').replaceChildren(...list.map(card));renderCart();renderOrders();
}
function add(id){const quantity=(state.cart[id]||0)+1;return update('api/cart',{id,quantity},'Game added to cart.');}
function card(product){
    const box=node('article',undefined,'game-card');box.dataset.id=product.id;
    const heart=node('button',state.favourites.includes(product.id)?'♥':'♡','heart');heart.setAttribute('aria-label','Favourite '+product.title);heart.setAttribute('aria-pressed',String(state.favourites.includes(product.id)));heart.onclick=()=>update('api/favourite',{id:product.id});
    const cover=node('button',undefined,'cover-button');cover.setAttribute('aria-label','View '+product.title);cover.onclick=()=>details(product.id);
    const image=node('img');image.src=product.image;image.alt=product.title+' original demo artwork';image.loading='lazy';cover.append(image,node('span',product.platform,'platform-badge'));
    const info=node('div',undefined,'game-info');const title=node('button',product.title,'title-button');title.onclick=()=>details(product.id);
    const bottom=node('div',undefined,'game-bottom');const button=node('button',product.stock?'Add to cart +':'Out of stock','add-button');button.disabled=!product.stock;button.onclick=()=>add(product.id);
    bottom.append(node('strong',money(product.price_cents),'price'),button);info.append(node('span',product.genre,'genre'),title,node('p',product.description,'game-description'),bottom,node('div',product.stock?product.stock+' available in this demo':'Currently unavailable','stock'));box.append(heart,cover,info);return box;
}
function details(id){
    const p=state.products.find(p=>p.id===id);$('detail-image').src=p.image;$('detail-image').alt=p.title;
    $('detail-title').textContent=p.title;$('detail-platform').textContent=p.platform+' · '+p.genre;
    $('detail-description').textContent=p.description;$('detail-meta').textContent=p.stock+' units available · Original demo game';$('detail-price').textContent=money(p.price_cents);
    $('detail-add').disabled=!p.stock;$('detail-add').onclick=()=>add(id);$('details').showModal();
}
function renderCart(){
    $('cart-items').replaceChildren();
    for(const [id,qty] of Object.entries(state.cart)){
        const p=state.products.find(p=>p.id===id);const row=node('div',undefined,'cart-line');row.dataset.id=id;
        const image=node('img');image.src=p.image;image.alt='';const info=node('div',undefined,'line-info');info.append(node('h3',p.title),node('span',money(p.price_cents),'price'));
        const quantity=node('div',undefined,'quantity');
        const minus=node('button','−');minus.setAttribute('aria-label','Decrease '+p.title);minus.onclick=()=>update('api/cart',{id,quantity:qty-1});
        const plus=node('button','+');plus.setAttribute('aria-label','Increase '+p.title);plus.disabled=qty>=Math.min(10,p.stock);plus.onclick=()=>update('api/cart',{id,quantity:qty+1});quantity.append(minus,node('span',String(qty)),plus);
        const remove=node('button','Remove','remove');remove.onclick=()=>update('api/cart',{id,quantity:0});row.append(image,info,quantity,remove);$('cart-items').append(row);
    }
    if(!Object.keys(state.cart).length)$('cart-items').append(node('p','Your cart is empty. Find your next adventure in Discover.','muted'));
    $('cart-total').textContent=money(state.total_cents);$('checkout-button').disabled=!Object.keys(state.cart).length;
}
function renderOrders(){
    $('orders').replaceChildren();
    for(const order of state.orders.slice().reverse()){
        const card=node('article',undefined,'order');const heading=node('div',undefined,'order-heading');heading.append(node('h3','Demo order #'+order.id),node('strong',money(order.total_cents),'price'));
        const lines=node('ul');order.lines.forEach(line=>lines.append(node('li',line.quantity+' × '+line.title)));
        card.append(heading,node('p',order.customer+' · '+new Date(order.created_at).toLocaleString()),lines,node('span',order.payment,'pill'));$('orders').append(card);
    }
    if(!state.orders.length)$('orders').append(node('p','No demo orders yet. Add games to your cart to try checkout.','empty'));
}
async function start(){
    $('loading').hidden=false;$('retry').hidden=true;$('error').hidden=true;
    try{
        state=await api('api/state');
        for(const [id,field] of [['genre','genre'],['platform','platform']]){
            $(id).replaceChildren(node('option','All '+(id==='genre'?'genres':'platforms')));$(id).firstChild.value='';
            [...new Set(state.products.map(p=>p[field]))].sort().forEach(value=>{const option=node('option',value);option.value=value;$(id).append(option);});
        }
        render();
    }catch(e){$('error').textContent='Cannot load the local store. '+e.message;$('error').hidden=false;$('retry').hidden=false;}
    finally{$('loading').hidden=true;}
}
document.querySelectorAll('[data-view]').forEach(b=>b.onclick=()=>setView(b.dataset.view));
for(const id of ['search','genre','platform','sort'])$(id).addEventListener(id==='search'?'input':'change',render);
$('reset').onclick=()=>{for(const id of ['search','genre','platform'])$(id).value='';$('sort').value='featured';render();};
$('cart-open').onclick=()=>{if(state){renderCart();$('cart-dialog').showModal();}};
$('cart-close').onclick=()=>$('cart-dialog').close();$('details-close').onclick=()=>$('details').close();
$('checkout').onsubmit=async event=>{event.preventDefault();const before=state.orders.length;await update('api/checkout',{customer:$('customer').value},'Demo order confirmed. No payment taken.');if(state.orders.length>before){$('cart-dialog').close();$('customer').value='';setView('orders');$('order-section').scrollIntoView({block:'start'});}};
$('retry').onclick=start;
start();
