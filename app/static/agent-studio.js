/* Read-only agent expertise and local model diagnostics. No inference or configuration mutations. */
(() => {
    'use strict';
    const element=(tag,text,cls)=>{const e=document.createElement(tag);if(text!==undefined)e.textContent=text;if(cls)e.className=cls;return e;};
    const ar=()=>document.documentElement.lang==='ar';
    const button=element('button','Agent studio','secondary compact');button.type='button';button.id='agent-studio-open';
    document.querySelector('.environment').prepend(button);
    const dialog=element('dialog',undefined,'agent-studio-dialog');dialog.id='agent-studio-dialog';dialog.setAttribute('aria-labelledby','agent-studio-title');
    const header=element('div',undefined,'agent-studio-header');const title=element('h2');title.id='agent-studio-title';
    const close=element('button','×','secondary compact');close.type='button';close.id='agent-studio-close';close.onclick=()=>dialog.close();
    header.append(title,close);const intro=element('p',undefined,'muted');const content=element('div');content.setAttribute('aria-live','polite');
    const refresh=element('button',undefined,'secondary');refresh.type='button';refresh.id='agent-studio-refresh';
    dialog.append(header,intro,content,refresh);document.body.append(dialog);
    let data;
    const labels={Planning:['Planning','التخطيط'],Development:['Development','التطوير'],Quality:['Quality','الجودة']};
    const backgrounds={Planning:'تحليل الفكرة والمجال، وصياغة المتطلبات والتصميم قبل اعتمادك.',Development:'تنفيذ التصميم المعتمد بدقة، وربط الكود بالمتطلبات وإصلاح العيوب.',Quality:'التحقق من نتائج الاختبارات الفعلية، ثم إعداد أدلة مطابقة للبرنامج.'};
    const skillsAr={'product-discovery':'تحليل الفكرة والاحتياج','contract-engineering':'هندسة البيانات والعقود','frontend-design':'تصميم واجهات مميزة','acceptance-quality':'اختبارات القبول والأدلة'};
    function language(){
        button.textContent=ar()?'استوديو الوكلاء':'Agent studio';title.textContent=ar()?'فريقك، بمهارات واضحة':'Your team, with a clear craft';
        close.setAttribute('aria-label',ar()?'إغلاق':'Close');refresh.textContent=ar()?'تحديث حالة الجهاز':'Refresh device status';
        intro.textContent=ar()?'ثلاثة أدوار، وسياق متخصص لكل مهمة. هذه مهارات تُستخدم أثناء العمل؛ أوزان النموذج لا تتغير.':'Three roles, with expertise selected for each task. Skills guide inference; they do not retrain model weights.';
        if(data)render();
    }
    function render(){
        content.replaceChildren();const grid=element('div',undefined,'agent-craft-grid');
        for(const agent of data.expertise.agents){
            const card=element('article',undefined,'agent-craft');card.dataset.agent=agent.name;
            card.append(element('h3',labels[agent.name][ar()?1:0]),element('p',ar()?backgrounds[agent.name]:agent.background));
            const list=element('ul');for(const skill of agent.skills){const li=element('li');li.append(element('span',ar()?skillsAr[skill.id]:skill.title));
                if(skill.source){const link=element('a',ar()?'المصدر':'Source');link.href=skill.source;link.target='_blank';link.rel='noopener noreferrer';li.append(link);}list.append(li);}
            card.append(list);grid.append(card);
        }content.append(grid);
        const runtime=data.runtime,local=element('section',undefined,'local-runtime-card');
        local.append(element('h3',ar()?'الذكاء الاصطناعي على جهازك':'AI on this computer'));
        const state=element('strong',runtime.state==='ready'?(ar()?'النموذج جاهز':'Model ready'):(ar()?'يحتاج تجهيزًا':'Setup needed'),'runtime-state');state.dataset.state=runtime.state;local.append(state);
        local.append(element('p',runtime.model||data.allowance.model));
        if(runtime.state==='ready'){
            local.append(element('p',`${runtime.parameter_size} · ${runtime.quantization} · ${runtime.size_gb} GB`));
            local.append(element('p',runtime.model_loaded?(ar()?'النموذج محمّل في الذاكرة':'Model is loaded in memory'):(ar()?'يُحمّل عند أول طلب معتمد':'Loads on the next authorized request')));
            if(runtime.gpu_fraction!==undefined)local.append(element('p',ar()?`${Math.round(runtime.gpu_fraction*100)}% من أوزان النموذج في GPU · سياق ${runtime.loaded_context||'—'}`:`${Math.round(runtime.gpu_fraction*100)}% of model weights in GPU · ${runtime.loaded_context||'—'} context`));
            local.append(element('p',ar()?`تفكير التخطيط والمراجعة: ${runtime.reasoning_enabled?'مفعّل بحدود':'متوقف'} · خيوط CPU المهيأة: ${runtime.configured_cpu_threads||'تلقائي'}`:`Planning/review reasoning: ${runtime.reasoning_enabled?'bounded, enabled':'off'} · configured CPU threads: ${runtime.configured_cpu_threads||'auto'}`));
        }else local.append(element('p',runtime.message));
        local.append(element('p',ar()?`${data.allowance.live_attempts_remaining} محاولة متبقية · فحص الحالة لا يستهلك استدعاء ذكاء اصطناعي.`:`${data.allowance.live_attempts_remaining} attempts remaining · Status checks make no AI generation request.`));
        content.append(local);
        const release=element('details',undefined,'release-next');release.append(element('summary',ar()?'مسار النشر العام لاحقًا':'Path to a public website'));
        release.append(element('p',ar()?'التشغيل الحالي محلي. النشر العام يحتاج مصادقة وعزل تشغيل ونطاقَي HTTPS منفصلين واختبارات بيئة الاستضافة.':'The current workspace runs locally. Public release needs authenticated access, a separate execution boundary, separate HTTPS preview/controller origins and hosted verification.'));
        content.append(release);
    }
    async function load(){refresh.disabled=true;content.setAttribute('aria-busy','true');
        try{const response=await fetch('/api/studio');if(!response.ok)throw Error();data=await response.json();render();}
        catch{content.replaceChildren(element('p',ar()?'تعذر تحميل الحالة. تأكد أن الخادم يعمل ثم أعد المحاولة.':'Could not load studio status. Check the server and try again.'));}
        finally{refresh.disabled=false;content.removeAttribute('aria-busy');}
    }
    button.onclick=()=>{language();dialog.showModal();load();};refresh.onclick=load;
    let lastLanguage=document.documentElement.lang;
    new MutationObserver(()=>{const next=document.documentElement.lang;if(next!==lastLanguage){lastLanguage=next;language();}}).observe(document.documentElement,{attributes:true,attributeFilter:['lang']});language();
})();
