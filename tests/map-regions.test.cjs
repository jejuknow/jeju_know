const {test}=require('node:test');
const assert=require('node:assert/strict');
const {groupRegions,makeRegionPin,packRegions}=require('../static/map-regions.js');
const {groupPhotos,layoutNames,markerMode}=require('../static/map-regions.js');
const {photoPriority,makePhotoCluster}=require('../static/map.js');
const labels={stable_a:'바뀐 표시명',inactive:'보존된 비활성 지역',other:'기타'};
const place=(id,region,latitude=33.4,longitude=126.5)=>({id,region,latitude,longitude});

const thumbnail_url='/uploads/places/'+'f'.repeat(32)+'.webp?variant=marker';
const project=place=>({x:place.x,y:place.y});
test('island, photo groups, neighbourhood names and close photos use distinct levels',()=>{
 assert.deepEqual([11,10,9,8,7,6,5,4,3,2,1].map(level=>markerMode(level)),[
  'regions','regions','regions','photo-clusters','photo-clusters','compact-places','compact-places',
  'photo-places','photo-places','photo-places','photo-places'
 ]);
 assert.equal(markerMode(6,true),'compact-places');
 assert.equal(markerMode(9,true),'compact-places');
});
test('compact names try both sides, prefer editorial priority and never cover a selection',()=>{
 const rect=(left,width)=>({left,right:left+width,top:20,bottom:50,width,height:30});
 const canvas={getBoundingClientRect:()=>({left:0,top:0,right:360,bottom:200}),parentElement:{querySelectorAll:()=>[]}};
 function pin(priority,x,compact=true){
  return {priority,compact,node:{isConnected:true,querySelector:s=>({
   getBoundingClientRect:()=>rect(x,s.includes('label')?70:30)
  }),setAttribute(k,v){this[k]=v;}}};
 }
 const regular=pin(1,8),checked=pin(2,45),pick=pin(3,45),edge=pin(1,325),other=pin(1,150);
 const pins=[regular,checked,pick,edge,other];
 layoutNames(pins,canvas);
 assert.equal(pick.node['data-show-label'],'true');
 assert.equal(checked.node['data-crowded'],'true');
 assert.equal(regular.node['data-crowded'],'false');
 assert.equal(regular.node['data-show-label'],'false');
 assert.equal(edge.node['data-side'],'left');
 assert.equal(other.node['data-show-label'],'true');
 layoutNames([regular,checked],canvas);
 assert.equal(checked.node['data-show-label'],'true');
 layoutNames([...pins,pin(6,45,false)],canvas);
 assert.equal(pick.node['data-crowded'],'true');
});
test('photo groups cross cell and region boundaries without chaining or losing distant results',()=>{
 const data=[{id:1,x:-1,y:70,region:'a'},{id:2,x:1,y:69,region:'b'},
   {id:3,x:70,y:69,region:'b'},{id:4,x:10000,y:-5000,region:'c'}];
 const ids=groups=>groups.map(g=>g.places.map(p=>p.id));
 const before=JSON.stringify(data);
 const groups=groupPhotos(data,project,photoPriority,70);
 assert.deepEqual(ids(groups),[[1,2],[3],[4]]);
 assert.deepEqual(ids(groupPhotos(data,p=>({x:p.x+178,y:p.y-239}),photoPriority,70)),ids(groups));
 assert.deepEqual(ids(groupPhotos(data.filter(p=>p.region==='b'),project,photoPriority,70)),[[2,3]]);
 assert.equal(JSON.stringify(data),before);
});
const user={id:10,source_type:'user',category_slug:'food',x:3,y:6,thumbnail_url};
const verified={...user,id:9,verification_status:'jejuno_verified',x:21,y:26,
 thumbnail_url:thumbnail_url.replace('ff','aa')};
const pick={...verified,id:8,is_pick:true,x:36,y:41,category_slug:'cafe',
 thumbnail_url:thumbnail_url.replace('ff','bb')};
