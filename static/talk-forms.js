(() => {
  const main = document.querySelector('.talk');
  const pick = main.querySelector('.t-picker');
  const element = (tag, text, cls) => {
    const el = document.createElement(tag);
    if (text) el.textContent = text;
    if (cls) el.className = cls;
    return el;
  };
  function button(label, fn) {
    const node = element('button', label, 'mini-btn');
    node.type = 'button';
    node.addEventListener('click', fn);
    return node;
  }
  let dirty = false;
  if (pick) {
    let target, generation = 0;
    const results = pick.querySelector('[data-results]');
    const form = pick.querySelector('form');
    async function search(page=1) {
      const seq = ++generation;
      const query = new URLSearchParams(new FormData(form));
      query.set('page',page); query.set('limit',10);
      results.textContent = '불러오는 중…';
      try {
        const res = await fetch('/api/places?' + query);
        if (!res.ok) throw Error();
        const rows = await res.json();
        if (seq !== generation) return;
        results.textContent = rows.length ? '' : '검색 결과가 없습니다.';
        for (const p of rows) {
          const item = element('button','','t-place');
          item.type='button';
          if (p.image_url) {
            const img = element('img');
            img.alt=''; img.src=p.image_url; item.append(img);
          }
          const info = element('span');
          info.append(element('strong',p.name),element('small',[p.region_label,p.category,p.status_label,p.is_pick?'PICK':''].filter(Boolean).join(' · ')));
          item.append(info);
          const chosen = !!target.querySelector('input[value="'+p.id+'"]');
          item.disabled = chosen || target.children.length>=3;
          item.append(element('b',chosen ? '선택됨' : '＋'));
          item.onclick = () => {
            if (item.disabled) return;
            const row = element('div','','t-row');
            const id = element('input');
            id.type='hidden'; id.name='places'; id.value=p.id;
            const link=element('a','','t-place');
            link.href='/place/'+encodeURIComponent(p.slug);
            link.target='_blank'; link.rel='noopener';
            link.append(...item.children); link.lastChild.textContent='↗';
            row.append(id,link,button('제외',()=>{row.remove();dirty=true;}));
            target.append(row);
            dirty=true; pick.close();
          };
          results.append(item);
        }
        if (page>1) results.append(button('이전',()=>search(page-1)));
        if (+res.headers.get('X-Total-Count')>10*page) results.append(button('다음',()=>search(page+1)));
      } catch {
        results.replaceChildren('정보를 불러오지 못했어요. ',button('다시 시도',()=>search(page)));
      }
    }
    form.onsubmit = e => {e.preventDefault();search();};
    form.onchange = e => {if(e.target.tagName==='SELECT') search();};
    pick.querySelector('[data-close]').onclick = () => pick.close();
    main.addEventListener('click', e => {
      const b = e.target.closest('button');
      if (!b) return;
      if (b.hasAttribute('data-attach')) {
        target = b.parentElement.querySelector('.t-linked');
        if (target.children.length>=3) return alert('최대 3곳까지 첨부할 수 있어요.');
        pick.showModal();search();
      }
      if (b.hasAttribute('data-remove')) {b.parentElement.remove();dirty=true;}
      if (b.dataset.edit) {
        const editor = document.getElementById('edit-'+b.dataset.edit);
        editor.hidden=!editor.hidden;
      }
      if (b.dataset.reply || b.hasAttribute('data-cancel-reply')) {
        const composer = main.querySelector('.t-compose');
        const cancel = composer.querySelector('[data-cancel-reply]');
        composer.elements.comment.value=b.dataset.reply || '0';
        cancel.hidden=!b.dataset.reply;
        cancel.textContent=b.dataset.name+'님에게 답글 · 취소';
        composer.elements.body.focus();
      }
    });
    main.querySelectorAll('.t-flag select').forEach(select => {
      select.onchange = () => select.form.elements.detail.required=select.value==='기타';
    });
  }
  const viewport = window.visualViewport;
  if (viewport) {
    const adjust = () => {
      const keyboard = Math.max(0, innerHeight - viewport.height - viewport.offsetTop);
      main.style.setProperty('--keyboard',keyboard+'px');
      main.classList.toggle('typing',keyboard>100);
    };
    viewport.addEventListener('resize',adjust);
    viewport.addEventListener('scroll',adjust);
  }
  const dock = main.querySelector('.t-dock');
  if (dock) new ResizeObserver(()=>main.style.setProperty('--bottom-space',dock.offsetHeight+48+'px')).observe(dock);

  const form = main.querySelector('[data-publish]');
  if (!form) return;
  const output = form.querySelector('[data-progress]');
  const progress = form.querySelector('progress');
  const retry = form.querySelector('[data-retry]');
  const input = form.elements.photos;
  const list = form.querySelector('.t-photos');
  const limit = +input.closest('[data-max]').dataset.max;
  const pics = [...list.children].map(img=>({url:img.src,id:img.dataset.id}));
  const token = form.elements.csrf_token.value;
  let sending=false;
  form.addEventListener('input',()=>dirty=true);
  window.addEventListener('beforeunload', e => {if(dirty){ e.preventDefault();e.returnValue=''; }});
  function render() {
    list.replaceChildren();
    pics.forEach((pic,i) => {
      const item=element('div');
      const img=element('img');
      img.alt=i===0?'대표 사진':'추가 사진 '+i;
      img.src=pic.url;
      if (pic.file) img.onerror=async () => {
        img.onerror=null;
        const data=new FormData();
        data.set('csrf_token',token);data.set('image_0',pic.file);
        try {
          const res=await fetch('/talk/image-preview',{method:'POST',body:data});
          if(!res.ok) throw Error();
          const blob=await res.blob();
          URL.revokeObjectURL(pic.url);
          pic.url=URL.createObjectURL(blob);img.src=pic.url;
        } catch {img.alt='미리보기 불가';}
      };
      function move(to) {
        pics.splice(i,1);
        if(to!==null) pics.splice(to,0,pic);
        else if(pic.file) URL.revokeObjectURL(pic.url);
        dirty=true;render();
      }
      item.append(img,element('small',i===0?'대표':'사진 '+(i+1)));
      if(i) item.append(button('←',()=>move(i-1)));
      if(i+1<pics.length) item.append(button('→',()=>move(i+1)));
      item.append(button('삭제',()=>move(null)));list.append(item);
    });
  }
  render();
  input.onchange=()=>{
    const added=[...input.files];input.value='';
    if(added.length+pics.length>limit) {output.textContent='최대 '+limit+'장까지 선택할 수 있어요.';return;}
    if(added.some(file=>file.size>32*1024*1024)){output.textContent='사진 한 장당 최대 32MB까지 가능합니다.';return;}
    for(const file of added) pics.push({file,url:URL.createObjectURL(file)});
    output.textContent='';render();
  };
  const draft=form.querySelector('[data-draft]');
  if(draft) draft.onclick=async()=>{
    const data=new FormData(form);
    data.delete('photos');data.set('action','draft');
    draft.disabled=true;
    try {
      const res=await fetch(form.action,{method:'POST',body:data,headers:{'X-Requested-With':'fetch'}});
      if(!res.ok) throw Error();
      output.textContent='내 계정에 임시저장했습니다. 사진과 장소는 포함되지 않습니다.';
    } catch {output.textContent='임시저장에 실패했습니다. 다시 시도해주세요.';}
    finally {draft.disabled=false;}
  };
  const restore=form.querySelector('[data-restore]');
  if(restore) restore.onclick=()=>{
    if(dirty && !confirm('임시저장한 내용으로 바꿀까요?')) return;
    for(const [key,value] of Object.entries(JSON.parse(restore.dataset.restore))) form.elements[key].value=value;
    dirty=true;
  };
  const label=form.querySelector('[data-step-label]');
  if(label) {
    const steps=[...form.querySelectorAll('.t-step')];
    const next=form.querySelector('[data-next]'), prev=form.querySelector('[data-prev]');
    const preview=form.querySelector('[data-preview]'), dialog=form.querySelector('dialog');
    const f=form.elements;
    let step=0;
    function show(n) {
      step=n;
      steps.forEach((node,i)=>node.hidden=n!==i);
      label.textContent=(n+1)+' / 3 · '+['기본 정보','일정 및 장소','모집 설정'][n];
      prev.hidden=n===0; next.hidden=n===2;
      preview.hidden=form.querySelector('button[type=submit]').hidden=n!==2;
      label.scrollIntoView({block:'center'});
    }
    function toggle(node, visible, required=false) {
      node.closest('label').hidden=node.disabled=!visible;
      node.required=visible && required;
    }
    function validate() {
      const fixed=!f.undecided?.checked;
      const once=f.kind.value==='일회성 모임';
      toggle(f.cycle,f.kind.value==='정기 모임',true);
      toggle(f.amount,f.cost.value==='참가비 있음',true);
      toggle(f.start_date,fixed,true);
      toggle(f.end_date,fixed||!once);
      toggle(f.start_time,fixed);
      toggle(f.end_time,fixed);
      const start=fixed? f.start_date.value:'', end=f.end_date.disabled?'':f.end_date.value;
      const final=end||(once?start:'');
      const st=f.start_time.value, et=f.end_time.value;
      f.end_date.setCustomValidity(end && end<start ? '종료일을 확인해주세요.' : '');
      f.end_time.setCustomValidity(fixed && et && (!st || ((!once || start===final) && st>=et)) ? '종료 시각이 시작 시각보다 늦어야 합니다.' : '');
      f.deadline.setCustomValidity(final && f.deadline.value>final?'모집 마감일을 확인해주세요.':'');
      f.chat.setCustomValidity(f.chat.value && !/^https:\/\/open\.kakao\.com\/o\/[\w-]+\/?(?:[?#]\S*)?$/i.test(f.chat.value)?'카카오 오픈채팅 HTTPS 링크를 입력해주세요.':'');
    }
    function check(n) {
      validate();
      const invalid=steps[n].querySelector(':invalid');
      if(invalid){if(step!==n)show(n);invalid.reportValidity();return false;}
      return true;
    }
    validate();
    form.addEventListener('input',validate);
    form.addEventListener('change',validate);
    form.addEventListener('talk-invalid',e=>show(steps.indexOf(e.target.closest('.t-step'))));
    next.onclick=()=>{if(check(step))show(step+1);};
    prev.onclick=()=>show(step-1);
    preview.onclick=()=>{
      const info=dialog.querySelector('.t-prose');
      info.textContent=[f.title.value,f.category_id.selectedOptions[0]?.text,f.kind.value,
        f.region.selectedOptions[0]?.text,f.venue.value,
        ...['start_date','start_time','end_date','end_time','cycle','deadline','capacity','cost','amount','body','conditions','supplies','caution']
          .filter(k=>!f[k].disabled && f[k].value).map(k=>f[k].closest('label').firstChild.textContent+' · '+f[k].value)
      ].filter(Boolean).join('\n');
      for(const pic of pics) {const img=element('img'); img.src=pic.url;img.alt='모임 사진';info.append(img);}
      for(const place of form.querySelectorAll('.t-linked a')) info.append(place.cloneNode(true));
      dialog.showModal();
    };
    form.querySelector('[data-dismiss]').onclick=()=>dialog.close();
    form.noValidate=true;
    form.addEventListener('submit',e=>{
      if(step!==2 || ![0,1,2].every(check)) {
        e.preventDefault();e.stopImmediatePropagation();
      }
    });
  }
  form.addEventListener('submit',e=>{
    e.preventDefault();
    if(sending || !form.reportValidity()) return;
    const data=new FormData(form);
    data.delete('photos');data.set('ordered','1');
    for(const pic of pics) {
      data.append('order',pic.id || 'new');
      if(pic.file) data.append('photos',pic.file);
    }
    const xhr=new XMLHttpRequest();
    xhr.open('POST',form.action);xhr.setRequestHeader('X-Requested-With','fetch');
    xhr.responseType='json'; xhr.timeout=180000;
    sending=true;retry.hidden=true;progress.hidden=false;progress.value=0;
    output.textContent='등록 중…';
    const controls=[...form.elements].filter(n=>!n.disabled);
    controls.forEach(n=>n.disabled=true);
    xhr.upload.onprogress=e=>{if(e.lengthComputable) progress.value=e.loaded/e.total*100;};
    xhr.onloadend=()=>{
      if(xhr.response?.redirect) {dirty=false;location.assign(xhr.response.redirect);return;}
      controls.forEach(n=>n.disabled=false);
      progress.hidden=true;sending=false;retry.hidden=false;
      output.textContent='등록하지 못했어요. 작성 내용은 유지됩니다. '+(xhr.response?.detail || '연결 상태를 확인해주세요.');
      const field=form.elements.namedItem(xhr.response?.field);
      if(field?.focus) {
        field.dispatchEvent(new Event('talk-invalid',{bubbles:true}));
        field.focus();field.setCustomValidity(output.textContent);field.reportValidity();field.setCustomValidity('');
      }
    };
    xhr.send(data);
  });
})();
