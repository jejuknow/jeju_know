const test=require('node:test');
const assert=require('node:assert/strict');
const filters=require('../static/place-search.js');
const {model}=require('../static/map-quick-filters.js');
const taxonomy={categories:[{id:1,slug:'food',name:'맛집'},{id:2,slug:'cafe',name:'카페'},{id:3,slug:'attraction',name:'가볼 곳'}],terms:[
  {id:10,parent_id:1,slug:'second',name:'관리자가 정한 첫 분류'},
  {id:11,parent_id:1,slug:'first',name:'다음 분류'},
  {id:12,parent_id:1,slug:'retired',name:'과거 분류',is_legacy:1},
  {id:20,parent_id:10,slug:'dish',name:'새 세부유형'},
  {id:21,parent_id:10,slug:'old-dish',name:'숨긴 세부유형',is_legacy:1},
  {id:30,parent_id:2,slug:'feature-b',name:'새 카페 특징'},
  {id:31,parent_id:2,slug:'feature-a',name:'다른 카페 특징'}]};
const labels=state=>model(state,taxonomy).map(item=>item.label);
test('no selection shows available categories and PICK, then a few active cuisines in DB order',()=>{
  const state=filters.defaultState();
  assert.deepEqual(labels(state),['전체','맛집','카페','가볼 곳','PICK']);
  const available={...taxonomy,categories:taxonomy.categories.slice(0,2)};
  assert.deepEqual(model(state,available).map(x=>x.label),['전체','맛집','카페','PICK']);
  filters.select(state,'category','food');
  assert.deepEqual(labels(state),['맛집','관리자가 정한 첫 분류','다음 분류']);
  const more={...taxonomy,terms:[...taxonomy.terms,...[1,2,3].map(n=>({parent_id:1,slug:'other'+n,name:'추가'+n}))]};
  assert.equal(model(state,more).length,4);
  filters.select(state,'category','attraction');
  assert.deepEqual(labels(state),['가볼 곳']);
});
test('only selected dishes appear and removing the parent clears its children',()=>{
  for(const params of ['category=food&detail=dish','category=food&cuisine=second&detail=dish']){
    const state=filters.fromParams(new URLSearchParams(params));
    assert.deepEqual(labels(state),['맛집','관리자가 정한 첫 분류','새 세부유형']);
    assert.equal(filters.params(state).toString(),params);
    assert.ok(model(state,taxonomy).every(item=>item.remove));
    const parent=model(state,taxonomy)[1];
    filters.removeFilter(state,parent.key,parent.value);
    assert.equal(filters.params(state).toString(),'category=food');
    filters.select(state,'cuisine','first');
    assert.deepEqual(labels(state),['맛집','다음 분류']);
  }
});
test('removing one cafe or PICK condition preserves other active FIND parameters',()=>{
  const state=filters.fromParams(new URLSearchParams('category=cafe&detail=feature-b,feature-a&region=애월&pick=current&companion=친구'));
  assert.deepEqual(labels(state),['애월','카페','새 카페 특징','다른 카페 특징','친구','PICK']);
  for(const item of model(state,taxonomy).filter(x=>x.key==='pick'||x.value==='feature-b')){
    filters.removeFilter(state,item.key,item.value);
  }
  assert.deepEqual(labels(state),['애월','카페','다른 카페 특징','친구']);
  filters.removeFilter(state,'category','cafe');
  assert.deepEqual(labels(state),['애월','친구']);
});
