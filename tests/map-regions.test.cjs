const {test}=require('node:test');
const assert=require('node:assert/strict');
const {groupRegions,makeRegionPin,packRegions}=require('../static/map-regions.js');
const {groupPhotos,layoutNames}=require('../static/map-regions.js');
const {photoPriority,makePhotoCluster}=require('../static/map.js');
const labels={stable_a:'바뀐 표시명',inactive:'보존된 비활성 지역',other:'기타'};
const place=(id,region,latitude=33.4,longitude=126.5)=>({id,region,latitude,longitude});

const thumbnail_url='/uploads/places/'+'f'.repeat(32)+'.webp?variant=marker';
const project=place=>({x:place.x,y:place.y});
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
test('representative uses a real thumbnail, then PICK, verification and stable input order',()=>{
 const records=[{id:7,source_type:'user'},{id:3,verification_status:'jejuno_verified'},
   {id:2,is_pick:true},{id:1,is_pick:true}].map(p=>({...p,x:10,y:15,thumbnail_url}));
 const leader=items=>groupPhotos(items,project,photoPriority,70)[0].representative.id;
 assert.equal(leader(records),2);
 assert.equal(leader(records.slice(0,2)),3);
 assert.equal(leader([records[0],{...records[2],thumbnail_url:''}]),7);
 assert.equal(leader(records.map(p=>({...p,thumbnail_url:''}))),2);
});
test('photo and highest status are independent for every filtered group',()=>{
 const user={source_type:'user',x:8,y:8,thumbnail_url};
 const users=Array.from({length:5},(_,i)=>({...user,id:i+1}));
 const verified={...user,id:6,verification_status:'jejuno_verified'};
 const pick={...user,id:8,is_pick:1};
 const all=[...users,verified,{...verified,id:7},pick];
 const cases=[
   [users,1,5,false,false,1],
   [[...users.slice(0,4),verified],6,5,false,true,2],
   [all,8,8,true,true,3],
   [[...users,verified,{...pick,thumbnail_url:''}],6,7,true,true,3],
   [[...users,{...pick,thumbnail_url:'https://example.org/test.jpg'}],1,6,true,false,3],
   [[...users,{...verified,thumbnail_url:''}],1,6,false,true,2]
 ];
 const before=JSON.stringify(cases);
 for(const [rows,id,count,hasPick,hasVerified,layer] of cases){
   for(const shift of [0,-123,912]){
     const groups=groupPhotos(rows,p=>({x:p.x+shift,y:p.y}),photoPriority,70);
     assert.equal(groups.length,1);
     const g=groups[0];
     assert.equal(g.representative.id,id);assert.equal(g.image,thumbnail_url);
     assert.deepEqual([g.places.length,g.hasPick,g.hasVerified,g.layer],[count,hasPick,hasVerified,layer]);
   }
 }
 assert.equal(JSON.stringify(cases),before);
});
test('cluster shows exactly N-1, safe accessible text and a single star for any included PICK',()=>{
 const doc={createElement:()=>({children:[],attributes:{},append(...nodes){this.children.push(...nodes);},
   setAttribute(k,v){this.attributes[k]=v;},addEventListener(k,v){this[k]=v;}})};
 for(const count of [2,5,8,12]){
  const representative={id:1,name:'<제주>',is_pick:true,thumbnail_url};
  const group={places:Array(count).fill(representative),representative,hasPick:true};
  let clicks=0;
  const pin=makePhotoCluster(group,()=>clicks++,doc).children[1];
  assert.equal(pin.children[1].textContent,'+'+(count-1));
  assert.equal(pin.attributes['data-count'],String(count));
  assert.ok(pin.attributes['aria-label'].includes('총 '+count+'곳'));
  assert.equal(pin.children[2].textContent,'★');pin.click();assert.equal(clicks,1);
  const other={...representative,id:2,is_pick:false,verification_status:'jejuno_verified',category_slug:'cafe',thumbnail_url:''};
  const fallback=makePhotoCluster({...group,representative:other},()=>{},doc).children[1];
  assert.equal(fallback.children.length,3);assert.equal(fallback.children[0].src,'/static/images/icons/icon-cafe.webp');
  assert.equal(fallback.children[2].textContent,'★');assert.match(fallback.attributes['aria-label'],/PICK 포함/);
  const plain=makePhotoCluster({...group,representative:other,hasPick:false},()=>{},doc).children[1];
  assert.equal(plain.children.length,2);assert.doesNotMatch(plain.attributes['aria-label'],/PICK/);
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
 assert.equal(pin.children[0].textContent,'<script>지역</script>');assert.equal(pin.children[1].textContent,'12곳');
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
