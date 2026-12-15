const {test}=require('node:test');
const assert=require('node:assert/strict');
const {hasCoordinates,placeStatus,cardPresentation,legendStatuses,makeStatusBadge,makeStatusPin,markerImage,categoryImage,createMapView}=require('../static/map.js');
const cardStatus=require('../static/place-card-status.js');
function fixture(boundsLevel=8){
 const calls={bounds:[],pans:[],overlays:[],clusters:[],centers:[],levels:[],events:{}};
 const sdk={
  event:{addListener(map,event,callback){calls.events[event]=callback;}},
  LatLng:class{constructor(lat,lng){this.lat=lat;this.lng=lng;}},
  LatLngBounds:class{constructor(){this.points=[];}extend(p){this.points.push(p);}},
  Map:class{constructor(canvas,options){this.center=options.center;this.level=options.level;calls.map=this;}setBounds(bounds){this.level=boundsLevel;calls.bounds.push(bounds.points);}setCenter(center){this.center=center;calls.centers.push(center);}getCenter(){return this.center;}panTo(point){calls.pans.push(point);}setLevel(level){this.level=level;calls.levels.push(level);}getLevel(){return this.level;}getProjection(){return {containerPointFromCoords:p=>({x:p.lng*10000,y:p.lat*10000})};}getBounds(){return {contain:point=>point.lng<126.5};}relayout(){}},
  CustomOverlay:class{constructor(options){Object.assign(this,options);(options.content.group?calls.clusters:calls.overlays).push(this);}setMap(map){this.map=map;}setZIndex(value){this.zIndex=value;}}
 };
 const selected=[];
 const view=createMapView(sdk,{},(id,fromMarker)=>selected.push([id,fromMarker]),(place,click)=>({place,click,attributes:{},events:{},loads:0,loadPhoto(){this.loads++;},addEventListener(event,handler){this.events[event]=handler;},setAttribute(key,value){this.attributes[key]=value;}}),{regionLabels:{a:'지역 A',b:'지역 B'},makeCluster:(group,click)=>({group,click}),makePhotoCluster:(group,click)=>({photoGroup:group,click})});
 return {calls,view,selected};
}
const cafe={id:1,latitude:33.4,longitude:126.3};
const food={id:2,latitude:33.5,longitude:126.6};
test('only real finite coordinate pairs become markers',()=>{
 for(const place of [{},{latitude:null,longitude:126},{latitude:'33',longitude:126},{latitude:NaN,longitude:126},{latitude:33,longitude:Infinity},{latitude:91,longitude:126}])assert.equal(hasCoordinates(place),false);
 assert.equal(hasCoordinates({latitude:0,longitude:0}),true);
 const {view,calls}=fixture();view.render([cafe,{id:3,latitude:null,longitude:null}]);
 assert.equal(calls.overlays.length,1);assert.equal(calls.levels[0],4);
});
test('changing filters reuses matching markers, removes others and refits bounds',()=>{
 const {view,calls}=fixture();view.render([cafe,food]);assert.equal(calls.bounds[0].length,2);
 view.render([food]);assert.equal(calls.overlays[0].map,null);assert.ok(calls.overlays[1].map);assert.equal(calls.overlays.length,2);
 view.render([]);assert.equal(calls.overlays[1].map,null);assert.equal(calls.overlays.length,2);
});
test('list selection pans and highlights; marker selection calls list callback',()=>{
 const {view,calls,selected}=fixture();view.render([cafe,food]);view.select(2);
 assert.equal(calls.pans[0].lat,33.5);assert.equal(calls.overlays[1].content.attributes['aria-pressed'],'true');assert.equal(calls.overlays[0].content.attributes['aria-pressed'],'false');
 calls.overlays[0].content.click();assert.deepEqual(selected,[[1,true]]);
 view.select(null);assert.equal(calls.overlays[1].content.attributes['aria-pressed'],'false');
});
test('resize preserves center without repeating fit; missing coordinates do not pan',()=>{
 const {view,calls}=fixture();view.render([cafe,food]);view.resize();view.resize();assert.equal(calls.bounds.length,1);
 view.select(999);assert.equal(calls.pans.length,0);view.fit();assert.equal(calls.bounds.length,2);
});

