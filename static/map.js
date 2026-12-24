(function (root) {
  'use strict';
  const nearby = typeof module !== 'undefined' && module.exports ? require('./nearby.js') : root.JejuNearby;
  const {hasCoordinates} = nearby;
  const regions = typeof module !== 'undefined' && module.exports ? require('./map-regions.js') : root.MapRegions;
  // Map presentation is separate from the member's review workflow. The API's
  // is_pick flag is independent of verification; never infer who registered a
  // place from lack of verification, a submitter name, or a legacy default.
  const markerStates={
    pick:{key:'pick',style:'pick',symbol:'★',label:'JEJU_KNOW PICK'},
    verified:{key:'verified',style:'verified',symbol:'✓',label:'JEJU_KNOW 확인'},
    user_submitted:{key:'user_submitted',style:'unverified',symbol:'●',label:'사용자 등록'},
    default:{key:'default',style:'unverified',symbol:'',label:'일반 장소'}
  };
  // Layer 4 is reserved for the existing current-location dot in nearby.js.
  const layers={regular:1,verified:2,pick:3,hover:5,selected:6};
  const isPick=place=>place.is_pick===true||place.is_pick===1;
  const isVerified=place=>place.verification_status==='jejuno_verified';
  function placeStatus(place) {
    if(isPick(place))return markerStates.pick;
    if(isVerified(place))return markerStates.verified;
    if(place.source_type==='user')return markerStates.user_submitted;
    return markerStates.default;
  }
  function cardPresentation(place){
    const status=placeStatus(place);
    return {...place,is_pick:status.key==='pick',status_label:['pick','default'].includes(status.key)?'':status.label,
      status_tone:status.key==='verified'?'brand':'neutral'};
  }
  function legendStatuses(){
    return [markerStates.user_submitted,markerStates.verified,markerStates.pick];
  }
  function makeStatusBadge(place,doc) {
    const status=placeStatus(place),badge=doc.createElement('span');
    badge.className=`map-status map-status--${status.style}`;
    badge.textContent=`${status.symbol} ${status.label}`;
    return badge;
  }
  function categoryImage(place) {
    const icon={food:'restaurant',cafe:'cafe',attraction:'map'}[place.category_slug]||'map';
    return `/static/images/icons/icon-${icon}.webp`;
  }
  const thumbnailSource=place=>/^\/uploads\/places\/[0-9a-f]{32}\.webp\?variant=marker$/.test(place.thumbnail_url||'')?place.thumbnail_url:'';
  const priority=place=>isPick(place)?layers.pick:isVerified(place)?layers.verified:layers.regular;
  const photoPriority=place=>({
    image:thumbnailSource(place),layer:priority(place),hasPick:isPick(place),hasVerified:isVerified(place)
  });
  function markerImage(place,doc) {
    const image=doc.createElement('img'),fallback=categoryImage(place);
    image.className='map-pin-image is-fallback';image.alt='';image.width=160;image.height=160;
    image.decoding='async';image.draggable=false;image.src=fallback;
    const source=thumbnailSource(place);
    let loaded=false,failed=false;
    image.addEventListener('error',()=>{
      if(!failed){failed=true;image.className='map-pin-image is-fallback';image.src=fallback;}
      else image.hidden=true;
    });
    image.loadPhoto=()=>{
      if(loaded||!source)return;
      loaded=true;image.className='map-pin-image';image.src=source;
    };
    return image;
  }
  function makePhotoCluster(group,select,doc,image=markerImage(group.representative,doc)){
    const place=group.representative,count=group.places.length,status=placeStatus(place);
    const showBadge=status.key==='pick'||status.key==='verified';
    const button=doc.createElement('button');button.type='button';button.className='map-photo-cluster';
    button.setAttribute('data-count',String(count));button.setAttribute('data-place-id',String(place.id));
    button.setAttribute('aria-label',`${place.name}${showBadge?' ('+status.label+')':''} 외 ${count-1}곳, 총 ${count}곳 확대해서 보기`);
    const number=doc.createElement('span');number.className='map-photo-count';number.textContent='+'+(count-1);
    button.append(image,number);button.loadPhoto=image.loadPhoto;
    if(showBadge){
      const badge=doc.createElement('span');badge.className=`map-pin-badge map-status--${status.style}`;
      badge.textContent=status.symbol;badge.setAttribute('aria-hidden','true');button.append(badge);
    }
    button.addEventListener('click',select);
    const anchor=doc.createElement('div'),line=doc.createElement('span');
    anchor.className='map-photo-anchor';line.className='map-region-line';line.setAttribute('aria-hidden','true');
    anchor.append(line,button);anchor.loadPhoto=image.loadPhoto;return anchor;
  }
  function pinButton(place,select,doc,className){
    const status=placeStatus(place),pin=doc.createElement('button');
    pin.className=`${className} map-status--${status.style}`;pin.type='button';
    pin.setAttribute('data-place-id',String(place.id));
    pin.setAttribute('data-marker-type',status.key);
    pin.setAttribute('aria-label',`${place.name} 지도 마커 · ${place.category||'장소'} · ${status.label}`);
    pin.setAttribute('title',`${place.name} · ${status.label}`);pin.setAttribute('aria-pressed','false');
    pin.addEventListener('click',select);return pin;
  }
  function makeCompactPin(place,select,doc){
    const pin=pinButton(place,select,doc,'map-compact-pin'),status=placeStatus(place);
    const body=doc.createElement('span');body.className='map-compact-body';
    const icon=doc.createElement('span');icon.className='map-compact-icon';icon.setAttribute('aria-hidden','true');
    const image=doc.createElement('img');image.src=categoryImage(place);image.alt='';image.draggable=false;
    icon.append(image);
    if(status.key==='pick'||status.key==='verified'){
      const badge=doc.createElement('span');badge.className='map-compact-status';badge.textContent=status.symbol;
      icon.append(badge);
    }
    const label=doc.createElement('span');label.className='map-compact-label';label.textContent=place.name;
    body.append(icon,label);pin.append(body);return pin;
  }
  function makeStatusPin(place,select,doc,image=markerImage(place,doc)) {
    const status=placeStatus(place),pin=pinButton(place,select,doc,'map-pin');
    const label=doc.createElement('span');label.className='map-pin-label';label.textContent=place.name;
    const shape=doc.createElement('span');shape.className='map-pin-photo';shape.setAttribute('aria-hidden','true');
    shape.append(image);
    if(['pick','verified'].includes(status.key)){
      const badge=doc.createElement('span');badge.className='map-pin-badge';badge.textContent=status.symbol;shape.append(badge);
    }
    pin.append(label,shape);pin.loadPhoto=image.loadPhoto;
    return pin;
  }
  function createMapView(maps, canvas, onSelect, makePin, options={}) {
    const map = new maps.Map(canvas, {center:new maps.LatLng(33.38,126.55), level:10});
    const pins = new Map(), clusters=new Map();
    let visible=[],locationState,selectedId=null,layoutFrame=null,photoGroups=null,mode;
    const locator=nearby.locationLayer(maps,map);
    const position=place=>new maps.LatLng(place.latitude,place.longitude);
    const signature=place=>JSON.stringify([place.name,place.category,place.category_slug,place.thumbnail_url,placeStatus(place).key,place.latitude,place.longitude]);
    // Marker responses are private/no-store. Keep a bounded set of detached
    // thumbnail elements for zoom/pan only, never across a new search result.
    const images=new Map();
    function release(pin,keepImage=true){
      pin.overlay.setMap(null);
      pins.delete(pin.place.id);
      const image=!pin.compact&&pin.node.querySelector?.('img');
      if(keepImage&&image&&thumbnailSource(pin.place)){
        image.remove();
        images.set(pin.place.id,image);
        if(images.size>96)images.delete(images.keys().next().value);
      }
    }
    function scheduleLayout(){
      if(!root.requestAnimationFrame||layoutFrame!==null)return;
      layoutFrame=root.requestAnimationFrame(()=>{
        layoutFrame=null;
        if(mode==='compact-places'||mode==='photo-places')regions.layoutNames([...pins.values()],canvas);
        else if(mode==='regions')
          regions.layoutClusters([...clusters.values()].map(c=>c.node),canvas);
        else regions.layoutClusters([...pins.values()].filter(p=>p.group).map(p=>p.node),canvas,true);
      });
    }
    function updatePin(pin){
      if(pin.group)return;
      const selected=pin.place.id===selectedId,active=!!(selected||pin.hovered||pin.focused);
      pin.node.setAttribute('aria-pressed',String(selected));
      if(!pin.compact)pin.node.setAttribute('data-show-label',String(active||mode==='photo-places'));
      pin.node.setAttribute('data-hovered',String(!!(pin.hovered||pin.focused)));
      pin.active=active;
      pin.priority=selected?layers.selected:active?layers.hover:priority(pin.place);
      pin.overlay.setZIndex(pin.priority);
      if(!pin.compact&&(active||map.getBounds().contain(pin.position)))pin.node.loadPhoto?.();
    }
    function addPin(place,group,stamp,compact){
      const image=images.get(place.id);
      if(!compact)images.delete(place.id);
      const select=()=>onSelect(place.id,true);
      const node=group?options.makePhotoCluster(group,()=>expandGroup(group),image)
        :compact?options.makeCompactPin(place,select):makePin(place,select,image);
      const point=position(place);
      const zIndex=group?group.layer:priority(place);
      const overlay=new maps.CustomOverlay({position:point,content:node,yAnchor:compact ? .5 : 1,zIndex,clickable:true});
      const pin={node,overlay,position:point,place,group,compact,signature:stamp};
      pins.set(place.id,pin);
      if(!group){
        function interact(field,value){
          pin[field]=value;updatePin(pin);scheduleLayout();
        }
        node.addEventListener('pointerenter',e=>{if(e.pointerType==='mouse')interact('hovered',true);});
        node.addEventListener('pointerleave',()=>interact('hovered',false));
        // A mouse click can retain focus after pointerleave. Only keyboard
        // focus should keep a previously selected pin above the other pins.
        node.addEventListener('focus',()=>interact('focused',node.matches(':focus-visible')));
        node.addEventListener('blur',()=>interact('focused',false));
      }
      overlay.setMap(map);
      return pin;
    }
    function show(item,visible){
      if(item.shown===visible)return;
      item.overlay.setMap(visible?map:null);item.shown=visible;
    }
    function resetSelection(){
      if(selectedId===null)return;
      selectedId=null;options.onCluster?.();
    }
    function focusPlaces(places){
      resetSelection();
      frame(places,true);
      if(map.getLevel()>regions.PHOTO_CLUSTER_LEVEL)map.setLevel(regions.PHOTO_CLUSTER_LEVEL);
      updateViewport();
    }
    function expandGroup(group){
      resetSelection();
      // Keep the clicked leader in view even on narrow phones.
      map.setLevel(regions.COMPACT_PLACE_LEVEL);
      map.setCenter(position(group.representative));
      updateViewport();
    }
    function planPhotos(level,project){
      if(!photoGroups||photoGroups.level!==level){
        photoGroups={level,groups:regions.groupPhotos(visible,project,photoPriority,70)};
      }
      return photoGroups.groups;
    }
    function updateViewport(){
      const level=map.getLevel();
      const nextMode=regions.markerMode(level,locationState?.active);
      const regrouping=nextMode==='photo-clusters'&&(mode!==nextMode||photoGroups?.level!==level);
      if(regrouping||(nextMode==='regions'&&mode!==nextMode))resetSelection();
      mode=nextMode;
      canvas.setAttribute?.('data-marker-mode',mode);
      if(mode==='regions'){
        pins.forEach(pin=>release(pin));clusters.forEach(cluster=>show(cluster,true));
      }else{
        clusters.forEach(cluster=>show(cluster,false));
        const projection=map.getProjection();
        const project=place=>projection.containerPointFromCoords(position(place));
        // Partition the complete filtered set before clipping the DOM, so
        // panning cannot change counts, group membership or representatives.
        const grouped=mode==='photo-clusters';
        const entries=grouped?planPhotos(level,project):visible;
        const wanted=new Map();
        const width=canvas.clientWidth,height=canvas.clientHeight;
        for(const entry of entries){
          const place=grouped?entry.representative:entry,{x,y}=project(place);
          const compact=mode==='compact-places'&&place.id!==selectedId;
          const outside=x< -90||x>width+90||y< (compact ? -36 : -10)||y>height+(compact ? 36 : 110);
          if(place.id!==selectedId&&width&&height&&outside)continue;
          const group=grouped&&entry.places.length>1?entry:null;
          const stamp=signature(place)+(group?JSON.stringify([group.hasPick,group.hasVerified,group.places.map(p=>p.id)]):'');
          wanted.set(place.id,{place,group,stamp,compact});
        }
        pins.forEach((pin,id)=>{
          const next=wanted.get(id);
          if(!next||next.stamp!==pin.signature||next.compact!==pin.compact)release(pin);
        });
        for(const [id,{place,group,stamp,compact}] of wanted){
          const pin=pins.get(id)||addPin(place,group,stamp,compact);
          if(group)pin.node.loadPhoto?.();
          else updatePin(pin);
        }
      }
      scheduleLayout();
    }
    function syncClusters(){
      const grouped=regions.groupRegions(visible,options.regionLabels);
      const keys=new Set(grouped.map(g=>g.region));
      clusters.forEach((cluster,key)=>{if(!keys.has(key)){show(cluster,false);clusters.delete(key);}});
      grouped.forEach(group=>{
        const key=group.region,stamp=JSON.stringify([group.label,group.places.map(p=>[p.id,p.latitude,p.longitude])]);
        const old=clusters.get(key);if(old?.signature===stamp)return;
        if(old)show(old,false);
        const node=options.makeCluster(group,()=>focusPlaces(group.places));
        const overlay=new maps.CustomOverlay({position:new maps.LatLng(group.latitude,group.longitude),content:node,yAnchor:.5,zIndex:2,clickable:true});
        clusters.set(key,{node,overlay,signature:stamp,shown:false});
      });
    }
    maps.event.addListener(map,'idle',updateViewport);
    maps.event.addListener(map,'zoom_changed',updateViewport);
    canvas.parentElement?.querySelector('.map-legend')?.addEventListener('toggle',scheduleLayout);
    function frame(places,initial=false) {
      if(!places.length)return;
      // Camera-only compatibility with the known legacy coordinate outlier.
      // Counts, groups, selection and explicit fit-all retain every coordinate.
      const island=places.filter(p=>p.latitude>=33.05&&p.latitude<=33.65&&p.longitude>=126.1&&p.longitude<=127);
      const framed=initial&&island.length>1&&island.length>=places.length*.9?island:places;
      if(framed.length===1){
        map.setCenter(new maps.LatLng(framed[0].latitude,framed[0].longitude));map.setLevel(regions.PHOTO_PLACE_LEVEL);
      }else{
        const bounds=new maps.LatLngBounds();framed.forEach(p=>bounds.extend(new maps.LatLng(p.latitude,p.longitude)));
        if(initial&&canvas.clientWidth<600)map.setBounds(bounds,60,12,45,12);
        else map.setBounds(bounds,100,50,70,50);
      }
    }
    function fit(initial=false){
      if(locationState?.active)locator.frame(locationState.point,visible);
      else frame(visible,initial);
    }
    return {
      render(places, nextLocation, focusLocation = false, filters={}) {
        photoGroups=null;
        locationState = nextLocation;
        locator.mark(locationState?.point);
        selectedId=null;
        visible = places.filter(hasCoordinates);
        const byId=new Map(visible.map(p=>[p.id,p]));
        pins.forEach(pin=>{
          const current=byId.get(pin.place.id);
          if(!current||signature(current)!==signature(pin.place))release(pin,false);
        });
        images.clear();
        syncClusters();
        // Only explicit filter/search changes and the fit button adjust bounds.
        if (focusLocation && locationState?.point && !locationState.active) {
          locator.frame(locationState.point);
        } else {
          fit(true);
          if(filters.region&&!locationState?.active&&visible.length&&map.getLevel()>regions.PHOTO_CLUSTER_LEVEL)map.setLevel(regions.PHOTO_CLUSTER_LEVEL);
        }
        updateViewport();
      },
      select(id,popup) {
        selectedId=id;
        const place = visible.find(p => p.id===id);
        if (place) {
          if(mode==='regions'||(mode==='photo-clusters'&&
              photoGroups?.groups.some(g=>g.places.length>1&&g.places.some(p=>p.id===id))))
            map.setLevel(regions.PHOTO_PLACE_LEVEL);
          let center=position(place);
          // Keep the selected photo above the actual card on short screens.
          if(popup){
            const box=canvas.getBoundingClientRect();
            const shift=box.top+box.height/2+10-popup.getBoundingClientRect().top;
            if(shift>0){
              const projection=map.getProjection(),point=projection.containerPointFromCoords(center);
              center=projection.coordsFromContainerPoint(new maps.Point(point.x,point.y+shift));
            }
          }
          map.panTo(center);
        }
        updateViewport();
      },
      resize() { const center=map.getCenter(); map.relayout(); map.setCenter(center); updateViewport(); },
      fit(){resetSelection();fit();updateViewport();}
    };
  }
  if (typeof module !== 'undefined' && module.exports) { module.exports={hasCoordinates,placeStatus,cardPresentation,legendStatuses,makeStatusBadge,makeStatusPin,makeCompactPin,markerImage,categoryImage,createMapView,photoPriority,makePhotoCluster}; return; }

  const workspace=document.getElementById('mapWorkspace');
  if (!workspace) return;
  const cardStatus=root.PlaceCardStatus;
  const list=document.getElementById('mapResultsList');
  const query=document.getElementById('mapQuery');
  const notice=document.getElementById('mapNotice');
  const selected=document.getElementById('mapSelected');
  const categoryNav=document.querySelector('.map-categories');
  const count=document.getElementById('mapResultCount');
  const coordinateCount=document.getElementById('mapCoordinateCount');
  const fitButton=document.getElementById('mapFit');
  const taxonomy=JSON.parse(document.getElementById('mapCategoriesData').textContent);
  const categories=taxonomy.categories, filters=root.PlaceSearch;
  const detailNav=document.getElementById('mapDetails');
  const cuisineNav=document.getElementById('mapCuisines');
  const parameters=new URLSearchParams(location.search);
  const state={...filters.fromParams(parameters),places:[],selected:null};
  let focusedSlug=parameters.get('place')||'';
  let view=null, pending=null, sequence=0, debounce, searchFailed=false;
  query.value=state.q;
  const element=(tag,className,text)=>{
    const node=document.createElement(tag);
    if(className) node.className=className;
    if(text!==undefined) node.textContent=text;
    return node;
  };
  let centerOnLocation = false;
  const locationState = nearby.controls(workspace.querySelector('.nearby-controls'), reason => {
    mobile.updateLocation(locationState,reason);
    focusedSlug = '';
    centerOnLocation = reason === 'location';
    if (searchFailed) {
      view?.render([], locationState, centerOnLocation);
    } else {
      render();
    }
  });
  const mobile = root.mobileMapDiscovery(workspace);
  const quickFilters = root.MapQuickFilters.mount(document.getElementById('mapQuickFilters'),selectFilter,removeFilter);
  function removeFilter(item){
    filters.removeFilter(state,item.key,item.value);
    query.value=state.q;
    renderDetails();
    search();
  }
  function renderFilterRow(){
    if(mobile.media.matches) quickFilters(state,taxonomy);
    else filters.activeChips(document.getElementById('mapActiveFilters'),state,taxonomy,removeFilter);
  }
  const regionLabel=value=>({'제주시':'제주시내','서귀포시':'서귀포시내'}[value]||value);
  function thumbnail(place) {
    const frame=element('div','map-thumb');
    const image=markerImage(place,document);image.loading='lazy';image.loadPhoto();frame.append(image);
    return frame;
  }
  function categoryName() { return filters.labels(state,taxonomy).join(' · ')||'전체'; }
  function renderDetails(){
    const active=document.activeElement;
    const focusGroup=active?.closest('#mapFilterSheet [id]');
    filters.chips(document.getElementById('mapRegions'),[{value:'',label:'전체'},...taxonomy.regions.map(v=>({value:v,label:taxonomy.region_labels?.[v]||v}))],state.region);
    filters.chips(document.getElementById('mapCompanions'),[{value:'',label:'상관없음'},...taxonomy.companions.map(v=>({value:v,label:taxonomy.companion_labels?.[v]||v}))],state.companions);
    const cuisine=filters.selectedCuisine(taxonomy,state);
    cuisineNav.hidden=state.category!=='food';
    filters.chips(cuisineNav,[{value:'',label:'전체 음식'},...filters.cuisinesFor(taxonomy).map(t=>({value:t.slug,label:t.name}))],cuisine,'map-category');
    const terms=filters.termsFor(taxonomy,state.category,cuisine);detailNav.hidden=!terms.length;
    if(terms.length) filters.chips(detailNav,[{value:'',label:'전체'},...terms.map(t=>({value:t.slug,label:t.name}))],state.terms,'map-category');
    else detailNav.replaceChildren();
    const focusSlot=document.getElementById('mapFocusSlot');
    focusSlot.hidden=state.category!=='cafe'||!taxonomy.cafe_focus?.length;
    if(!focusSlot.hidden) filters.chips(document.getElementById('mapFocus'),taxonomy.cafe_focus,state.focus);
    mobile.sections(state);
    if(focusGroup && active.dataset.value!==undefined) {
      Array.from(focusGroup.querySelectorAll('[data-value]')).find(b=>b.dataset.value===active.dataset.value)?.focus({preventScroll:true});
    }
  }
  function updateNotice() {
    if(!view||searchFailed) return;
    const mapped=state.places.filter(hasCoordinates).length;
    notice.hidden=mapped>0 || !!locationState.point || (!state.places.length && mobile.media.matches);
    notice.textContent=state.places.length?'이 조건의 장소는 아직 지도 위치를 준비 중이에요. 목록에서 상세 정보를 확인하세요.':'현재 조건에 맞는 장소가 없습니다.';
  }
  function clearSelection(syncMap=true){
    selected.hidden=true;state.selected=null;if(syncMap)view?.select(null);
    list.querySelectorAll('.map-place-card').forEach(card=>{card.classList.remove('is-selected');card.querySelector('button').setAttribute('aria-pressed','false');});
  }
  function selectPlace(id,fromMarker=false) {
    const place=state.places.find(p=>p.id===id);
    if(!place) return;
    state.selected=id;
    mobile.closeMenus();
    mobile.collapse();
    list.querySelectorAll('.map-place-card').forEach(card=>{
      const active=Number(card.dataset.placeId)===id;
      card.classList.toggle('is-selected',active);
      card.querySelector('.map-place-select').setAttribute('aria-pressed',String(active));
      if(active&&fromMarker) list.scrollTo({top:Math.max(0,list.scrollTop+card.getBoundingClientRect().top-list.getBoundingClientRect().top-8),behavior:'smooth'});
    });
    selected.replaceChildren();
    const close=element('button','map-close','×');close.type='button';close.setAttribute('aria-label','선택한 장소 닫기');
    close.addEventListener('click',clearSelection);
    const body=element('div','map-selected-body');
    const content=element('div','map-selected-content');
    const header=element('div','map-selected-header'),intro=element('div','map-selected-intro');
    intro.append(element('h3','',place.name),element('p','map-meta',`${(place.region_label||regionLabel(place.region))} · ${place.category}`));
    header.append(thumbnail(place),intro);
    cardStatus.append(content,cardPresentation(place));
    const reviewLink=element('a','map-review');
    reviewLink.href=`/place/${encodeURIComponent(place.slug)}#reviews`;
    const count=place.review_count;
    if(count){
      const average=place.review_average.toFixed(1),stars=Math.round(place.review_average);
      const score=element('span','map-review-score','★'.repeat(stars)+'☆'.repeat(5-stars)+' '+average);
      score.setAttribute('aria-label',`평균 ${average}점`);
      reviewLink.append(score,element('span','','리뷰 '+count+'개'));
    }else reviewLink.append(element('span','','리뷰 없음'));
    reviewLink.append(element('strong','',count?'리뷰 보기':'첫 리뷰 남기기'));
    content.append(header,element('p','map-recommendation',place.one_line||'상세 페이지에서 장소 정보를 확인하세요.'));
    const features=(place.classification_terms||[]).filter(term=>
      term.type===(place.category_slug==='cafe'?'cafe_feature':'restaurant_subcategory')).slice(0,3);
    if(features.length){
      const tags=element('p','map-selected-features');
      features.forEach(term=>tags.append(element('span','',term.name)));content.append(tags);
    }
    if(place.category_slug==='food'&&place.signature_menu){
      const menu=element('p','map-signature-menu','대표메뉴 · '+place.signature_menu.trim().split('\n').filter(Boolean).join(' · '));
      content.append(menu);
    }
    if(!hasCoordinates(place)) content.append(element('p','map-location-missing','지도 위치 미등록'));
    const link=element('a','detail-link','상세보기 →');link.href=`/place/${encodeURIComponent(place.slug)}`;link.setAttribute('aria-label',`${place.name} 상세보기`);
    const correction=element('a','detail-link','정보 바로잡기');correction.href=`/places/${encodeURIComponent(place.id)}/suggest`;
    const actions=element('div','map-selected-actions');actions.append(link);
    if(hasCoordinates(place)){
      const directions=element('a','detail-link','길찾기');
      directions.href=`https://map.kakao.com/link/to/${encodeURIComponent(place.name)},${place.latitude},${place.longitude}`;
      directions.target='_blank';directions.rel='noopener noreferrer';actions.append(directions);
    }
    actions.append(correction);
    body.append(content,reviewLink,actions);selected.append(close,body);selected.hidden=false;
    view?.select(id,selected);
    if(mobile.media.matches||fromMarker) close.focus({preventScroll:true});
  }
  function renderRecommendations(places) {
    const section = element('section', 'nearby-recs');
    section.append(element('h3', '', 'JEJU_KNOW 주변 추천'));
    const picks = nearby.recommendations(places);
    for (const place of picks) {
      const button = element('button', '', place.name + ' · ' + nearby.formatDistance(place.distance));
      button.type = 'button';
      button.append(' ', makeStatusBadge(place, document));
      button.onclick = () => selectPlace(place.id);
      section.append(button);
    }
    if (!picks.length) section.append(element('p', '', '현재 반경에는 JEJU_KNOW 추천 장소가 없습니다.'));
    list.append(section, element('h3', 'nearby-list-heading', '내 주변 장소 · 거리순'));
  }
  function render() {
    updateFilterSummary();
    const name=categoryName();
    const places = locationState.active ? nearby.within(state.places, locationState.point, locationState.radius) : state.places;
    const legend=document.getElementById('mapLegendItems');
    legend.replaceChildren(element('li','map-legend-note','지역을 눌러 확대해 보세요. +3은 대표 장소 외 3곳을 뜻해요. ★와 ✓는 대표 장소의 상태예요. 겹치면 PICK과 확인 장소가 먼저 보여요.'));
    for(const status of legendStatuses(places)){
      const item=element('li'),icon=element('span',`map-legend-symbol map-status--${status.style}`);
      icon.setAttribute('aria-hidden','true');icon.append(element('span','map-legend-photo',status.key==='user_submitted'?'':status.symbol));
      const text=element('span','',status.label);text.append(element('small','',({unverified:'회색 테두리',verified:'파란 테두리 ✓',pick:'금색 테두리 ★'})[status.style]));
      item.dataset.markerType=status.key;item.append(icon,text);legend.append(item);
    }
    count.textContent = (locationState.active ? '내 주변 ' + locationState.radius + 'km · ' : '') + `${name} · 총 ${places.length}곳`;
    if (!places.length && mobile.media.matches) count.textContent='조건에 맞는 장소가 없습니다.';
    mobile.finished(places.length);
    const mapped=places.filter(hasCoordinates).length;
    coordinateCount.textContent=locationState.active ? '현재 위치 기준 직선거리' : `지도 위치 등록 ${mapped}곳`+(mapped<state.places.length?` · 위치 미등록 ${state.places.length-mapped}곳`:'');
    categoryNav.querySelectorAll('button').forEach(button=>{
      const active=button.dataset.pick?state.pick===button.dataset.pick:button.dataset.category===state.category;
      button.classList.toggle('is-selected',active);button.setAttribute('aria-pressed',String(active));
    });
    list.replaceChildren();selected.hidden=true;state.selected=null;
    if (locationState.active) renderRecommendations(places);
    if(!places.length) {
      const empty=element('div','map-empty');
      if (locationState.active) empty.append(element('strong','','반경 안에 장소가 없습니다. 반경을 넓히거나 내 주변을 해제해 보세요.'));
      else empty.append(element('strong','',state.q?'검색 조건에 맞는 장소가 없습니다.':state.category?`현재 등록된 ${name} 장소가 없습니다.`:'현재 등록된 장소가 없습니다.'),element('p','','알고 있는 장소가 있나요? 지도 위의 + 장소 알려주기 버튼을 이용해주세요.'));
      list.append(empty);
    }
    places.forEach(place=>{
      const card=element('article','map-place-card');card.dataset.placeId=place.id;
      const button=element('button','map-place-select');button.type='button';button.setAttribute('aria-pressed','false');button.setAttribute('aria-label',`${place.name} 위치 보기`);
      const body=element('div','map-card-body');
      cardStatus.append(body,cardPresentation(place));
      body.append(element('p','map-meta',`${(place.region_label||regionLabel(place.region))} · ${place.category}`),element('h3','',place.name),element('p','map-recommendation',(state.pick?place.pick_note||place.reason:'')||place.one_line||'상세 페이지에서 장소 정보를 확인하세요.'));
      if (locationState.active) body.append(element('span', 'nearby-distance', nearby.formatDistance(place.distance)));
      if(!hasCoordinates(place)) body.append(element('span','map-location-missing','지도 위치 미등록'));
      button.append(thumbnail(place),body);button.addEventListener('click',()=>selectPlace(place.id));
      const link=element('a','map-card-detail','상세보기 →');link.href=`/place/${encodeURIComponent(place.slug)}`;link.setAttribute('aria-label',`${place.name} 상세보기`);
      card.append(button,link);list.append(card);
    });
    if(view) view.render(places, locationState, centerOnLocation, state);
    const focused=places.find(p=>p.slug===focusedSlug);if(focused)selectPlace(focused.id);
    fitButton.disabled=!view||!mapped;
    updateNotice();
  }
  async function search(historyMode='push') {
    centerOnLocation = false;
    clearTimeout(debounce);pending?.abort();pending=new AbortController();const request=++sequence;
    list.setAttribute('aria-busy','true');
    mobile.searching();
    count.textContent='장소 정보를 불러오고 있어요.';
    const params=filters.params(state);
    const url=filters.href(location.pathname,state);
    if(historyMode&&url!==location.pathname+location.search)history[historyMode+'State'](null,'',url);
    document.getElementById('mapFindLink').href=filters.href('/find',state);
    document.getElementById('mapRegisterLink').href=filters.registrationHref(state);
    renderFilterRow();
    updateFilterSummary();
    try {
      const response=await fetch('/api/places?'+params+'&view=map',{signal:pending.signal,headers:{Accept:'application/json'}});
      if(!response.ok) throw new Error('장소를 불러오지 못했습니다. 다시 검색해 주세요.');
      const places=await response.json();if(request!==sequence)return;
      searchFailed=false;state.places=places;render();
    } catch(error) {
      if(error.name==='AbortError'||request!==sequence)return;
      searchFailed=true;state.places=[];render();count.textContent='장소를 불러오지 못했습니다.';
      notice.hidden=false;notice.textContent='장소 정보를 불러오지 못했습니다. 잠시 후 다시 시도해주세요.';
      const retry=element('button','secondary-btn','다시 시도');retry.type='button';retry.addEventListener('click',()=>search(false));
      list.replaceChildren(element('p','map-empty','연결을 확인한 후 다시 시도해주세요.'),retry);
      mobile.finished(0,true);
    } finally { if(request===sequence)list.setAttribute('aria-busy','false'); }
  }
  categoryNav.addEventListener('click',event=>{const button=event.target.closest('[data-category],[data-pick]');if(!button)return;if(button.dataset.pick)state.pick=state.pick?'':button.dataset.pick;else filters.select(state,'category',button.dataset.category||'');renderDetails();state.q=query.value.trim();search();});
  function updateFilterSummary(){
    const selected=filters.selectedFilters(state,taxonomy);
    document.getElementById('mapSheetReset').hidden=!selected.length&&!locationState.active;
    document.getElementById('mapReset').classList.toggle('is-empty',!selected.length&&!locationState.active);
  }
  function selectFilter(key,value){
    state.q=query.value.trim();
    if(key==='terms' && state.category==='food'){
      state.cuisine=filters.selectedCuisine(taxonomy,state);
      const allowed=filters.termsFor(taxonomy,'food',state.cuisine).map(t=>t.slug);
      state.terms=state.terms.filter(t=>allowed.includes(t));
    }
    filters.select(state,key,value);renderDetails();search();
  }
  for(const [node,key] of [[document.getElementById('mapRegions'),'region'],[document.getElementById('mapCompanions'),'companions'],[document.getElementById('mapFocus'),'focus'],[cuisineNav,'cuisine'],[detailNav,'terms']])node.addEventListener('click',event=>{
    const button=event.target.closest('[data-value]');if(button)selectFilter(key,button.dataset.value);
  });
  document.getElementById('mapSearch').addEventListener('submit',event=>{event.preventDefault();state.q=query.value.trim();search();});
  query.addEventListener('input',()=>{clearTimeout(debounce);debounce=setTimeout(()=>{state.q=query.value.trim();search('replace');},250);});
  document.getElementById('mapReset').addEventListener('click',()=>{locationState.resetRadius();mobile.updateLocation(locationState);Object.assign(state,filters.defaultState());query.value='';renderDetails();search();});
  addEventListener('popstate',()=>{const params=new URLSearchParams(location.search);focusedSlug=params.get('place')||'';Object.assign(state,filters.fromParams(params));query.value=state.q;renderDetails();search(false);});
  fitButton.addEventListener('click',()=>view?.fit());
  mobile.media.addEventListener('change',()=>{renderFilterRow();updateNotice();});
  document.getElementById('mapFilterApply').addEventListener('click',()=>{if(searchFailed)search(false);});
  renderDetails();search(false);
  root.JejunoKakao.load(workspace.dataset.kakaoKey).then(maps=>{
    view=createMapView(maps,document.getElementById('kakaoMap'),selectPlace,(place,select,image)=>makeStatusPin(place,select,document,image),{
      regionLabels:taxonomy.region_labels,onCluster:()=>clearSelection(false),
      makeCluster:(group,select)=>regions.makeRegionPin(group,select,document),
      makeCompactPin:(place,select)=>makeCompactPin(place,select,document),
      makePhotoCluster:(group,select,image)=>makePhotoCluster(group,select,document,image)
    });
    const initialSelection = state.selected;
    if (!searchFailed) render();
    else view.render([], locationState, centerOnLocation);
    if (initialSelection !== null && state.selected === null) selectPlace(initialSelection);
    new ResizeObserver(()=>view.resize()).observe(document.getElementById('kakaoMap'));
  }).catch(error=>{notice.hidden=false;notice.textContent=error.message;});
})(typeof window==='undefined'?globalThis:window);