const noPhoto=place=>({...place,thumbnail_url:''});
for(const [scenario,rows,leader] of [
 ['verified over user with photos',[user,verified],verified],
 ['verified without photo over user with photo',[user,noPhoto(verified)],noPhoto(verified)],
 ['PICK over verified and user with photos',[user,verified,pick],pick],
 ['PICK without photo over verified with photo',[verified,noPhoto(pick)],noPhoto(pick)],
 ['photo first within verified',[{...noPhoto(verified),id:1,x:0},verified],verified],
 ['filtered order before lower ID within verified',[verified,{...verified,id:1,x:55}],verified],
 ['photo first within regular places',[{...noPhoto(user),id:1,x:56},user],user],
 ['photo then filtered order with PICK filter',[{...noPhoto(pick),id:1},pick,{...pick,id:2}],pick],
 ['untrusted thumbnail still leaves PICK in charge',[user,{...pick,thumbnail_url:'https://example.org/test.jpg'}],noPhoto(pick)]
]){
 test('cluster leader: '+scenario,()=>{
   const before=JSON.stringify(rows);
   for(const shift of [0,-123,912]){
     const groups=groupPhotos(rows,p=>({x:p.x+shift,y:p.y-shift}),photoPriority,70);
     assert.equal(groups.length,1);
     const g=groups[0];
     assert.equal(g.representative.id,leader.id);
     assert.deepEqual([g.x,g.y,g.image],[leader.x+shift,leader.y-shift,leader.thumbnail_url]);
     assert.equal(g.places.length,rows.length);
     assert.equal(g.hasPick,rows.some(p=>!!p.is_pick));
     assert.equal(g.hasVerified,rows.some(p=>p.verification_status==='jejuno_verified'));
     assert.equal(g.layer,photoPriority(leader).layer);
   }
   assert.equal(JSON.stringify(rows),before);
 });
}
test('only the leader supplies the cluster image, fallback icon and single status badge',()=>{
 const doc={createElement:()=>({children:[],attributes:{},append(...nodes){this.children.push(...nodes);},
   setAttribute(k,v){this.attributes[k]=v;},addEventListener(k,v){this[k]=v;}})};
 for(const [leader,symbol,style,label,src] of [
   [pick,'★','pick','JEJU_KNOW PICK',pick.thumbnail_url],
   [noPhoto(pick),'★','pick','JEJU_KNOW PICK','/static/images/icons/icon-cafe.webp'],
   [verified,'✓','verified','JEJU_KNOW 확인',verified.thumbnail_url],
   [noPhoto(verified),'✓','verified','JEJU_KNOW 확인','/static/images/icons/icon-restaurant.webp'],
   [user,'','','',user.thumbnail_url]
 ]){
   for(const count of [2,5,8,12]){
     const rows=[{...leader,name:'<제주>'},...Array.from({length:count-1},(_,i)=>({...user,id:100+i}))];
     const [group]=groupPhotos(rows,project,photoPriority,70);
     let clicks=0;
     const button=makePhotoCluster(group,()=>clicks++,doc).children[1];
     button.loadPhoto();
     assert.equal(button.attributes['data-place-id'],String(leader.id));
     assert.equal(button.children[0].src,src);
     assert.equal(button.children[1].textContent,'+'+(count-1));
     assert.equal(button.attributes['data-count'],String(count));
     assert.ok(button.attributes['aria-label'].includes('총 '+count+'곳'));
     const badges=button.children.slice(2);
     assert.deepEqual(badges.map(b=>b.textContent),symbol?[symbol]:[]);
     if(symbol){
       assert.equal(badges[0].className,'map-pin-badge map-status--'+style);
       assert.ok(button.attributes['aria-label'].includes(label));
     }else assert.doesNotMatch(button.attributes['aria-label'],/PICK|확인/);
     button.click();assert.equal(clicks,1);
   }
 }
});
test('overlapping names prefer PICK then active labels, leaving distant names visible',()=>{
 function pin(priority,x){
  return {priority,node:{isConnected:true,querySelector:selector=>({getBoundingClientRect:()=>({
   left:x,right:x+85,top:selector==='.map-pin-label'?0:40,bottom:selector==='.map-pin-label'?25:94
  })}),setAttribute(k,v){this[k]=v;}}};
 }
 const normal=pin(1,0),pick=pin(3,60),far=pin(1,300);
 const visible=()=>[normal,pick,far].map(p=>p.node['data-show-label']);
 layoutNames([normal,pick,far]);assert.deepEqual(visible(),['false','true','true']);
 normal.priority=6;normal.active=true;layoutNames([normal,pick,far]);assert.deepEqual(visible(),['true','false','true']);
});
test('taxonomy values group once, display labels include inactive, coordinates and counts use only supplied results',()=>{
 const data=[place(1,'stable_a'),place(2,'stable_a',33.6,126.7),place(3,'inactive'),place(4,null),place(5,'unknown'),place(6,'other'),place(7,'stable_a',null)];
 const before=JSON.stringify(data),groups=groupRegions(data,labels);
 assert.deepEqual(groups.map(g=>[g.region,g.label,g.count]),[['stable_a','바뀐 표시명',2],['inactive','보존된 비활성 지역',1],['other','기타',3]]);
 assert.equal(groups[0].latitude,33.5);assert.equal(groups[0].longitude,126.6);
 assert.equal(groups.reduce((n,g)=>n+g.count,0),6);
 assert.equal(JSON.stringify(data),before);
 assert.deepEqual(groupRegions(data.filter(p=>[2,3,7].includes(p.id)),labels).map(g=>g.count),[1,1]);
 assert.deepEqual(groupRegions([],labels),[]);
 assert.equal(groupRegions([place(1,'unknown')],{}).at(0).label,'기타');
});
test('cluster exposes plain name and count with accessible keyboard button, never photos or status',()=>{
 const doc={createElement:tag=>({tag,attributes:{},children:[],append(...c){this.children.push(...c)},setAttribute(k,v){this.attributes[k]=v},addEventListener(k,v){this[k]=v}})};
 let clicked=0;
 const pin=makeRegionPin({region:'stable_a',label:'<script>지역</script>',count:12},()=>clicked++,doc).children[1];
 assert.equal(pin.tag,'button');assert.equal(pin.type,'button');assert.equal(pin.children.length,2);
 assert.equal(pin.children[0].textContent,'<script>지역</script>');assert.equal(pin.children[1].textContent,'12');
 assert.equal(pin.attributes['data-count'],'12');assert.ok(pin.attributes['aria-label'].includes('장소 12곳'));
 assert.equal(pin.innerHTML,undefined);pin.click();assert.equal(clicked,1);
});
test('nearby labels stay readable and inside a 320px map without changing geographic input',()=>{
 const items=Array.from({length:12},(_,i)=>({key:i,x:25+i*22,y:200+(i%3)*20,width:i===5?72:52,height:44}));
 const controls=[{x:280,y:180,width:72,height:80}];
 const before=JSON.stringify(items),packed=packRegions(items,{width:320,height:495},controls);
 assert.equal(JSON.stringify(items),before);assert.equal(packed.length,12);
 for(const p of packed){
  assert.ok(p.x-p.width/2>=0&&p.x+p.width/2<=320);
  for(const q of [...packed.filter(q=>q!==p),...controls])assert.ok(Math.abs(p.x-q.x)>=(p.width+q.width)/2+3.9||Math.abs(p.y-q.y)>=(p.height+q.height)/2+3.9);
 }
});
test('compact island pills leave room for both coasts and the 5km control at 320px',()=>{
 const items=[[145,139,91],[203,136],[152,244,94],[262,128],[40,214],[97,155],
   [55,181],[80,242],[293,163],[54,246],[257,204],[218,229]]
   .map(([x,y,width=62])=>({x,y,width,height:44}));
 const controls=[[32,32],[84,32],[288,32],[288,84],[273,136,75]]
   .map(([x,y,width=44])=>({x,y,width,height:44}));
 const packed=packRegions(items,{width:320,height:358},controls,true);
 assert.equal(packed.length,items.length);
 for(const p of packed){
   assert.ok(p.x>=p.width/2&&p.x+p.width/2<=320&&p.y>=22&&p.y+22<=358);
   for(const q of [...controls,...packed]){
     if(p!==q)assert.ok(Math.abs(p.x-q.x)>=(p.width+q.width)/2||Math.abs(p.y-q.y)>=44);
   }
 }
});