test('first Jeju view tolerates an outlier but explicit fit and every marker retain it',()=>{
 const {view,calls}=fixture();
 const local=Array.from({length:10},(_,i)=>({...cafe,id:i+1,longitude:126.3+i*.01}));
 view.render([]);view.render([...local,{...food,id:99,longitude:123.49}]);
 assert.equal(calls.overlays.length,11);assert.equal(calls.bounds[0].length,10);
 view.fit();assert.equal(calls.bounds[1].length,11);
 view.select(99);assert.equal(calls.pans[0].lng,123.49);
});

test('zoom and idle update labels/photos without rebuilding overlays or accumulating listeners',()=>{
 const {view,calls}=fixture();view.render([cafe,food]);
 const [a,b]=calls.overlays;
 assert.equal(a.content.attributes['data-show-label'],'false');
 assert.ok(a.content.loads);assert.equal(b.content.loads,0,'off-screen photos wait');
 calls.map.level=4;calls.events.zoom_changed();
 assert.equal(b.content.attributes['data-show-label'],'true');
 calls.map.level=8;calls.events.idle();
 assert.equal(b.content.attributes['data-show-label'],'false');
 b.content.events.pointerenter({pointerType:'touch'});
 assert.equal(b.content.attributes['data-show-label'],'false');
 b.content.events.pointerenter({pointerType:'mouse'});
 assert.equal(b.content.attributes['data-show-label'],'true');assert.ok(b.zIndex>a.zIndex);
 view.select(2);b.content.events.pointerleave();
 assert.equal(b.content.attributes['data-show-label'],'true');assert.ok(b.content.loads);
 a.content.events.pointerenter({pointerType:'mouse'});assert.ok(b.zIndex>a.zIndex);
 view.select(null);assert.equal(b.content.attributes['data-show-label'],'false');
 for(let i=0;i<20;i++){calls.events.idle();calls.events.zoom_changed();}
 assert.equal(calls.overlays.length,2);assert.equal(Object.keys(calls.events).length,2);
 view.render([{...cafe,name:'변경된 이름'},food]);assert.equal(calls.overlays.length,3);
 assert.equal(a.map,null);assert.ok(b.map);
});

test('photo source is a small local derivative, with category fallback on missing/failed photos',()=>{
 const doc={createElement:()=>({events:{},addEventListener(k,v){this.events[k]=v;}})};
 const url='/uploads/places/'+'a'.repeat(32)+'.webp?variant=marker';
 const img=markerImage({category_slug:'cafe',thumbnail_url:url},doc);
 assert.equal(img.src,'/static/images/icons/icon-cafe.webp');
 img.loadPhoto();assert.equal(img.src,url);img.events.error();
 assert.equal(img.src,'/static/images/icons/icon-cafe.webp');img.loadPhoto();
 assert.equal(img.src,'/static/images/icons/icon-cafe.webp','do not retry broken image');
 img.events.error();assert.equal(img.hidden,true,'no fallback error loop');
 for(const thumbnail_url of ['https://example.com/huge.jpg','javascript:alert(1)',url.replace('?variant=marker','')]){
  const image=markerImage({thumbnail_url,category_slug:'food'},doc);image.loadPhoto();
  assert.equal(image.src,'/static/images/icons/icon-restaurant.webp');
 }
 assert.equal(categoryImage({category_slug:'attraction'}),'/static/images/icons/icon-map.webp');
});

