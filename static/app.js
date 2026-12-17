const search=window.PlaceSearch, cards=window.HomeCards;
const state=search.fromParams(new URLSearchParams(location.search));
let taxonomy, requestId=0, pending;
const $=id=>document.getElementById(id);
const results=$('places');
const isHome=!!results.closest('#top');
function shouldShowResults(){
  return !isHome || search.params(state).size > 0 || history.state?.findResults || location.hash==='#places';
}
// Marketing query strings alone should not reveal a large result section.
if(!shouldShowResults())results.hidden=true;
// Links must preserve the URL even while the initial API requests are pending.
$('finderMapLink').href=search.href('/map',state);
$('finderRegisterLink').href=search.registrationHref(state);
function buildFilters(){
  search.chips($('regionChips'),[{value:'',label:'전체'},...taxonomy.regions.map(v=>({value:v,label:taxonomy.region_labels?.[v]||search.regionLabel(v)}))],state.region);
  search.chips($('categoryChips'),[{value:'',label:'전체'},...taxonomy.categories.map(v=>({value:v.slug,label:v.name,icon:v.slug}))],state.category);
  search.chips($('companionChips'),[{value:'',label:'상관없음'},...taxonomy.companions.map(v=>({value:v,label:taxonomy.companion_labels?.[v]||v}))],state.companions);
  const cuisine=search.selectedCuisine(taxonomy,state),terms=search.termsFor(taxonomy,state.category,cuisine);
  $('categoryDetails').hidden=state.category!=='food'&&!terms.length;
  $('foodCuisineGroup').hidden=state.category!=='food';
  search.chips($('foodCuisineChips'),[{value:'',label:'전체'},...search.cuisinesFor(taxonomy).map(v=>({value:v.slug,label:v.name}))],cuisine);
  const more=$('categoryFeatureDetails');
  more.hidden=!terms.length;
  if(more.dataset.category!==state.category){more.open=state.category!=='cafe'||!matchMedia('(max-width: 640px)').matches;more.dataset.category=state.category;}
  $('categoryFeatureSummary').hidden=false;
  $('categoryFeatureSummary').textContent=state.category==='food'?'세부유형 (선택)':'카페 특징 더보기';
  $('categoryDetailTitle').textContent=state.category==='food'?'어떤 음식을 찾나요?':'어떤 카페를 찾나요?';
  const selected=$('selectedCafeFeatures');
  selected.hidden=state.category!=='cafe'||!state.terms.length;
  search.chips(selected,terms.filter(v=>state.terms.includes(v.slug)).map(v=>({value:v.slug,label:v.name+' ×'})),state.terms);
  $('categoryDetailCount').textContent=state.terms.length?`${state.terms.length}개 선택`:'';
  search.chips($('categoryDetailChips'),terms.map(v=>({value:v.slug,label:v.name})),state.terms);
}
async function renderResults(scroll=false,updateUrl=true,track=true){
  pending?.abort();pending=new AbortController();const request=++requestId;
  const query=search.params(state), labels=search.labels(state,taxonomy);
  const url=search.href(location.pathname,state)+location.hash;
  if(updateUrl && (url!==location.pathname+location.search+location.hash || results.hidden)){
    history.pushState({findResults:true},'',url);
  }
  results.hidden=false;
  $('finderMapLink').href=search.href('/map',state);
  $('finderRegisterLink').href=search.registrationHref(state);
  search.activeChips($('resultFilters'),state,taxonomy,item=>{
    const removed=item.label+((item.key==='category'&&(state.cuisine||state.terms.length||state.focus.length))?' 및 하위 분류':item.key==='cuisine'&&state.terms.length?' 및 세부유형':'');
    search.removeFilter(state,item.key,item.value);buildFilters();renderResults();
    $('relaxationNotice').hidden=false;$('relaxationNotice').textContent=`'${removed}' 조건을 제외한 결과입니다.`;
  });
  $('relaxationNotice').hidden=true;$('resultError').hidden=true;$('resultLoading').hidden=false;
  $('placeGrid').hidden=true;$('emptyState').hidden=true;$('relaxations').hidden=true;
  $('placeGrid').setAttribute('aria-busy','true');$('allResultsBtn').hidden=true;
  try{
    const response=await fetch('/api/places?'+query+'&limit=5',{signal:pending.signal,headers:{Accept:'application/json'}});
    if(!response.ok)throw new Error('장소 검색 실패');
    const places=await response.json();const total=Number(response.headers.get('X-Total-Count')||places.length);if(request!==requestId)return;
    // Only completed, explicit searches count. Initial render/history/retry do not.
    if(track)window.JejuAnalytics?.search(search.fromParams(query));
    $('placeGrid').innerHTML=places.slice(0,5).map(p=>cards.placeCard(p,(p.region_label||search.regionLabel(p.region)))).join('');
    $('placeGrid').hidden=!places.length;$('emptyState').hidden=!!places.length;
    $('allResultsBtn').hidden=total<=5;$('allResultsBtn').href='/places?'+query;
    $('allResultsBtn').textContent=`전체 결과 ${total}곳 보기 →`;
    $('resultSummary').textContent=labels.length?`${labels.join(' · ')} 조건에 맞는 장소 ${total}곳을 찾았어요.`:`현재 공개된 장소 ${total}곳을 보여드리고 있어요.`;
    $('emptyConditions').textContent='현재 선택: '+(labels.join(' · ')||'전체');
    if(places.length<=2)loadSuggestions(query,request);
    if(scroll)results.scrollIntoView({block:'start'});
  }catch(error){if(error.name!=='AbortError'&&request===requestId){$('placeGrid').replaceChildren();$('emptyState').hidden=true;$('resultError').hidden=false;$('resultSummary').textContent='검색을 완료하지 못했습니다.';}}
  finally{if(request===requestId){$('placeGrid').setAttribute('aria-busy','false');$('resultLoading').hidden=true;}}
}
async function loadSuggestions(query,request){
  try{
    const response=await fetch('/api/place-search/suggestions?'+query,{signal:pending.signal});
    if(!response.ok)return;
    const options=await response.json();if(request!==requestId)return;
    $('relaxationOptions').replaceChildren();$('relaxations').hidden=!options.length;
    options.forEach(option=>{
      const button=document.createElement('button');button.type='button';button.className='secondary-btn';
      button.textContent=`${option.label} 조건 제외하고 보기 · ${option.count}곳`;
      button.addEventListener('click',()=>{
        Object.assign(state,search.fromParams(new URLSearchParams(option.filters)));buildFilters();renderResults();
        $('relaxationNotice').hidden=false;$('relaxationNotice').textContent=`'${option.label}' 조건을 제외한 결과입니다.`;
      });$('relaxationOptions').append(button);
    });
  }catch{/* Optional suggestions never replace successful original results. */}
}
document.querySelector('.compact-finder').addEventListener('click',event=>{
  const button=event.target.closest('.chip');if(!button||!taxonomy)return;
  if(state.category==='food'&&button.closest('[data-filter]').dataset.filter==='terms'){
    state.cuisine=search.selectedCuisine(taxonomy,state);
    const allowed=search.termsFor(taxonomy,'food',state.cuisine).map(t=>t.slug);
    state.terms=state.terms.filter(t=>allowed.includes(t));
  }
  search.select(state,button.closest('[data-filter]').dataset.filter,button.dataset.value);buildFilters();
});
// Keep keywords received from MAP/shared URLs; FIND only edits the three filter groups.
$('findBtn').addEventListener('click',()=>renderResults(true));
$('retrySearch').addEventListener('click',()=>taxonomy?renderResults(false,true,false):boot());
function restoreResults(){
  Object.assign(state,search.fromParams(new URLSearchParams(location.search)));
  buildFilters();
  if(!shouldShowResults()){
    pending?.abort();
    requestId++;
    results.hidden=true;
    return;
  }
  return renderResults(false,false,false);
}
addEventListener('popstate',()=>{if(taxonomy)restoreResults();});
$('resetBtn').addEventListener('click',()=>{if(!taxonomy)return;Object.assign(state,search.defaultState());buildFilters();renderResults();});
document.querySelectorAll('[data-collection]').forEach(link=>link.addEventListener('click',event=>{
  if(!taxonomy)return;event.preventDefault();Object.assign(state,search.defaultState());
  if(link.dataset.collection==='parents')state.companions=['부모님'];
  if(link.dataset.collection==='soloCafe'){state.category='cafe';state.companions=['혼자'];}
  if(link.dataset.collection==='rain')state.condition='rain';
  buildFilters();renderResults();
}));
async function boot(){
  try{
    const config=await fetch('/api/place-taxonomy');
    if(!config.ok)throw new Error('데이터 로딩 실패');
    taxonomy=await config.json();
    if($('pickGrid'))fetch('/api/places?pick=1&limit=3').then(r=>{if(!r.ok)throw new Error();return r.json();}).then(all=>{
      const picks=all.filter(p=>p.is_pick).slice(0,3);
      $('pickGrid').innerHTML=picks.length?picks.map(p=>cards.pickCard(p,(p.region_label||search.regionLabel(p.region)))).join(''):'<p>아직 공개된 JEJU_KNOW PICK이 없습니다.</p>';
    }).catch(()=>{$('pickGrid').textContent='PICK 정보를 불러오지 못했습니다.';});
    await restoreResults();$('findBtn').disabled=false;
  }catch{results.hidden=false;$('resultError').hidden=false;$('resultLoading').hidden=true;$('resultSummary').textContent='장소 데이터를 불러오지 못했습니다.';}
}
boot();
