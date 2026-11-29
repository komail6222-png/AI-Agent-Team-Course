/* Presentation preferences only; no workflow requests, source edits or inference. */
(() => {
    'use strict';
    const root=document.documentElement,key='ai-agent-team-workspace-theme-v1';
    let theme='light';
    try{const saved=localStorage.getItem(key);if(['light','dark'].includes(saved))theme=saved;}catch{/* Session-only preference. */}
    const button=document.createElement('button');button.type='button';button.id='theme-toggle';button.className='secondary compact';
    document.querySelector('.environment').append(button);
    function render(){
        root.dataset.theme=theme;button.setAttribute('aria-pressed',String(theme==='dark'));
        const ar=root.lang==='ar',label=theme==='dark'?(ar?'☀ فاتح':'☀ Light'):(ar?'☾ داكن':'☾ Dark');
        if(button.textContent!==label)button.textContent=label;
        button.setAttribute('aria-label',ar?'تبديل مظهر مساحة العمل':'Toggle workspace colour theme');
    }
    button.onclick=()=>{theme=theme==='dark'?'light':'dark';try{localStorage.setItem(key,theme);}catch{/* Session-only preference. */}render();};
    let lastLanguage=root.lang;
    new MutationObserver(()=>{if(root.lang!==lastLanguage){lastLanguage=root.lang;render();}}).observe(root,{attributes:true,attributeFilter:['lang']});render();
    const sample=document.createElement('button');sample.id='custom-sample';sample.type='button';sample.className='secondary';
    sample.textContent='Try RatioLab · idea-to-code';document.querySelector('#mode-explanation').after(sample);
    sample.onclick=async()=>{
        try{
            if(runtimeProvider==='mock')throw Error('Select local AI to use the idea-to-code profile.');
            const value=(await api('/api/samples')).find(item=>item.web_profile==='custom');
            if(!value)throw Error('Restart the workspace to load the custom web sample.');
            $('idea').value=value.idea;$('kind').value='web';profile.value='custom';delete $('idea-form').dataset.requestKey;
            $('idea').dispatchEvent(new Event('input',{bubbles:true}));ideaHelp();$('idea').focus();
        }catch(e){error(e.message);}
    };
})();
