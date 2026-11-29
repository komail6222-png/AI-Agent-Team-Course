/* Reviewed experience-v1 composition. Text-only model content; real existing operations. */
(() => {
    'use strict';
    const originalHome=home, originalCollection=collection, originalEditor=openEditor;
    const copy=e=>spec.experience?.entities.find(item=>item.key===e.key);
    const link=(text,key,cls)=>{const a=node('a',text,cls);a.href='#'+key;return a;};
    function prepare(){
        const x=spec.experience;
        document.body.dataset.experience=x.mode;
        document.querySelector('aside .eyebrow').textContent=x.audience;
        document.querySelector('nav a[href="#home"]').textContent=x.home_label;
        $('editor').setAttribute('aria-labelledby','editor-title');
        $('breadcrumb').textContent=current==='home'?x.home_label:entity(current).label;
    }
    function missing(e){return e.fields.filter(f=>f.required&&f.type==='reference'&&!records[f.reference].length);}
    function dependencyHelp(parent,e){
        const required=[...new Set(missing(e).map(field=>field.reference))];
        if(!required.length)return;
        const box=node('div',undefined,'dependency-help');box.setAttribute('role','status');
        box.append(node('strong','Start with the related information'),node('p','This form needs an existing item from: '+required.map(key=>entity(key).label).join(', ')+'.'));
        required.forEach(key=>box.append(link('Open '+entity(key).label,key,'button secondary')));parent.append(box);
    }
    home=function(page){
        if(!spec.experience){originalHome(page);return;}
        prepare();const x=spec.experience,e=entity(x.primary_entity);
        const hero=node('div',undefined,'hero experience-hero'),intro=node('div',undefined,'experience-intro');
        intro.append(node('span',x.audience,'eyebrow'),node('h1',spec.home_title),node('p',spec.tagline));
        const cta=x.primary_action==='create'?button(x.primary_label,()=>openEditor(e),'primary-action'):link(x.primary_label,e.key,'button primary-action');
        cta.id='experience-primary';intro.append(cta);
        const focus=node('div',undefined,'experience-focus');focus.append(node('span','A place to start','eyebrow'),node('h2',e.label),node('p',x.primary_goal),link('Explore '+e.label+' →',e.key));
        hero.append(intro,focus);page.append(hero);
        if(x.show_counts){const stats=node('div',undefined,'stats');for(const item of spec.entities){const stat=link('',item.key,'stat');stat.append(node('small',item.label),node('strong',String(records[item.key].length)));stats.append(stat);}page.append(stats);}
        if(x.sections.length){const sections=node('div',undefined,'experience-sections');for(const section of x.sections){const block=node('article');block.append(node('h2',section.heading),node('p',section.body));sections.append(block);}page.append(sections);}
        const grid=node('div',undefined,'grid experience-pages');
        for(const item of spec.entities){const c=copy(item),panel=node('article',undefined,'panel');panel.append(node('h2',item.label),node('p',item.description),link('Explore '+item.label+' →',item.key,'experience-page-link'));
            const rows=records[item.key].slice(-3).reverse();
            if(x.mode==='catalogue'&&item.key===e.key&&rows.length){const items=node('div',undefined,'recent-records');rows.forEach(row=>items.append(card(item,row)));panel.append(items);}
            else if(!rows.length)panel.append(node('p',c.empty_title,'experience-empty'));
            grid.append(panel);
        }page.append(grid);
    };
    collection=function(page,e){
        originalCollection(page,e);if(!spec.experience)return;prepare();const c=copy(e);
        page.querySelector('.page-title button').textContent=c.create_label;
        page.querySelector('.page-title .eyebrow').textContent=spec.experience.audience;
        if(!records[e.key].length){const empty=page.querySelector('.empty');if(empty){empty.replaceChildren(node('h2',c.empty_title),node('p',c.empty_body),button(c.create_label,()=>openEditor(e)));}}
        dependencyHelp(page,e);
    };
    openEditor=function(e,row){
        if(!spec.experience){originalEditor(e,row);return;}
        if(missing(e).length){error('Add the related information before creating '+copy(e).singular.toLowerCase()+'.');
            if(current!==e.key)location.hash=e.key;return;}
        originalEditor(e,row);const c=copy(e);
        $('editor-title').textContent=row?'Edit '+c.singular:c.create_label;
        $('save').textContent=row?'Save '+c.singular:c.create_label;
        for(const input of $('fields').querySelectorAll('input:not([type=date]),textarea')){
            const field=e.fields.find(f=>f.name===input.name);if(field)input.placeholder=field.label;
        }
    };
})();
