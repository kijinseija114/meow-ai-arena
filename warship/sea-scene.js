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
      const [u,v] = flat(x-this.centerX,y-this.centerY,z);
      return [this.w/2 + u*this.scale, this.h*this.anchorY + v*this.scale];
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
      for (let i=0; i<1100; i++) {
        const x=noise(i,19)*map.size,y=noise(i,85)*map.size;
        const [sx,sy]=this.point(x,y), dx=(.001+noise(i,4)*.007)*map.size*scale;
        line(ctx,[sx,sy],[sx+dx,sy+dx*.08],i%4 ? "#E6F9E72B" : "#4D9DA833", Math.max(.45,.001*map.size*scale));
      }
      for (let g=10000;g<map.size;g+=10000) {
        line(ctx,this.point(0,g),this.point(map.size,g),"#F4FFED31",1);
        line(ctx,this.point(g,0),this.point(g,map.size),"#F4FFED31",1);
      }
      ctx.restore();
    }
    scaleBar(ctx) {
      // Keep the scale legible as a follow camera moves between overview and close-up.
      const metres=[1000,2000,5000,10000].filter(m=>m*this.scale<this.w*.18).at(-1) || 1000;
      const length=metres*this.scale, sx=16, sy=this.h-19;
      ctx.save();
      ctx.fillStyle="#F1FAF1E3"; ctx.fillRect(sx-5,sy-20,length+10,25);
      line(ctx,[sx,sy],[sx+length,sy],"#477177",1.5);
      for (const x of [sx,sx+length]) line(ctx,[x,sy-4],[x,sy+1],"#477177",1.5);
      ctx.fillStyle="#365D63"; ctx.font="10px Consolas, monospace"; ctx.fillText(metres/1000+" km",sx,sy-7);
      ctx.restore();
    }
    prepare(map,focus,zoom) {
      const {ctx,w,h,dpr} = canvasSize(this.canvas);
      this.w=w; this.h=h; this.map=map;
      this.centerX=this.centerY=map.size/2; this.anchorY=.51;
      this.scale=Math.min((w*.95)/(map.size*(sa+ca)),(h*.83)/(map.size*(sa+ca)*sp));
      const key=[map.name,map.size,w,h,dpr].join("/");
      if (this.key!==key) {
        this.key=key;
        this.sky=ctx.createLinearGradient(0,0,w*.3,h);
        this.sky.addColorStop(0,"#DEF0EA"); this.sky.addColorStop(.55,"#D9E9E5"); this.sky.addColorStop(1,"#BFD8D9");
        this.back=document.createElement("canvas");
        this.back.width=this.canvas.width; this.back.height=this.canvas.height;
        const b=this.back.getContext("2d"); b.scale(dpr,dpr); this.background(b);
        this.waves=Array.from({length:280},(_,i)=>({
          x:noise(i,5)*map.size, y:noise(i,7)*map.size, width:(.004+noise(i,13)*.014)*map.size,
          phase:noise(i,22), rate:.17+noise(i,34)*.14,
        }));
        // Islands never move. Cache their RGBA sprites for depth sorting with ships.
        this.islands=map.islands.map((island,i)=>{
          const [x,y]=this.point(island.x,island.y);
          const pad=Math.ceil(island.radius*this.scale*2.2+5);
          const detail=Math.min(3,dpr*1.75);
          const sprite=document.createElement("canvas"); sprite.width=sprite.height=Math.ceil(pad*2*detail);
          const ic=sprite.getContext("2d"); ic.scale(detail,detail); ic.translate(pad-x,pad-y);
          this.drawIsland(ic,island,i);
          return {x:island.x,y:island.y,draw:()=>{
            const [sx,sy]=this.point(island.x,island.y), span=pad*this.zoom;
            if (sx+span>=0 && sx-span<=this.w && sy+span>=0 && sy-span<=this.h) {
              ctx.drawImage(sprite,sx-span,sy-span,span*2,span*2);
            }
          }};
        });
      }
      this.zoom=zoom;
      if (focus) {
        this.centerX=focus.x; this.centerY=focus.y; this.anchorY=.62; this.scale*=zoom;
      }
      return ctx;
    }
    surface(ctx,seconds) {
      ctx.save(); polygon(ctx,this.corners(0)); ctx.clip();
      ctx.lineCap="round";
      for (const wave of this.waves) {
        const phase=(seconds*wave.rate+wave.phase)%1;
        const crest=Math.sin(phase*Math.PI);
        const [x,y]=this.point(wave.x+phase*wave.width*.8,wave.y+phase*wave.width*.22);
        const length=wave.width*this.scale*(.4+.6*crest);
        if (x+length<0 || x-length>this.w || y+length<0 || y-length>this.h) continue;
        ctx.globalAlpha=crest*crest*.55;
        ctx.beginPath(); ctx.moveTo(x-length*.5,y);
        ctx.bezierCurveTo(x-length*.27,y-length*.17,x+length*.16,y+length*.02,x+length*.5,y-length*.12);
        ctx.lineWidth=Math.max(.7,length*.06); ctx.strokeStyle="#EFFFF3"; ctx.stroke();
        line(ctx,[x-length*.23,y+length*.08],[x+length*.05,y+length*.05],"#519EA68C",ctx.lineWidth);
      }
      // Surf breaks along each shoal and dissolves before the next crest arrives.
      for (const [i,island] of this.map.islands.entries()) {
        const [x,y]=this.point(island.x,island.y);
        for (let n=0;n<3;n++) {
          const phase=(seconds*.2+i*.31+n/3)%1;
          const r=island.radius*this.scale*(1.03+phase*.38);
          ctx.globalAlpha=Math.sin(phase*Math.PI)*.60;
          ctx.beginPath(); ctx.ellipse(x,y,r,r*sp,0,Math.PI*(.05+.17*n),Math.PI*(.92+.13*n));
          ctx.strokeStyle="#EDFFF4"; ctx.lineWidth=Math.max(.8,r*.023); ctx.stroke();
        }
      }
      ctx.restore();
    }
    wake(ctx,trail,seconds) {
      if (trail.length<2) return;
      const speed=Math.hypot(trail[0].vx,trail[0].vy);
      if (speed<20) return;
      const sides=[[],[]];
      let distance=0;
      for (let i=0;i<trail.length;i++) {
        const s=trail[i], v=Math.hypot(s.vx,s.vy);
        if (v<15) break;
        if (i) distance+=Math.hypot(s.x-trail[i-1].x,s.y-trail[i-1].y);
        const dx=s.vx/v, dy=s.vy/v;
        const half=s.radius*.75+distance*.19;
        for (let side=0;side<2;side++) {
          const offset=(side?1:-1)*half;
          sides[side].push(this.point(s.x-dy*offset,s.y+dx*offset));
        }
      }
      if (sides[0].length<2) return;
      ctx.save();
      for (let i=1;i<sides[0].length;i++) {
        const strength=1-i/(sides[0].length+1);
        const l=sides[0][i], r=sides[1][i];
        ctx.globalAlpha=strength*.35;
        polygon(ctx,[sides[0][i-1],l,r,sides[1][i-1]],"#DDF6EF");
        ctx.globalAlpha=strength*(.6+.22*Math.sin(i*2-seconds*3));
        for (const points of sides) line(ctx,points[i-1],points[i],"#E9FFF3",Math.max(1,this.scale*78));
        const drift=.5+.31*Math.sin(i*3.1+seconds*1.6);
        const px=l[0]+(r[0]-l[0])*drift, py=l[1]+(r[1]-l[1])*drift;
        const width=Math.max(1,this.scale*185);
        line(ctx,[px,py],[px+width,py-width*.15],"#F4FFF3",Math.max(.8,width*.38));
      }
      ctx.restore();
    }
    ship(ctx,s,ghost,seconds) {
      const [x,y]=this.point(s.x,s.y);
      const unit=this.scale*this.map.size*.0058;
      this.ring(ctx,s.x,s.y,unit/this.scale*8,ghost?"#DDEAE685":"#236D752A",0);
      ctx.save();
      if (ghost) ctx.globalAlpha=.43;
      const bob = ghost ? 0 : Math.sin(seconds*1.25+s.seat)*unit*.3;
      model(ctx,s.kind,s.seat,x,y+bob,unit,s.heading);
      ctx.restore();
      const label=(s.seat===0?"A":"B") + " · " + s.kind.toUpperCase() + (ghost?" 虚影":"");
      ctx.save(); ctx.font="600 11px Consolas, sans-serif";
      const ww=ctx.measureText(label).width+10, top=y-unit*17-17;
      ctx.fillStyle=ghost?"#5E7375":team[s.seat]; ctx.fillRect(x-ww/2,top,ww,16);
      ctx.fillStyle="#FFFFFF"; ctx.textAlign="center"; ctx.fillText(label,x,top+12); ctx.restore();
    }
    projectile(ctx,p,seconds) {
      const dir=Math.atan2(p.vy,p.vx), torp=p.ammo==="TORP";
      const speed=Math.max(1,Math.hypot(p.vx,p.vy)), vzRatio=p.vz/speed;
      const end=this.point(p.x,p.y,p.z);
      const tail=torp?2200:1200, dx=Math.cos(dir)*tail,dy=Math.sin(dir)*tail;
      if (torp) {
        ctx.save();
        for (let i=0;i<9;i++) {
          const age=(i/9+seconds*.52+p.id*.11)%1;
          const spread=Math.sin(i*3.8+p.id)*age*150;
          const x=p.x-dx*age-Math.sin(dir)*spread, y=p.y-dy*age+Math.cos(dir)*spread;
          ctx.globalAlpha=1-age;
          this.ring(ctx,x,y,65+age*100,"#F3FFF3",Math.max(.9,this.scale*36));
        }
        ctx.restore();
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
    render(replay,frame,contacts,shots,view,effects,trails,seconds,focus,zoom) {
      const ctx=this.prepare(replay.map,focus,zoom);
      ctx.fillStyle=this.sky; ctx.fillRect(0,0,this.w,this.h);
      const [cx,cy]=this.point(replay.map.size/2,replay.map.size/2);
      ctx.drawImage(this.back,cx-this.w*.5*zoom,cy-this.h*.51*zoom,this.w*zoom,this.h*zoom);
      this.surface(ctx,seconds);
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
        this.drawVisibility(ctx,contacts[view],replay.detection[view]);
      }
      for (const trail of trails) this.wake(ctx,trail,seconds);
      const objects=[...this.islands];
      for (let i=0;i<2;i++) {
        const ghost=view>=0 && i!==view && !frame.visible[view];
        const s=contacts[i];
        if (s && s.hp>0) objects.push({x:s.x,y:s.y,draw:()=>this.ship(ctx,s,ghost,seconds)});
      }
      for (const p of shots) objects.push({x:p.x,y:p.y,z:p.z,draw:()=>this.projectile(ctx,p,seconds)});
      objects.sort((a,b)=>flat(a.x,a.y,a.z)[2]-flat(b.x,b.y,b.z)[2]);
      for (const obj of objects) obj.draw();
      for (const {event,age} of effects) {
        if (event.type!=="hit" && event.type!=="splash") continue;
        ctx.save(); ctx.globalAlpha=1-age;
        this.ring(ctx,event.x,event.y,350+age*2100,event.type==="hit"?"#FFDA8E":"#ECFBF5",2);
        ctx.restore();
      }
      this.scaleBar(ctx);
    }
  }
  window.WarshipScene={SeaScene,portrait};
})();