test('island uses region clusters only; zoom removes inactive layers and retains one listener per event',()=>{
 const {view,calls}=fixture(10);
 const places=[{...cafe,region:'a'},{...food,region:'b'},{...food,id:3,longitude:126.7,region:'a'},{id:4,region:'a'}];
 view.render(places);
 assert.equal(calls.overlays.length,0,'no photo DOM at first island view');
 assert.deepEqual(calls.clusters.map(c=>c.content.group.count),[2,1]);
 assert.ok(calls.clusters.every(c=>c.map));
 const cluster=calls.clusters[0];cluster.content.click();
 assert.equal(calls.map.level,8);assert.equal(calls.bounds.at(-1).length,2);
 assert.equal(calls.overlays.length,3);assert.ok(calls.clusters.every(c=>!c.map));
 assert.ok(calls.overlays.every(p=>p.map&&p.content.attributes['data-show-label']==='false'));
 calls.map.level=4;calls.events.zoom_changed();
 assert.ok(calls.overlays.every(p=>p.content.attributes['data-show-label']==='true'));
 for(let i=0;i<20;i++){
  calls.map.level=10;calls.events.zoom_changed();calls.events.idle();
  assert.ok(calls.overlays.every(p=>!p.map));assert.ok(calls.clusters.every(c=>c.map));
  calls.map.level=8;calls.events.zoom_changed();
 }
 assert.equal(calls.overlays.filter(p=>p.map).length,3);assert.equal(calls.clusters.length,2);assert.equal(Object.keys(calls.events).length,2);
 view.render(places);assert.equal(calls.clusters[0],cluster);
 view.render([places[1]]);assert.ok(calls.clusters.filter(c=>c.map).length===0);assert.equal(calls.map.level,4);
 view.fit();assert.equal(calls.map.level,4);
 view.render([]);assert.ok([...calls.overlays,...calls.clusters].every(c=>!c.map));
});

test('single-place cluster, region filter, selection and fit-all preserve intended camera modes',()=>{
 const {view,calls}=fixture(10),places=[{...cafe,region:'a'},{...food,region:'b'}];
 view.render(places);calls.clusters[1].content.click();assert.equal(calls.map.level,4);assert.equal(calls.centers.at(-1).lng,food.longitude);
 view.render(places,undefined,false,{region:'a'});assert.equal(calls.map.level,8);
 view.fit();assert.equal(calls.map.level,10);assert.ok(calls.clusters.every(c=>c.map));
 view.select(1);assert.equal(calls.map.level,4);assert.equal(calls.pans.at(-1).lng,cafe.longitude);
 assert.equal(calls.overlays.find(p=>p.map&&p.content.place.id===1).content.attributes['data-show-label'],'true');
});

test('photo cluster zooms to its own members, switches to names, and never duplicates a list selection',()=>{
 const {view,calls}=fixture(8);
 const close={...cafe,id:3,longitude:126.301};
 const active=()=>calls.overlays.filter(o=>o.map);
 view.render([cafe,food,close]);
 const cluster=active().find(o=>o.content.photoGroup);
 assert.deepEqual(cluster.content.photoGroup.places.map(p=>p.id),[1,3]);
 assert.equal(active().length,2);
 cluster.content.click();
 assert.equal(calls.bounds.at(-1).length,2);
 assert.ok(calls.map.level<8);
 view.select(3);
 assert.equal(calls.map.level,4);
 assert.equal(active().length,3);
 assert.equal(active().find(o=>o.content.place.id===3).content.attributes['aria-pressed'],'true');
 assert.ok(active().every(o=>o.content.attributes['data-show-label']==='true'));
 calls.map.level=8;calls.events.zoom_changed();calls.events.idle();
 assert.equal(active().length,2);
 view.render([cafe,food]);assert.ok(active().every(o=>o.content.place));
 view.render([]);assert.equal(active().length,0);
});

