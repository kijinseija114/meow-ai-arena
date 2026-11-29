/* Offline orthographic renderer. The character faces are exported from Boomerang's voxkit. */
(() => {
  "use strict";
  const az = 0.25, pitch = 0.62;
  const ca = Math.cos(az), sa = Math.sin(az), sp = Math.sin(pitch), cp = Math.cos(pitch);
  const team = ["#087083", "#aa4937"];
  const shadeCache = new Map();

  function shade(hex, brightness) {
    const key = hex + Math.round(brightness * 60);
    if (!shadeCache.has(key)) {
      const c = parseInt(hex.slice(1), 16);
      const channels = [c >> 16, c >> 8 & 255, c & 255].map(v => Math.min(255, Math.round(v * brightness)));
      shadeCache.set(key, "rgb(" + channels.join(",") + ")");
    }
    return shadeCache.get(key);
  }
  function flat(x, y, z = 0) {
    const back = -sa*x + ca*y;
    return [ca*x + sa*y, -sp*back - cp*z, -cp*back + sp*z];
  }
  function polygon(ctx, points, fill, stroke, width = 1) {
    ctx.beginPath();
    points.forEach(([x,y], i) => i ? ctx.lineTo(x,y) : ctx.moveTo(x,y));
    ctx.closePath();
    if (fill) { ctx.fillStyle = fill; ctx.fill(); }
    if (stroke) { ctx.strokeStyle = stroke; ctx.lineWidth = width; ctx.stroke(); }
  }
  function line(ctx, a, b, color, width) {
    ctx.beginPath(); ctx.moveTo(a[0],a[1]); ctx.lineTo(b[0],b[1]);
    ctx.strokeStyle = color; ctx.lineWidth = width; ctx.stroke();
  }
  function model(ctx, kind, seat, x, y, scale, heading) {
    const mesh = window.WARSHIP_MODELS[kind][seat];
    const rad = (heading + 90) * Math.PI / 180, co = Math.cos(rad), si = Math.sin(rad);
    const faces = [];
    // Depth and lighting use the same rigid transform as the waterline anchor.
    for (const [dir, plane, u, v, w, h, ci] of mesh.quads) {
      const axis = Math.floor(dir / 2), sign = dir % 2 === 0 ? 1 : -1;
      const nx = axis === 0 ? co*sign : axis === 1 ? -si*sign : 0;
      const ny = axis === 0 ? si*sign : axis === 1 ? co*sign : 0;
      const nz = axis === 2 ? sign : 0;
      if (sa*cp*nx - ca*cp*ny + sp*nz <= 0.0001) continue;
      const verts = [[u,v],[u+w,v],[u+w,v+h],[u,v+h]].map(([a,b]) => {
        const [lx,ly,z] = axis === 0 ? [plane,a,b] : axis === 1 ? [a,plane,b] : [a,b,plane];
        return flat(lx*co - ly*si, lx*si + ly*co, z);
      });
      const light = .85 + .24 * Math.max(0, -.45*nx - .55*ny + .7*nz);
      faces.push({depth:verts.reduce((s,p)=>s+p[2],0), verts, color:shade(mesh.palette[ci], light)});
    }
    faces.sort((a,b)=>a.depth-b.depth);
    ctx.save(); ctx.translate(x,y); ctx.scale(scale,scale);
    ctx.lineJoin = "round";
    for (const f of faces) polygon(ctx, f.verts, f.color, f.color, .35/scale);
    ctx.restore();
  }
  function noise(a,b) {
    const n = Math.sin(a*127.1 + b*311.7)*43758.5453;
    return n - Math.floor(n);
  }
  function canvasSize(canvas) {
    const w = Math.round(canvas.clientWidth), h = Math.round(canvas.clientHeight);
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    if (canvas.width !== Math.round(w*dpr) || canvas.height !== Math.round(h*dpr)) {
      canvas.width = Math.round(w*dpr); canvas.height = Math.round(h*dpr);
    }
    const ctx = canvas.getContext("2d");
    ctx.setTransform(dpr,0,0,dpr,0,0);
    return {ctx,w,h,dpr};
  }
  function portrait(canvas, kind, seat) {
    const {ctx,w,h} = canvasSize(canvas);
    ctx.clearRect(0,0,w,h);
    model(ctx,kind,seat,w*.5,h*.83,Math.min(w/27,h/21),-65);
  }
  class SeaScene {
    constructor(canvas) { this.canvas = canvas; this.key = ""; }
    point(x,y,z=0) {
      const [u,v] = flat(x-this.map.size/2,y-this.map.size/2,z);
      return [this.w/2 + u*this.scale, this.h*.51 + v*this.scale];
    }
    corners(inset, z=0) {
      const high = this.map.size-inset;
      return [[inset,inset],[high,inset],[high,high],[inset,high]].map(([x,y]) => this.point(x,y,z));
    }
    ring(ctx, x, y, rx, color, thickness=1) {
      const [sx,sy] = this.point(x,y);
      ctx.beginPath(); ctx.ellipse(sx,sy,rx*this.scale,rx*this.scale*sp,0,0,Math.PI*2);
      if (thickness) { ctx.strokeStyle=color; ctx.lineWidth=thickness; ctx.stroke(); }
      else { ctx.fillStyle=color; ctx.fill(); }
    }
    cube(ctx,x,y,z,w,d,h,c) {
      const at = (i,j,k) => this.point(x+i*w,y+j*d,z+k*h);
      const low = at(0,0,0), a=at(0,0,1), b=at(1,0,1), e=at(1,1,1), f=at(0,1,1);
      polygon(ctx,[a,b,at(1,0,0),low],shade(c,.82));
      polygon(ctx,[b,e,at(1,1,0),at(1,0,0)],shade(c,.65));
      polygon(ctx,[a,b,e,f],c);
    }
    drawIsland(ctx, island, index) {
      const {x,y,radius:r} = island, step=r/3.7, tiles=[];
      for (let i=-4;i<=4;i++) for (let j=-4;j<=4;j++) {
        const dist = Math.hypot(i+.5,j+.5)/3.7;
        if (dist>1) continue;
        const n = noise(i+index*4,j);
        const height = (1 + Math.floor(Math.max(0,1-dist)*3 + n*.7))*step*.64;
        tiles.push({i,j,n,dist,height,depth:flat(i,j)[2]});
      }
      tiles.sort((a,b)=>a.depth-b.depth);
      for (const {i,j,n,dist,height} of tiles) {
        const xx=x+i*step, yy=y+j*step;
        const beach = dist>.79, hill = dist<.28;
        const surface = beach ? ["#DDC895","#EAD8AF"] : hill ? ["#94A77C","#A9AF8A"] : ["#89AA7C","#9BC18B"];
        this.cube(ctx,xx,yy,-80,step+20,step+20,height,surface[n>.45?1:0]);
        if (!beach && n>.77) {
          this.cube(ctx,xx+step*.4, yy+step*.4, height-80, step*.18,step*.18,step*.7,"#816C54");
          this.cube(ctx,xx+step*.08, yy+step*.08, height+step*.45, step*.83,step*.83,step*.84,"#4D826E");
          this.cube(ctx,xx+step*.24, yy+step*.24, height+step*1.22, step*.52,step*.52,step*.6,"#64957A");
        } else if (beach && n>.8) {
          this.cube(ctx,xx+step*.24, yy+step*.34, height-80, step*.55,step*.4,step*.3,"#BEC2AA");
        }
      }
    }
    background(ctx) {
      const {w,h,map,scale} = this;
      const sky = ctx.createLinearGradient(0,0,w*.3,h);
      sky.addColorStop(0,"#DEF0EA"); sky.addColorStop(.55,"#D9E9E5"); sky.addColorStop(1,"#BFD8D9");
      ctx.fillStyle=sky; ctx.fillRect(0,0,w,h);
      const deck=this.corners(0), base=this.corners(0,-2300), crust=this.corners(0,-1450);
      ctx.save(); ctx.shadowColor="#3C727759"; ctx.shadowBlur=w*.027; ctx.shadowOffsetY=h*.023;
      polygon(ctx,base,"#8AB9B6"); ctx.restore();
      polygon(ctx,[deck[0],deck[1],base[1],base[0]],"#609B9E");
      polygon(ctx,[deck[1],deck[2],base[2],base[1]],"#4C838B");
      polygon(ctx,[deck[0],deck[1],crust[1],crust[0]],"#78BABB");
      polygon(ctx,[deck[1],deck[2],crust[2],crust[1]],"#589CA6");
      const sea=ctx.createLinearGradient(0,h*.1,w,h*.85);
      sea.addColorStop(0,"#ACDBD6"); sea.addColorStop(.48,"#7FBFC2"); sea.addColorStop(1,"#63A8AF");
      polygon(ctx,deck,sea,"#B5DAD4",1);
      ctx.save(); ctx.clip();
      for (const i of map.islands) {
        for (const [factor,fill] of [[1.63,"#B3D9C75E"],[1.33,"#C8E6CC8F"],[1.15,"#E1EAD5A6"]]) {
          this.ring(ctx,i.x,i.y,i.radius*factor,fill,0);
        }
      }
      for (let i=0; i<2400; i++) {
        const x=noise(i,19)*map.size,y=noise(i,85)*map.size;
        const [sx,sy]=this.point(x,y), dx=(110+noise(i,4)*780)*scale;
        line(ctx,[sx,sy],[sx+dx,sy+dx*.08],i%4 ? "#E6F9E737" : "#4D9DA83B", Math.max(.7,200*scale));
      }
      for (let g=10000;g<map.size;g+=10000) {
        line(ctx,this.point(0,g),this.point(map.size,g),"#F4FFED31",1);
        line(ctx,this.point(g,0),this.point(g,map.size),"#F4FFED31",1);
      }
      ctx.restore();
      // The engraved scale bar stays in screen space; its length uses map metres.
      const length=10000*scale, sx=16, sy=h-19;
      line(ctx,[sx,sy],[sx+length,sy],"#477177",1.5);
      for (const x of [sx,sx+length]) line(ctx,[x,sy-4],[x,sy+1],"#477177",1.5);
      ctx.fillStyle="#365D63"; ctx.font="10px Consolas, monospace"; ctx.fillText("10 km",sx,sy-7);
    }
    prepare(map) {
      const {ctx,w,h,dpr} = canvasSize(this.canvas);
      this.w=w; this.h=h; this.map=map;
      this.scale=Math.min((w*.95)/(map.size*(sa+ca)),(h*.83)/(map.size*(sa+ca)*sp));
      const key=[map.name,w,h,dpr].join("/");
      if (this.key!==key) {
        this.key=key;
        this.back=document.createElement("canvas");
        this.back.width=this.canvas.width; this.back.height=this.canvas.height;
        const b=this.back.getContext("2d"); b.scale(dpr,dpr); this.background(b);
        // Islands never move. Cache their RGBA sprites for depth sorting with ships.
        this.islands=map.islands.map((island,i)=>{
          const [x,y]=this.point(island.x,island.y);
          const pad=Math.ceil(island.radius*this.scale*2.2+5);
          const sprite=document.createElement("canvas"); sprite.width=sprite.height=Math.ceil(pad*2*dpr);
          const ic=sprite.getContext("2d"); ic.scale(dpr,dpr); ic.translate(pad-x,pad-y);
          this.drawIsland(ic,island,i);
          return {x:island.x,y:island.y,draw:()=>ctx.drawImage(sprite,x-pad,y-pad,pad*2,pad*2)};
        });
      }
      return ctx;
    }
    ship(ctx,s,ghost,tick) {
      const [x,y]=this.point(s.x,s.y);
      const unit=this.scale*640;
      const angle=s.heading*Math.PI/180;
      const moving=Math.hypot(s.vx,s.vy)>18;
      if (!ghost && moving) {
        for (let i=0;i<5;i++) {
          const d=800+i*620;
          this.ring(ctx,s.x-Math.cos(angle)*d,s.y-Math.sin(angle)*d,750+i*190,"#E1F3E5A0",1);
        }
      }
      this.ring(ctx,s.x,s.y,unit/this.scale*8,ghost?"#DDEAE685":"#236D752A",0);
      ctx.save();
      if (ghost) ctx.globalAlpha=.43;
      const bob = ghost ? 0 : Math.sin(tick*.024+s.seat)*unit*.3;
      model(ctx,s.kind,s.seat,x,y+bob,unit,s.heading);
      ctx.restore();
      const label=(s.seat===0?"A":"B") + " · " + s.kind.toUpperCase() + (ghost?" 虚影":"");
      ctx.save(); ctx.font="600 11px Consolas, sans-serif";
      const ww=ctx.measureText(label).width+10, top=y-unit*17-17;
      ctx.fillStyle=ghost?"#5E7375":team[s.seat]; ctx.fillRect(x-ww/2,top,ww,16);
      ctx.fillStyle="#FFFFFF"; ctx.textAlign="center"; ctx.fillText(label,x,top+12); ctx.restore();
    }
    projectile(ctx,p) {
      const dir=Math.atan2(p.vy,p.vx), torp=p.ammo==="TORP";
      const speed=Math.max(1,Math.hypot(p.vx,p.vy)), vzRatio=p.vz/speed;
      const end=this.point(p.x,p.y,p.z);
      const tail=torp?1900:1200, dx=Math.cos(dir)*tail,dy=Math.sin(dir)*tail;
      if (torp) {
        for (let i=1;i<=5;i++) this.ring(ctx,p.x-dx*i/5,p.y-dy*i/5,125+i*35,"#F5FFEE",1.3);
      } else {
        const start=this.point(p.x-dx,p.y-dy,Math.max(0,p.z-tail*vzRatio));
        line(ctx,start,end,p.ammo==="HE"?"#F75F3F":"#FCFFF4",3);
      }
      const r=Math.max(130,1.35/this.scale);
      this.cube(ctx,p.x-r,p.y-r,p.z,2*r,2*r,r*1.6,torp?"#365A60":p.ammo==="HE"?"#E19A53":"#8F9EA2");
    }
    drawVisibility(ctx, observer, radius) {
      const boundary=[];
      for (let i=0;i<240;i++) {
        const angle=2*Math.PI*i/240, dx=Math.cos(angle), dy=Math.sin(angle);
        let distance=radius;
        for (const island of this.map.islands) {
          const x=island.x-observer.x,y=island.y-observer.y;
          const along=x*dx+y*dy, across=x*dy-y*dx;
          if (along<=0 || Math.abs(across)>island.radius) continue;
          const first=along-Math.sqrt(island.radius**2-across**2);
          distance=Math.min(distance,Math.max(0,first));
        }
        boundary.push(this.point(observer.x+distance*dx,observer.y+distance*dy));
      }
      ctx.save(); polygon(ctx,this.corners(0)); ctx.clip();
      ctx.beginPath();
      for (const points of [this.corners(0),boundary]) {
        points.forEach(([x,y],i)=>i?ctx.lineTo(x,y):ctx.moveTo(x,y)); ctx.closePath();
      }
      ctx.fillStyle="#355D7552"; ctx.fill("evenodd");
      polygon(ctx,boundary,null,"#B3ECE1",1.4); ctx.restore();
    }
    render(replay,frame,ships,shots,view,effects) {
      const ctx=this.prepare(replay.map);
      ctx.drawImage(this.back,0,0,this.w,this.h);
      if (frame.zone>0) {
        ctx.save(); polygon(ctx,this.corners(0)); ctx.clip();
        ctx.beginPath();
        for (const pts of [this.corners(0),this.corners(frame.zone)]) {
          pts.forEach(([x,y],i)=>i?ctx.lineTo(x,y):ctx.moveTo(x,y)); ctx.closePath();
        }
        ctx.fillStyle="#667C9F50"; ctx.fill("evenodd");
        ctx.setLineDash([5,4]); polygon(ctx,this.corners(frame.zone),null,"#FFF3C9",1.5); ctx.restore();
      }
      if (view>=0 && Number.isFinite(replay.detection?.[view])) {
        this.drawVisibility(ctx,ships[view],replay.detection[view]);
      }
      const objects=[...this.islands];
      for (let i=0;i<2;i++) {
        const ghost=view>=0 && i!==view && !frame.visible[view];
        const s=ghost?frame.ghosts[view]:ships[i];
        if (s && s.hp>0) objects.push({x:s.x,y:s.y,draw:()=>this.ship(ctx,s,ghost,frame.tick)});
      }
      for (const p of shots) objects.push({x:p.x,y:p.y,z:p.z,draw:()=>this.projectile(ctx,p)});
      objects.sort((a,b)=>flat(a.x,a.y,a.z)[2]-flat(b.x,b.y,b.z)[2]);
      for (const obj of objects) obj.draw();
      for (const {event,age} of effects) {
        if (event.type!=="hit" && event.type!=="splash") continue;
        ctx.save(); ctx.globalAlpha=1-age;
        this.ring(ctx,event.x,event.y,350+age*2100,event.type==="hit"?"#FFDA8E":"#ECFBF5",2);
        ctx.restore();
      }
    }
  }
  window.WarshipScene={SeaScene,portrait};
})();
