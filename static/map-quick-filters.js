/* A mobile view of PlaceSearch state, using the same DB taxonomy as the sheet. */
(function(root){
  'use strict';
  const filters = typeof module !== 'undefined' && module.exports ? require('./place-search.js') : root.PlaceSearch;
  function model(state,taxonomy){
    // A legacy detail-only link may have an implicit parent. Display it without
    // writing it back to the URL or changing the dataset used by the map.
    const cuisine=state.category==='food'?filters.selectedCuisine(taxonomy,state):state.cuisine;
    const selected=filters.selectedFilters({...state,cuisine},taxonomy);
    if(!selected.length){
      return [
        {key:'category',value:'',label:'전체'},
        ...taxonomy.categories.map(c=>({key:'category',value:c.slug,label:c.name})),
        {key:'pick',value:'1',label:'PICK'}
      ];
    }
    const options=selected.map(item=>({...item,remove:true,label:item.key==='pick'?'PICK':item.label}));
    if(state.category==='food' && !cuisine && !state.terms.length){
      for(const term of filters.cuisinesFor(taxonomy).slice(0,3)){
        options.push({key:'cuisine',value:term.slug,label:term.name});
      }
    }
    return options;
  }
  function mount(nav,onSelect,onRemove){
    nav.addEventListener('click',event=>{
      const button=event.target.closest('button[data-key]');
      if(!button)return;
      if(button.hasAttribute('data-remove'))onRemove(button.dataset);
      else onSelect(button.dataset.key,button.dataset.value);
    });
    return (state,taxonomy)=>{
      const active=nav.contains(document.activeElement)?document.activeElement:null;
      const index=Array.from(nav.children).indexOf(active);
      nav.replaceChildren();
      for(const item of model(state,taxonomy)){
        const button=document.createElement('button');
        button.type='button';
        button.className='map-category';
        button.dataset.key=item.key;
        button.dataset.value=item.value;
        button.textContent=item.label;
        if(item.remove){
          button.dataset.remove='';
          button.classList.add('is-selected');
          button.setAttribute('aria-label',item.label+' 조건 제거');
          button.append(' ×');
        }else{
          button.classList.toggle('is-selected',item.value==='');
          button.setAttribute('aria-pressed',String(item.value===''));
        }
        nav.append(button);
      }
      nav.hidden=false;
      nav.scrollLeft=0;
      if(active){
        const same=Array.from(nav.children).find(b=>b.dataset.key===active.dataset.key&&b.dataset.value===active.dataset.value);
        const next=same||nav.children[Math.min(index,nav.children.length-1)];
        next.focus({preventScroll:true});
        next.scrollIntoView({block:'nearest',inline:'nearest',behavior:'instant'});
      }
    };
  }
  const api={model,mount};
  if(typeof module!=='undefined'&&module.exports)module.exports=api;
  else root.MapQuickFilters=api;
})(typeof window==='undefined'?globalThis:window);