test('coincident overlays keep selected > mouse or keyboard > PICK > verified > user after zoom',()=>{
 const {view,calls}=fixture(8);
 const places=[{...cafe,source_type:'user'},{...cafe,id:2,verification_status:'jejuno_verified'},
   {...cafe,id:3,is_pick:true}];
 const active=()=>calls.overlays.filter(o=>o.map);
 const zoom=level=>{calls.map.level=level;calls.events.zoom_changed();calls.events.idle();};
 const levels=()=>active().map(o=>o.zIndex);
 view.render(places);
 for(let i=0;i<3;i++){
   assert.deepEqual(levels(),[3]);
   assert.equal(active()[0].content.photoGroup.representative.id,3);
   zoom(4);assert.deepEqual(levels(),[1,2,3]);
   const [user,verified]=active().map(o=>o.content);
   user.events.pointerenter({pointerType:'touch'});assert.deepEqual(levels(),[1,2,3]);
   view.select(1);verified.events.pointerenter({pointerType:'mouse'});
   assert.deepEqual(levels(),[6,5,3]);assert.equal(user.attributes['data-show-label'],'true');
   verified.events.pointerleave();view.select(3);assert.deepEqual(levels(),[1,2,6]);
   assert.equal(user.attributes['aria-pressed'],'false');
   user.matches=()=>false;user.events.focus();assert.deepEqual(levels(),[1,2,6]);
   user.matches=()=>true;user.events.focus();assert.deepEqual(levels(),[5,2,6]);
   user.events.blur();zoom(8);
 }
 assert.equal(Object.keys(calls.events).length,2);
});
test('the Kakao overlay moves to the leader even when only a lower tier has a photo',()=>{
 const {view,calls}=fixture(8);
 const regular={...cafe,thumbnail_url:'/uploads/places/'+'b'.repeat(32)+'.webp?variant=marker'};
 const other={id:2,latitude:33.402,longitude:126.303};
 for(const [status,z] of [[{},1],[{is_pick:true},3],[{verification_status:'jejuno_verified'},2],[{},1]]){
   view.render([regular,{...other,...status}]);
   const leader=z===1?regular:other;
   calls.events.idle();
   const active=calls.overlays.filter(o=>o.map);
   assert.equal(active.length,1);assert.equal(active[0].zIndex,z);
   assert.equal(active[0].content.photoGroup.hasPick,z===3);
   assert.equal(active[0].content.photoGroup.representative.id,leader.id);
   assert.deepEqual([active[0].position.lat,active[0].position.lng],[leader.latitude,leader.longitude]);
   assert.equal(active[0].content.photoGroup.image,leader.thumbnail_url||'');
 }
});

test('nearby radius mode keeps photos even when the radius bounds need a wide level',()=>{
 const {view,calls}=fixture(10);
 // locationLayer.mark has a separate DOM dot; the layer is covered by browser QA.
 // Omit the optional dot point here while still exercising radius framing.
 const oldDocument=global.document;
 global.document={createElement:()=>({setAttribute(){}})};
 try{
  view.render([cafe,food],{active:true,point:{latitude:33.4,longitude:126.5}});
  assert.ok(calls.clusters.every(c=>!c.map));
  const photos=calls.overlays.filter(o=>o.content.place);
  assert.equal(photos.length,2);assert.ok(photos.every(o=>o.map));
  calls.map.level=12;calls.events.zoom_changed();assert.ok(photos.every(o=>o.map));
 }finally{global.document=oldDocument;}
});

test('current monthly PICK takes priority over explicit verification, independently of category',()=>{
 for(const category of ['food','cafe','attraction']){
  assert.equal(placeStatus({category,is_pick:true,verification_status:'jejuno_verified'}).key,'pick');
  assert.equal(placeStatus({category,is_pick:false,verification_status:'jejuno_verified'}).key,'verified');
 }
 assert.equal(placeStatus({is_pick:1}).key,'pick');
 assert.equal(placeStatus({is_pick:0,source_type:'user'}).key,'user_submitted');
});

test('authorship, missing status and community confirmation never imply editorial verification',()=>{
 for(const source_type of ['admin','jejuno','user',undefined]){
  for(const verification_status of ['unverified','community_confirmed','unknown',undefined]){
   assert.equal(placeStatus({source_type,verification_status}).style,'unverified');
  }
 }
 assert.equal(placeStatus({source_type:'user',status_label:'검토 대기'}).label,'사용자 등록');
 assert.equal(placeStatus({source_type:'jejuno',status_label:'JEJU_KNOW 등록'}).key,'default');
 assert.equal(placeStatus({verification_status:'unknown'}).label,'일반 장소');
 for(const place of [{},{source_type:''},{source_type:'admin'},{submitted_by_user_id:10},{status_label:'사용자 등록'}]){
  assert.notEqual(placeStatus(place).label,'사용자 등록','missing provenance must never imply user submission');
 }
});

