(function(root){
  'use strict';
  const {hasCoordinates}=typeof module!=='undefined'&&module.exports?require('./nearby.js'):root.JejuNearby;
  // Kakao levels decrease as the user zooms in. Nearby results already
  // describe one radius, so don't regroup them by region on a wide map.
  const REGION_LEVEL=9, PHOTO_CLUSTER_LEVEL=8, COMPACT_PLACE_LEVEL=6, PHOTO_PLACE_LEVEL=4;
  function markerMode(level,nearby=false){
    if(level>=REGION_LEVEL)return nearby?'compact-places':'regions';
    if(level>COMPACT_PLACE_LEVEL)return 'photo-clusters';
    return level>PHOTO_PLACE_LEVEL?'compact-places':'photo-places';
  }
  // Each leader is an actual place. Test adjacent cells too, so a grid edge
  // cannot split two neighbours. A member never extends a group's reach.
  function groupPhotos(places,project,photoPriority,spacing){
    const cells=new Map(),groups=[];
    // The first member anchors the group and supplies its own photo or icon.
    // A thumbnail only breaks ties within the same editorial tier.
    const sorted=places.map((place,index)=>({place,index,...photoPriority(place)}))
      .sort((a,b)=>b.layer-a.layer||Number(!!b.image)-Number(!!a.image)||
        a.index-b.index||Number(a.place.id)-Number(b.place.id));
    for(const {place,image,layer,hasPick,hasVerified} of sorted){
      const {x,y}=project(place),col=Math.floor(x/spacing),row=Math.floor(y/spacing);
      let nearest=null,distance=Infinity;
      for(let i=col-1;i<=col+1;i++)for(let j=row-1;j<=row+1;j++){
        const group=cells.get(i+':'+j);
        if(!group)continue;
        const dx=group.x-x,dy=group.y-y,d=dx*dx+dy*dy;
        if(Math.abs(dx)<spacing&&Math.abs(dy)<spacing&&d<distance){
          nearest=group;distance=d;
        }
      }
      if(nearest){
        nearest.places.push(place);
        nearest.hasPick ||= hasPick;
        nearest.hasVerified ||= hasVerified;
      }else{
        const group={x,y,representative:place,image,places:[place],layer,hasPick,hasVerified};
        cells.set(col+':'+row,group);groups.push(group);
      }
    }
    return groups;
  }

  const mapControls='.map-canvas-actions button,.map-canvas-actions a,.map-canvas-actions summary,.map-geo button,.map-geo summary,.nearby-dot';
  const overlaps=(a,b)=>a.left<b.right+3&&b.left<a.right+3&&a.top<b.bottom+3&&b.top<a.bottom+3;
  function layoutNames(pins,canvas){
    // Measure before writing. Keep active labels and reserve photo rectangles
    // even for pins whose own labels lose a collision.
    const entries=pins.filter(pin=>pin.node.isConnected).map(pin=>({
      pin,photo:pin.node.querySelector(pin.compact?'.map-compact-icon':'.map-pin-photo').getBoundingClientRect(),
      label:pin.node.querySelector(pin.compact?'.map-compact-label':'.map-pin-label').getBoundingClientRect()
    })).sort((a,b)=>b.pin.priority-a.pin.priority);
    if(entries.some(entry=>entry.pin.compact)){
      layoutCompact(entries,canvas);
      return;
    }
    const labels=[];
    for(const entry of entries){
      const {pin,label}=entry;
      const show=pin.active||(!labels.some(rect=>overlaps(rect,label))&&
        !entries.some(other=>other!==entry&&overlaps(other.photo,label)));
      if(show)labels.push(label);
      pin.node.setAttribute('data-show-label',String(show));
    }
  }

  // The icon never moves off its coordinate. Try both sides for the name,
  // then keep just the icon if there's room. Hidden boxes stay measurable.
  function layoutCompact(entries,canvas){
    const box=canvas.getBoundingClientRect();
    const obstacles=canvas.parentElement.querySelectorAll(mapControls+',.map-legend[open] ul,.map-selected:not([hidden])');
    const used=Array.from(obstacles,node=>node.getBoundingClientRect()).filter(r=>r.width&&r.height);
    const free=r=>!used.some(other=>overlaps(r,other));
    for(const {pin,photo,label} of entries){
      if(!pin.compact){
        // The selected place has already been promoted to a photo.
        used.push(photo,label);
        continue;
      }
      const onMap=photo.left>=box.left+3&&photo.right<=box.right-3&&photo.top>=box.top+4&&photo.bottom<=box.bottom-2;
      const left={left:photo.left-label.width,right:photo.right,top:photo.top,bottom:photo.bottom};
      const right={...left,left:photo.left,right:photo.right+label.width};
      const options=pin.hovered&&pin.node.dataset.side==='left'?[left,right]:[right,left];
      const full=onMap&&options.find(r=>r.left>=box.left+3&&r.right<=box.right-3&&free(r));
      const visible=onMap&&(full||free(photo));
      if(visible)used.push(full||photo);
      pin.node.setAttribute('data-crowded',String(!visible));
      pin.node.setAttribute('data-show-label',String(!!full));
      pin.node.setAttribute('data-side',full===left?'left':'right');
    }
  }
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
    const count=doc.createElement('span');count.className='map-region-count';count.textContent=String(group.count);
    button.append(label,count);
    const title=`${group.label}, 장소 ${group.count}곳. 확대해서 보기`;
    button.setAttribute('aria-label',title);button.title=title;button.addEventListener('click',select);
    anchor.append(line,button);return anchor;
  }
  // Layout labels in pixels, never change a region's geographic centroid.
  // At phone widths a few neighbouring regions need short leader lines.
  function packRegions(items,bounds,obstacles=[],edgesFirst=false){
    const placed=obstacles.map(item=>({...item,obstacle:true}));
    // On narrow maps the outermost pills have the least room to move.
    const edgeDistance=item=>Math.min(item.x,bounds.width-item.x);
    const order=edgesFirst ? (a,b)=>edgeDistance(a)-edgeDistance(b) : (a,b)=>a.x-b.x||a.y-b.y;
    for(const item of [...items].sort(order)){
      let best, fallback;
      const candidates=[{dx:0,dy:0}];
      for(let r=8;r<=160;r+=8)for(let i=0;i<16;i++)candidates.push({dx:Math.cos(i*Math.PI/8)*r,dy:Math.sin(i*Math.PI/8)*r});
      for(const {dx,dy} of candidates){
        const x=Math.max(item.width/2+4,Math.min(bounds.width-item.width/2-4,item.x+dx));
        const y=Math.max(item.height/2+4,Math.min(bounds.height-item.height/2-4,item.y+dy));
        const next={...item,x,y};
        if(edgesFirst && !fallback)fallback=next;
        if(!placed.some(p=>Math.abs(p.x-x)<(p.width+item.width)/2+4&&Math.abs(p.y-y)<(p.height+item.height)/2+4)){best=next;break;}
      }
      placed.push(best||fallback||item);
    }
    return placed.filter(item=>!item.obstacle);
  }
  function layoutClusters(nodes,canvas,photos=false){
    const box=canvas.getBoundingClientRect(),items=[];
    for(const node of nodes){
      if(!node.isConnected)continue;
      const rect=node.getBoundingClientRect(),button=node.querySelector('button');
      const x=rect.x-box.x,y=rect.y-box.y;
      if(x<0||y<0||x>box.width||y>box.height){
        if(photos)node.style.visibility='hidden';
        continue;
      }
      if(photos)node.style.visibility='';
      const height=button.offsetHeight;
      // Align the bottom of each photo with its location unless a control or
      // an individual pin covers it. A leader line marks any displacement.
      items.push({node,x,y:photos?y-height/2:y,anchorY:y,width:button.offsetWidth,height});
    }
    const controls=canvas.parentElement.querySelectorAll(mapControls+',.map-pin-photo');
    const obstacles=Array.from(controls,node=>{
      const r=node.getBoundingClientRect();return {x:r.x-box.x+r.width/2,y:r.y-box.y+r.height/2,width:r.width,height:r.height};
    }).filter(r=>r.width&&r.height&&r.x>=0&&r.x<=box.width&&r.y>=0&&r.y<=box.height);
    const compact=!photos&&canvas.hasAttribute('data-mobile');
    for(const item of packRegions(items,box,obstacles,compact)){
      const origin=items.find(p=>p.node===item.node),dx=item.x-origin.x,dy=item.y-origin.anchorY;
      item.node.style.setProperty('--cluster-x',`${dx}px`);item.node.style.setProperty('--cluster-y',`${dy}px`);
      const line=item.node.querySelector('.map-region-line');
      line.style.width=`${photos&&dx===0&&dy===-item.height/2?0:Math.hypot(dx,dy)}px`;line.style.transform=`rotate(${Math.atan2(dy,dx)}rad)`;
    }
  }
  const api={groupRegions,makeRegionPin,packRegions,layoutClusters,groupPhotos,layoutNames,markerMode,
    REGION_LEVEL,PHOTO_CLUSTER_LEVEL,COMPACT_PLACE_LEVEL,PHOTO_PLACE_LEVEL};
  if(typeof module!=='undefined'&&module.exports)module.exports=api;else root.MapRegions=api;
})(typeof window==='undefined'?globalThis:window);
