const {test}=require('node:test');
const assert=require('node:assert/strict');
const {groupRegions,makeRegionPin,packRegions}=require('../static/map-regions.js');
const labels={stable_a:'바뀐 표시명',inactive:'보존된 비활성 지역',other:'기타'};
const place=(id,region,latitude=33.4,longitude=126.5)=>({id,region,latitude,longitude});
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