test('eight provenance/priority cases keep generic places badge-free without changing review workflow',()=>{
 const cases=[
  [{source_type:'user',verification_status:'unverified',status_label:'검토 대기'},'user_submitted','사용자 등록'],
  [{source_type:'user',verification_status:'jejuno_verified'},'verified','JEJU_KNOW 확인'],
  [{source_type:'user',verification_status:'jejuno_verified',is_pick:true},'pick','JEJU_KNOW PICK'],
  [{source_type:'jejuno',verification_status:'jejuno_verified'},'verified','JEJU_KNOW 확인'],
  [{source_type:'jejuno',verification_status:'unverified'},'default','일반 장소'], // admin
  [{source_type:'jejuno',verification_status:'unverified',admin_import_note:'CSV'},'default','일반 장소'],
  [{source_type:'jejuno',is_pick:true},'pick','JEJU_KNOW PICK'], // CSV PICK
  [{verification_status:'unverified'},'default','일반 장소']
 ];
 for(const [place,key,label]of cases){
  const original=JSON.stringify(place),marker=placeStatus(place);
  assert.equal(marker.key,key);assert.equal(marker.label,label);
  const view=cardPresentation({...place,is_new:true,opening_label:'2026년 11월 오픈'});
  assert.deepEqual(cardStatus.entries(view).map(s=>s.label),key==='default'?['NEW']:[label,'NEW']);
  assert.equal(view.opening_label,'2026년 11월 오픈');
  assert.equal(JSON.stringify(place),original,'presentation must not alter source/workflow data');
 }
});

test('legend only explains user, verified and PICK; defaults never imply member submission',()=>{
 const places=[{...cafe,source_type:'jejuno'},{...food},{id:3,source_type:'user'}];
 assert.deepEqual(legendStatuses(places).map(s=>s.label),['사용자 등록','JEJU_KNOW 확인','JEJU_KNOW PICK']);
 assert.deepEqual(legendStatuses([{source_type:'jejuno'}]).map(s=>s.key),['user_submitted','verified','pick']);
 assert.notEqual(placeStatus(places[0]).symbol,placeStatus({source_type:'user'}).symbol);
});

test('marker and card share status, with accessible text and a distinct symbol for each status',()=>{
 const doc={createElement:tag=>({tag,children:[],append(...children){this.children.push(...children);},attributes:{},events:{},setAttribute(k,v){this.attributes[k]=v;},addEventListener(k,v){this.events[k]=v;}})};
 for(const data of [{source_type:'user'},{verification_status:'jejuno_verified'},{is_pick:true,verification_status:'jejuno_verified'}]){
  const place={name:'<img onerror=alert(1)>',...data},status=placeStatus(place);
  let clicks=0;
  const pin=makeStatusPin(place,()=>clicks++,doc),badge=makeStatusBadge(place,doc);
  assert.ok(pin.className.includes(`map-status--${status.style}`));
  assert.ok(badge.className.includes(`map-status--${status.style}`));
  assert.equal(pin.attributes['data-marker-type'],status.key);
  assert.equal(pin.children[0].textContent,place.name);
  assert.equal(pin.children[1].children.length,status.key==='user_submitted'?1:2);
  if(status.key!=='user_submitted')assert.equal(pin.children[1].children[1].textContent,status.symbol);
  assert.equal(pin.children[1].attributes['aria-hidden'],'true');
  assert.equal(badge.textContent,`${status.symbol} ${status.label}`);
  assert.ok(pin.attributes['aria-label'].includes(status.label));
  assert.equal(pin.innerHTML,undefined);
  assert.equal(pin.attributes['aria-pressed'],'false');
  const originalClass=pin.className;pin.setAttribute('aria-pressed','true');assert.equal(pin.className,originalClass);
  pin.events.click();assert.equal(clicks,1);
 }
});
