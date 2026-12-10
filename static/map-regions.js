(function(root){
  'use strict';
  const {hasCoordinates}=typeof module!=='undefined'&&module.exports?require('./nearby.js'):root.JejuNearby;
  // Measured production views: island level 10 (9 on wide screens),
  // Gujwa/Jocheon level 8. Keep the existing neighbourhood labels at level 4.
  const CLUSTER_LEVEL=9, PHOTO_LEVEL=8, LABEL_LEVEL=4;
  function groupRegions(places,labels={}){
    const groups=new Map();
    const other=Object.keys(labels).find(key=>labels[key]==='기타')??null;
    for(const place of places){
      if(!hasCoordinates(place))continue;
      const region=Object.hasOwn(labels,place.region)&&place.region?place.region:other;
      if(!groups.has(region))groups.set(region,{region,label:region===null?'기타':labels[region],places:[],latitude:0,longitude:0});
      const group=groups.get(region);
      group.places.push(place);group.latitude+=place.latitude;group.longitude+=place.longitude;
    }
    return Array.from(groups.values(),group=>({...group,count:group.places.length,
      latitude:group.latitude/group.places.length,longitude:group.longitude/group.places.length}));
  }
  function makeRegionPin(group,select,doc){
    const anchor=doc.createElement('div');anchor.className='map-region-anchor';
    const line=doc.createElement('span');line.className='map-region-line';line.setAttribute('aria-hidden','true');
    const button=doc.createElement('button');button.type='button';button.className='map-region-pin';
    button.setAttribute('data-region',group.region??'');button.setAttribute('data-count',String(group.count));
    const label=doc.createElement('span');label.className='map-region-name';label.textContent=group.label;
    const count=doc.createElement('span');count.className='map-region-count';count.textContent=`${group.count}곳`;
    button.append(label,count);
    const title=`${group.label}, 장소 ${group.count}곳. 확대해서 보기`;
    button.setAttribute('aria-label',title);button.title=title;button.addEventListener('click',select);
    anchor.append(line,button);return anchor;
  }
  // Layout labels in pixels, never change a region's geographic centroid.
  // At phone widths a few neighbouring regions need short leader lines.
  function packRegions(items,bounds,obstacles=[]){
    const placed=obstacles.map(item=>({...item,obstacle:true}));
    for(const item of [...items].sort((a,b)=>a.x-b.x||a.y-b.y)){
      let best;
      const candidates=[{dx:0,dy:0}];
      for(let r=8;r<=160;r+=8)for(let i=0;i<16;i++)candidates.push({dx:Math.cos(i*Math.PI/8)*r,dy:Math.sin(i*Math.PI/8)*r});
      for(const {dx,dy} of candidates){
        const x=Math.max(item.width/2+4,Math.min(bounds.width-item.width/2-4,item.x+dx));
        const y=Math.max(item.height/2+4,Math.min(bounds.height-item.height/2-4,item.y+dy));
        const next={...item,x,y};
        if(!placed.some(p=>Math.abs(p.x-x)<(p.width+item.width)/2+4&&Math.abs(p.y-y)<(p.height+item.height)/2+4)){best=next;break;}
      }
      placed.push(best||item);
    }
    return placed.filter(item=>!item.obstacle);
  }
  function layoutClusters(nodes,canvas){
    const box=canvas.getBoundingClientRect(),items=[];
    for(const node of nodes){
      if(!node.isConnected)continue;
      const rect=node.getBoundingClientRect(),button=node.querySelector('button');
      const x=rect.x-box.x,y=rect.y-box.y;
      if(x<0||y<0||x>box.width||y>box.height)continue;
      items.push({node,x,y,width:button.offsetWidth,height:button.offsetHeight});
    }
    const controls=canvas.parentElement.querySelectorAll('.map-canvas-actions button,.map-canvas-actions a,.map-canvas-actions summary,.map-geo button,.map-geo summary');
    const obstacles=Array.from(controls,node=>{
      const r=node.getBoundingClientRect();return {x:r.x-box.x+r.width/2,y:r.y-box.y+r.height/2,width:r.width,height:r.height};
    }).filter(r=>r.width&&r.height&&r.x>=0&&r.x<=box.width&&r.y>=0&&r.y<=box.height);
    for(const item of packRegions(items,box,obstacles)){
      const origin=items.find(p=>p.node===item.node),dx=item.x-origin.x,dy=item.y-origin.y;
      item.node.style.setProperty('--cluster-x',`${dx}px`);item.node.style.setProperty('--cluster-y',`${dy}px`);
      const line=item.node.querySelector('.map-region-line');
      line.style.width=`${Math.hypot(dx,dy)}px`;line.style.transform=`rotate(${Math.atan2(dy,dx)}rad)`;
    }
  }
  const api={groupRegions,makeRegionPin,packRegions,layoutClusters,CLUSTER_LEVEL,PHOTO_LEVEL,LABEL_LEVEL};
  if(typeof module!=='undefined'&&module.exports)module.exports=api;else root.MapRegions=api;
})(typeof window==='undefined'?globalThis:window);
