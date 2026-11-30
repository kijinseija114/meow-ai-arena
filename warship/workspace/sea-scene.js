/* Offline orthographic renderer. The character faces are exported from Boomerang's voxkit. */
(() => {
  "use strict";
  const az = 0.25, pitch = 0.62;
  const ca = Math.cos(az), sa = Math.sin(az), sp = Math.sin(pitch), cp = Math.cos(pitch);
  const team = ["#087083","#aa4937","#6C5B98","#526F3F","#A76B2F","#476DA2","#A65383","#487A67",
                "#7B604B","#4C6073","#967853","#804E63","#3B698B","#7C762F","#9B564C","#626296"];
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
  function model(ctx, kind, seat, x, y, scale, heading, tilt=0, roll=0) {
    const mesh = window.WARSHIP_MODELS[kind][seat%2];
    const rad = (heading + 90) * Math.PI / 180, co = Math.cos(rad), si = Math.sin(rad);
    const ct=Math.cos(tilt),st=Math.sin(tilt),cr=Math.cos(roll),sr=Math.sin(roll);
    const basis=[[co*cr-si*st*sr,si*cr+co*st*sr,-ct*sr],[-si*ct,co*ct,st],
                 [co*sr+si*st*cr,si*sr-co*st*cr,ct*cr]];
    const faces = [];
    // Depth and lighting use the same rigid transform as the waterline anchor.
    for (const [dir, plane, u, v, w, h, ci] of mesh.quads) {
      const axis = Math.floor(dir / 2), sign = dir % 2 === 0 ? 1 : -1;
      const [nx,ny,nz]=basis[axis].map(v=>v*sign);
      if (sa*cp*nx - ca*cp*ny + sp*nz <= 0.0001) continue;
      const verts = [[u,v],[u+w,v],[u+w,v+h],[u,v+h]].map(([a,b]) => {
        const [lx,ly,z] = axis === 0 ? [plane,a,b] : axis === 1 ? [a,plane,b] : [a,b,plane];
        const world=basis[0].map((v,i)=>v*lx+basis[1][i]*ly+basis[2][i]*z);
        return flat(...world);
      });
      const light = .85 + .24 * Math.max(0, -.45*nx - .55*ny + .7*nz);
      const paint=mesh.palette[ci];
      const accent=seat>1 && ["#157786","#207889","#CD6546","#C45341"].includes(paint);
      faces.push({depth:verts.reduce((s,p)=>s+p[2],0), verts, color:shade(accent?team[seat%team.length]:paint, light)});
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
    constructor(canvas) {
      this.canvas=canvas; this.key=""; this.controlsInset=0; this.planeSprites=new Map();
      this.reducedMotion=window.matchMedia?.("(prefers-reduced-motion: reduce)");
    }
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
      const cliff=island.kind==="cliff" || island.kind==="coast";
      const coral=island.kind==="coral", harbor=island.kind==="harbor";
      for (let i=-4;i<=4;i++) for (let j=-4;j<=4;j++) {
        const dist = Math.hypot(i+.5,j+.5)/3.7;
        if (dist>1) continue;
        const n = noise(i+index*4,j);
        const tiers=1+Math.floor(Math.max(0,1-dist)*(cliff?5:3)+n*.7);
        const height = tiers*step*(coral ? .15 : cliff ? .91 : harbor ? .32 : .64);
        tiles.push({i,j,n,dist,height,depth:flat(i,j)[2]});
      }
      tiles.sort((a,b)=>a.depth-b.depth);
      for (const {i,j,n,dist,height} of tiles) {
        const xx=x+i*step, yy=y+j*step;
        const beach = dist>.79, hill = dist<.28;
        const surface = coral ? (beach?["#DBE5BD","#EFDFC1"]:["#E1B99D","#CD9985"]) :
          cliff ? (beach?["#ABB7A5","#AFB8B4"]:hill?["#839E84","#90AB8D"]:["#8A9A92","#A3ADA0"]) :
          beach ? ["#DDC895","#EAD8AF"] : hill ? ["#94A77C","#A9AF8A"] : ["#89AA7C","#9BC18B"];
        const base=-step*.07;
        this.cube(ctx,xx,yy,base,step*1.015,step*1.015,height,surface[n>.45?1:0]);
        if (harbor || coral) continue;
        if (!beach && n>.77) {
          this.cube(ctx,xx+step*.4, yy+step*.4, height+base, step*.18,step*.18,step*.7,"#816C54");
          this.cube(ctx,xx+step*.08, yy+step*.08, height+step*.45, step*.83,step*.83,step*.84,"#4D826E");
          this.cube(ctx,xx+step*.24, yy+step*.24, height+step*1.22, step*.52,step*.52,step*.6,"#64957A");
        } else if (beach && n>.8) {
          this.cube(ctx,xx+step*.24, yy+step*.34, height+base, step*.55,step*.4,step*.3,"#BEC2AA");
        }
      }
      if (harbor) {
        // The quay, parallel wharves and tiled roofs all belong to the exterior island.
        this.cube(ctx,x-r*.61,y-r*.64,0,r*1.14,r*.27,r*.12,"#AB9E85");
        for (const dx of [-.42,.03,.41]) this.cube(ctx,x+r*dx,y-r*.91,0,r*.075,r*.30,r*.09,"#917F6A");
        for (const dx of [-.47,-.12,.24]) {
          this.cube(ctx,x+r*dx,y-r*.32,r*.11,r*.26,r*.23,r*.18,"#E2CCAD");
          this.cube(ctx,x+r*(dx-.02),y-r*.34,r*.29,r*.30,r*.27,r*.045,"#A96D56");
        }
        this.cube(ctx,x+r*.47,y-r*.59,r*.12,r*.10,r*.10,r*.33,"#ECE8CE");
        this.cube(ctx,x+r*.46,y-r*.60,r*.45,r*.12,r*.12,r*.065,"#AF5A47");
      }
    }
    background(ctx) {
      const {w,h,map} = this;
      ctx.fillStyle=this.seaColor; ctx.fillRect(0,0,w,h);
      const [ox,oy]=this.point(0,0), tile=this.scale*map.size*.34;
      ctx.save(); ctx.translate(ox,oy); ctx.scale(tile/256,tile/256);
      ctx.fillStyle=this.ripples; ctx.fillRect(-ox*256/tile,-oy*256/tile,w*256/tile,h*256/tile);
      ctx.restore();
      for (const i of this.land) {
        const reef=i.kind==="coral";
        for (const [factor,fill] of [[reef?1.9:1.47,reef?"#86DECE91":"#B3D9C75E"],[1.25,"#C8E6CC8F"],[1.11,"#E1EAD5A6"]]) {
          this.ring(ctx,i.x,i.y,i.radius*factor,fill,0);
        }
      }
      for (let g=10000;g<map.size;g+=10000) {
        line(ctx,this.point(0,g),this.point(map.size,g),"#F4FFED31",1);
        line(ctx,this.point(g,0),this.point(g,map.size),"#F4FFED31",1);
      }
    }
    navigationBoundary(ctx) {
      ctx.save();
      polygon(ctx,this.corners(0),null,"#427F87",2.1);
      ctx.setLineDash([7,5]); polygon(ctx,this.corners(0),null,"#DCF7E9",1.2);
      ctx.restore();
    }
    scaleBar(ctx) {
      // Keep the scale legible as a follow camera moves between overview and close-up.
      const metres=[1000,2000,5000,10000].filter(m=>m*this.scale<this.w*.18).at(-1) || 1000;
      const length=metres*this.scale, sx=16, sy=this.h-19-this.controlsInset;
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
      if (this.key!==key || this.cachedMap!==map) {
        this.key=key;
        this.cachedMap=map;
        this.seaColor=ctx.createLinearGradient(0,h*.1,w,h*.85);
        this.seaColor.addColorStop(0,"#ACDBD6"); this.seaColor.addColorStop(.52,"#7FBFC2"); this.seaColor.addColorStop(1,"#61A8B0");
        const texture=document.createElement("canvas"); texture.width=texture.height=256;
        const tc=texture.getContext("2d");
        for (let i=0;i<175;i++) {
          const x=noise(i,19)*256, y=noise(i,85)*256, dx=1+noise(i,4)*5;
          line(tc,[x,y],[x+dx,y+dx*.09],i%4?"#E6F9E748":"#4D9DA844",.8);
        }
        this.ripples=ctx.createPattern(texture,"repeat");
        const outer=map.scenery ?? [[-.15,.68,.115,"coast"],[.24,1.15,.115,"harbor"],
          [1.15,.18,.13,"island"],[.72,-.15,.11,"coast"]].map(([x,y,r,kind])=>({
            x:x*map.size,y:y*map.size,radius:r*map.size,kind}));
        this.land=[...map.islands,...outer];
        this.waves=Array.from({length:560},(_,i)=>({
          x:(noise(i,5)*1.8-.4)*map.size, y:(noise(i,7)*1.8-.4)*map.size, width:(.004+noise(i,13)*.014)*map.size,
          phase:noise(i,22), rate:.17+noise(i,34)*.14,
        }));
        // Islands never move. Cache their RGBA sprites for depth sorting with ships.
        const terrainSprites=this.land.map((island,i)=>{
          const [x,y]=this.point(island.x,island.y);
          const pad=Math.ceil(island.radius*this.scale*2.2+5);
          const detail=Math.min(3,dpr*1.75,1024/(pad*2));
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
        this.islands=terrainSprites.slice(0,map.islands.length);
        this.exterior=terrainSprites.slice(map.islands.length).sort((a,b)=>flat(a.x,a.y)[2]-flat(b.x,b.y)[2]);
      }
      this.zoom=zoom;
      if (focus) {
        this.centerX=focus.x; this.centerY=focus.y; this.anchorY=.62; this.scale*=zoom;
      }
      return ctx;
    }
    surface(ctx,seconds) {
      ctx.save();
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
      for (const [i,island] of this.land.entries()) {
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
    boundaryLight(ctx,event,age) {
      const alongX=event.side==="north" || event.side==="south";
      const at=(t,z)=>this.point(event.x+(alongX?t:0),event.y+(alongX?0:t),z);
      const width=Math.max(this.map.size*.024,10/this.scale);
      const height=Math.max(this.map.size*.021,9/this.scale);
      ctx.save();
      ctx.globalAlpha=Math.min(1,(1-age)*3.3);
      for (let i=-7;i<7;i++) {
        const a=i/7, b=(i+1)/7, peak=t=>height*(1-t*t);
        const base=at((a+b)*width/2,0), top=at((a+b)*width/2,peak((a+b)/2));
        const light=ctx.createLinearGradient(...base,...top);
        light.addColorStop(0,"#FFFFFFEB"); light.addColorStop(.48,"#F2FFFF85"); light.addColorStop(1,"#FFFFFF00");
        polygon(ctx,[at(a*width,0),at(b*width,0),at(b*width,peak(b)),at(a*width,peak(a))],light);
      }
      line(ctx,at(-width*.6,0),at(width*.6,0),"#FFFFFF",2.3);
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
    shipUnit() {
      const proportion=this.wingFocus ? .004 : this.overview ? .0031 : this.multiplayer ? .0044 : .0058;
      return this.scale*Math.min(100000,this.map.size)*proportion;
    }
    statusTop(x, top, width, height) {
      // Nearby formations can project onto the same pixels. Keep every visible
      // reading intact and anchored over its own model.
      const left=x-width/2, right=x+width/2;
      let y=top;
      for (const r of this.statusRects) {
        if (left<r.right+2 && right>r.left-2 && y<r.bottom+2 && y+height>r.top-2)
          y=r.top-height-2;
      }
      this.statusRects.push({left,right,top:y,bottom:y+height});
      this.statusRects.sort((a,b)=>b.top-a.top);
      return y;
    }
    ship(ctx,s,ghost,seconds) {
      const [x,y]=this.point(s.x,s.y), unit=this.shipUnit();
      this.ring(ctx,s.x,s.y,unit/this.scale*8,ghost?"#DDEAE685":"#236D752A",0);
      ctx.save();
      if (ghost) ctx.globalAlpha=.43;
      const bob = ghost ? 0 : Math.sin(seconds*1.25+s.seat)*unit*.3;
      model(ctx,s.kind,this.teamOf(s.seat),x,y+bob,unit,s.heading);
      ctx.restore();
    }
    shipStatus(ctx,s,ghost) {
      const [x,y]=this.point(s.x,s.y);
      const unit=this.shipUnit();
      const ratio=Math.max(0,Math.min(1,s.hp/s.max_hp));
      const label=this.names[s.seat]+(this.overview?"":" · "+s.kind.toUpperCase())+
        (ghost?" 虚影":"  "+Math.round(ratio*100)+"%");
      ctx.save(); ctx.font="600 11px Consolas, sans-serif";
      const ww=ctx.measureText(label).width+10, top=this.statusTop(x,y-unit*17-17,ww,ghost?16:21);
      ctx.fillStyle=ghost?"#5E7375":team[this.teamOf(s.seat)%team.length]; ctx.fillRect(x-ww/2,top,ww,16);
      ctx.fillStyle="#FFFFFF"; ctx.textAlign="center"; ctx.fillText(label,x,top+12);
      if (!ghost) {
        ctx.fillStyle="#253D49"; ctx.fillRect(x-ww/2,top+16,ww,5);
        ctx.fillStyle=ratio>.5?"#64E5BC":ratio>.25?"#FFCE75":"#FF8374";
        ctx.fillRect(x-ww/2+1,top+17,(ww-2)*ratio,3);
      }
      ctx.restore();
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
      const hull=this.multiplayer?this.sourceColor(p.owner):torp?"#365A60":p.ammo==="HE"?"#E19A53":"#8F9EA2";
      this.cube(ctx,p.x-r,p.y-r,p.z,2*r,2*r,r*1.6,hull);
    }
    planeUnit() { return Math.max(this.map.size*(this.wingFocus ? .00165 : .00115),.62/this.scale); }
    wingPose(group, seconds) {
      if (group.kind!=="fighter") return group;
      const patrol=Math.max(0,1-Math.hypot(group.vx,group.vy)/1600);
      const phase=(this.reducedMotion?.matches?0:seconds)*.90 + group.owner*1.7+group.id;
      const h=group.heading*Math.PI/180;
      const direction=Math.atan2((1-patrol)*Math.sin(h)+patrol*Math.cos(phase),
                                 (1-patrol)*Math.cos(h)-patrol*Math.sin(phase));
      const turn=Math.max(-.48,Math.min(.48,(group.turnRate ?? 0)*.008));
      return {...group,x:group.x+520*patrol*Math.cos(phase),y:group.y+520*patrol*Math.sin(phase),
              heading:direction*180/Math.PI,bank:patrol*.48+(1-patrol)*turn};
    }
    damagedTail(ctx,pos,heading,seconds) {
      const angle=heading*Math.PI/180,unit=this.planeUnit();
      const cycle=this.reducedMotion?.matches?0:(seconds*2.8)%1;
      ctx.save();
      for (let i=4;i>=0;i--) {
        const a=(i+cycle)/5, back=unit*(4+18*a);
        const [x,y]=this.point(pos.x-back*Math.cos(angle),pos.y-back*Math.sin(angle),
                               pos.z+unit*(1+5*a*a));
        ctx.globalAlpha=.78*(1-a);
        ctx.fillStyle=i%2?"#303739":"#222A2D";
        ctx.beginPath(); ctx.arc(x,y,Math.max(1,unit*this.scale*(1.15+2.8*a)),0,Math.PI*2); ctx.fill();
      }
      ctx.restore();
    }
    planePosition(group, slot) {
      const [lateral,forward]=window.WARSHIP_AIR_FORMATION[slot];
      const angle=group.heading*Math.PI/180, spacing=this.planeUnit()*15;
      return {x:group.x+spacing*(Math.cos(angle)*forward-Math.sin(angle)*lateral),
              y:group.y+spacing*(Math.sin(angle)*forward+Math.cos(angle)*lateral),z:group.z*2};
    }
    plane(ctx,kind,owner,pos,heading,tilt=0,roll=0) {
      // Reuse one raster of the oriented voxel mesh for all six wingmates.
      const size=this.planeUnit()*this.scale, yaw=Math.round(heading/3)*3;
      const pitch=Math.round(tilt*18)/18, bank=Math.round(roll*12)/12;
      const dpr=Math.min(window.devicePixelRatio || 1,2);
      const key=[kind,this.teamOf(owner),size.toFixed(2),dpr,yaw,pitch,bank].join("/");
      let sprite=this.planeSprites.get(key);
      const pad=Math.ceil(size*10+2);
      if (!sprite) {
        sprite=document.createElement("canvas"); sprite.width=sprite.height=Math.ceil(2*pad*dpr);
        const pc=sprite.getContext("2d"); pc.scale(dpr,dpr);
        model(pc,"air-"+kind,this.teamOf(owner),pad,pad,size,yaw,pitch,bank);
        if (this.planeSprites.size>=120) this.planeSprites.delete(this.planeSprites.keys().next().value);
        this.planeSprites.set(key,sprite);
      }
      const [x,y]=this.point(pos.x,pos.y,pos.z);
      ctx.drawImage(sprite,x-pad,y-pad,pad*2,pad*2);
    }
    airGroups(ctx,groups,objects,seconds) {
      for (const group of groups) {
        const tilt=group.state!=="dive" ? 0 : group.kind==="torpedo" ? .24 : .63;
        for (let i=0;i<group.count;i++) {
          const pos=this.planePosition(group,i);
          this.ring(ctx,pos.x,pos.y,this.planeUnit()*3.5,"#254F603B",0);
          objects.push({...pos,draw:()=>{
            if (group.hp<=15 && i===group.count-1) this.damagedTail(ctx,pos,group.heading,seconds);
            this.plane(ctx,group.kind,group.owner,pos,group.heading,tilt,group.bank || 0);
          }});
        }
      }
    }
    wingStatus(ctx,g) {
      if (!g.count) return;
      const [x]=this.point(g.x,g.y,g.z*2);
      let top=Infinity;
      for (let i=0;i<g.count;i++) {
        const p=this.planePosition(g,i);
        top=Math.min(top,this.point(p.x,p.y,p.z)[1]);
      }
      const y=Math.round(this.statusTop(x,top-this.planeUnit()*this.scale*8-9,45,8)), left=Math.round(x-22);
      ctx.fillStyle="#243D48"; ctx.fillRect(left,y,45,8);
      for (let i=0;i<6;i++) {
        ctx.fillStyle=i<g.count?"#A6F1CE":"#58727C";
        ctx.fillRect(left+2+i*7,y+2,6,4);
      }
    }
    airEffect(ctx,{event:e,age,elapsed,heading,remaining,lossPose},objects) {
      if (e.type==="plane_down") {
        const origin=lossPose?this.wingPose({...lossPose,x:e.x,y:e.y,z:e.z},lossPose.seconds):{...e,heading};
        heading=origin.heading;
        for (let i=0;i<e.count && remaining+i<6;i++) {
          const pos=this.planePosition(origin,remaining+i);
          const a=Math.min(1,age/.78), drift=this.planeUnit()*11*a;
          pos.x+=drift*Math.cos(heading*Math.PI/180); pos.y+=drift*Math.sin(heading*Math.PI/180);
          pos.z=Math.max(0,pos.z*(1-a*a));
          if (e.reason==="carrier_sunk" && age<.35) {
            const [x,y]=this.point(pos.x,pos.y,pos.z);
            const r=Math.max(6,this.planeUnit()*this.scale*6)*(1+age*3);
            ctx.save(); ctx.globalAlpha=1-age/.35;
            for (let j=0;j<6;j++) {
              const angle=j*Math.PI/3+i;
              line(ctx,[x,y],[x+r*Math.cos(angle),y+r*Math.sin(angle)],j%2?"#FFBB55":"#FF7749",2.7);
            }
            ctx.restore();
          }
          if (age<.78) {
            objects.push({...pos,draw:()=>{
              this.plane(ctx,e.kind,e.owner,pos,heading+a*34,a*1.1,a*2.7);
              const p=this.point(pos.x,pos.y,pos.z);
              line(ctx,[p[0]-2,p[1]-4],[p[0],p[1]],"#DB8B4F",2.4);
            }});
          } else {
            this.ring(ctx,pos.x,pos.y,this.planeUnit()*(2+(age-.78)*34),"#EBFFF5",2);
          }
        }
      } else if (e.type==="aa_tracer" || e.type==="aa_flak") {
        const from=this.point(e.x,e.y,e.z*2), to=this.point(e.target_x,e.target_y,e.target_z*2);
        const fuse=Math.max(1,e.burst_tick-e.tick);
        if (elapsed<fuse || e.type==="aa_tracer" && elapsed===fuse) {
          const u=Math.max(.035,Math.min(1,elapsed/fuse));
          const step=k=>[from[0]+(to[0]-from[0])*k,from[1]+(to[1]-from[1])*k];
          line(ctx,step(Math.max(0,u-.42)),step(u),e.type==="aa_tracer"?"#FFF19A":"#DDCAB0",2.7);
          line(ctx,step(Math.max(0,u-.09)),step(u),this.sourceColor(e.owner),2);
        } else if (e.type==="aa_flak") {
          ctx.save(); ctx.globalAlpha=(1-age)*.83;
          const radius=Math.max(5,Math.min(14,500*this.scale))*(.6+age);
          for (let i=0;i<5;i++) {
            const angle=i*2.4+e.target_group;
            ctx.beginPath(); ctx.fillStyle=i%2?"#3C4347":"#222B30";
            ctx.arc(to[0]+radius*.65*Math.cos(angle),to[1]+radius*.45*Math.sin(angle)-age*6,radius*.5,0,Math.PI*2);
            ctx.fill();
          }
          ctx.restore();
        }
      } else if (e.type==="aa" && !this.multiplayer || e.type==="fire" && e.group!==undefined) {
        const aa=e.type==="aa", z=(e.z ?? (aa?800:160))*2;
        const [x,y]=this.point(e.x,e.y,z), r=Math.max(4,this.planeUnit()*this.scale*7)*(1+age);
        ctx.save(); ctx.globalAlpha=1-age;
        for (let i=0;i<5;i++) {
          const a=i*Math.PI*.4;
          line(ctx,[x+r*.5*Math.cos(a),y+r*.5*Math.sin(a)],
            [x+r*Math.cos(a),y+r*Math.sin(a)],aa?"#B67948":(e.ammo==="TORP"?"#C9FFF0":"#FFAC68"),2);
        }
        ctx.restore();
      }
    }
    sightPolygon(observer,radius) {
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
      return boundary;
    }
    drawVisibility(ctx, bounds, scouts, airRadius) {
      ctx.save(); polygon(ctx,this.corners(0)); ctx.clip();
      for (const boundary of bounds) {
        ctx.beginPath(); ctx.rect(0,0,this.w,this.h);
        boundary.forEach(([x,y],i)=>i?ctx.lineTo(x,y):ctx.moveTo(x,y)); ctx.closePath(); ctx.clip("evenodd");
      }
      for (const group of scouts) {
        const [x,y]=this.point(group.x,group.y), r=airRadius*this.scale;
        ctx.beginPath(); ctx.rect(0,0,this.w,this.h); ctx.moveTo(x+r,y);
        ctx.ellipse(x,y,r,r*sp,0,0,Math.PI*2); ctx.clip("evenodd");
      }
      ctx.fillStyle="#355D7552"; ctx.fillRect(0,0,this.w,this.h); ctx.restore();
      ctx.save(); polygon(ctx,this.corners(0)); ctx.clip();
      for (const boundary of bounds) polygon(ctx,boundary,null,"#B3ECE1",.9);
      for (const g of scouts) this.ring(ctx,g.x,g.y,airRadius,"#BBECDD",1);
      ctx.restore();
    }
    objectives(ctx,points,seconds) {
      if (seconds<5 && this.map.deployment?.length) {
        ctx.save(); ctx.setLineDash([4,4]); ctx.globalAlpha=Math.min(1,5-seconds);
        for (const b of this.map.deployment) {
          const corners=[[b.x0,b.y0],[b.x1,b.y0],[b.x1,b.y1],[b.x0,b.y1]].map(p=>this.point(...p));
          const color=team[b.team%team.length];
          polygon(ctx,corners,color+"18",color,1.2);
        }
        ctx.restore();
      }
      for (const p of points || []) {
        const color=p.contested || p.score_blocked?"#D79A3F":p.owner<0?"#E6ECD9":team[p.owner%team.length];
        this.ring(ctx,p.x,p.y,p.radius,color+"45",0); this.ring(ctx,p.x,p.y,p.radius,color,2);
        const [x,y]=this.point(p.x,p.y);
        ctx.save(); ctx.fillStyle=p.owner<0?"#435D62":team[p.owner%team.length];
        ctx.beginPath(); ctx.arc(x,y,9,0,Math.PI*2); ctx.fill(); ctx.fillStyle="white";
        ctx.font="bold 11px sans-serif"; ctx.textAlign="center"; ctx.fillText(String.fromCharCode(65+p.id),x,y+3.5);
        if (p.capture_ticks>0 && p.capture_required>0 && p.capturing_team>=0) {
          const start=-Math.PI/2;
          ctx.beginPath(); ctx.strokeStyle=team[p.capturing_team]; ctx.lineWidth=3;
          ctx.arc(x,y,12,start,start+Math.PI*2*p.capture_ticks/p.capture_required); ctx.stroke();
        }
        ctx.restore();
      }
    }
    render(replay,frame,contacts,shots,view,effects,trails,seconds,focus,zoom,aircraft,ghosts,names) {
      this.wingFocus=focus?.owner!==undefined;
      this.overview=!focus && replay.rules_version>=4;
      this.names=names; this.multiplayer=replay.rules_version>=4;
      this.teamOf=seat=>replay.teams?.[seat] ?? seat;
      this.sourceColor=seat=>view<0?team[this.teamOf(seat)%team.length]:
        this.teamOf(view)===this.teamOf(seat)?"#127580":"#BC5843";
      const ctx=this.prepare(replay.map,focus,zoom);
      this.background(ctx);
      this.surface(ctx,this.reducedMotion?.matches?0:seconds);
      for (const coast of this.exterior) coast.draw();
      this.navigationBoundary(ctx);
      this.objectives(ctx,frame.points,seconds);
      if (frame.zone>0) {
        ctx.save(); polygon(ctx,this.corners(0)); ctx.clip();
        ctx.beginPath();
        for (const pts of [this.corners(0),this.corners(frame.zone)]) {
          pts.forEach(([x,y],i)=>i?ctx.lineTo(x,y):ctx.moveTo(x,y)); ctx.closePath();
        }
        ctx.fillStyle="#667C9F50"; ctx.fill("evenodd");
        ctx.setLineDash([5,4]); polygon(ctx,this.corners(frame.zone),null,"#FFF3C9",1.5); ctx.restore();
      }
      if (view>=0 && replay.detection) {
        const bounds=[];
        const trackedEnemy=focus?.seat!==undefined && this.teamOf(focus.seat)!==this.teamOf(view);
        contacts.forEach((s,i)=>{
          if (!s || s.hp<=0 || this.teamOf(i)!==this.teamOf(view)) return;
          const d=replay.detection[i];
          let radius=d;
          if (Array.isArray(d)) {
            const enemies=d.filter((_,j)=>this.teamOf(i)!==this.teamOf(j) && (!frame.alive || frame.alive[j]));
            radius=trackedEnemy?d[focus.seat]:Math.max(0,...enemies);
          }
          if (radius>0) bounds.push(this.sightPolygon(s,radius));
        });
        const scouts=aircraft.filter(g=>this.teamOf(g.owner)===this.teamOf(view) && replay.air_detection>0);
        this.drawVisibility(ctx,bounds,scouts,replay.air_detection);
      }
      for (const trail of trails) this.wake(ctx,trail,seconds);
      const objects=[...this.islands];
      for (let i=0;i<contacts.length;i++) {
        const ghost=ghosts[i];
        const s=contacts[i];
        if (s && s.hp>0) objects.push({x:s.x,y:s.y,draw:()=>this.ship(ctx,s,ghost,seconds)});
      }
      for (const p of shots) objects.push({x:p.x,y:p.y,z:p.z,draw:()=>this.projectile(ctx,p,seconds)});
      const wings=aircraft.map(g=>this.wingPose(g,seconds));
      this.airGroups(ctx,wings,objects,seconds);
      for (const fx of effects) this.airEffect(ctx,fx,objects);
      objects.sort((a,b)=>flat(a.x,a.y,a.z)[2]-flat(b.x,b.y,b.z)[2]);
      for (const obj of objects) obj.draw();
      // Models are deliberately overscale. Composite the translucent contact curtain
      // here so the touching ship cannot hide it, even in a close follow-camera shot.
      const litEdges=new Set();
      for (const {event,age} of effects) {
        if (event.type!=="boundary") continue;
        const key=event.owner+"/"+event.side;
        if (litEdges.has(key)) continue;
        litEdges.add(key);
        this.boundaryLight(ctx,event,age);
      }
      for (const {event,age} of effects) {
        if (event.type!=="hit" && event.type!=="splash") continue;
        ctx.save(); ctx.globalAlpha=1-age;
        this.ring(ctx,event.x,event.y,350+age*2100,event.type==="hit"?"#FFDA8E":"#ECFBF5",2);
        ctx.restore();
      }
      this.statusRects=[];
      for (const s of contacts) if (s && s.hp>0) this.shipStatus(ctx,s,ghosts[s.seat]);
      for (const g of wings) this.wingStatus(ctx,g);
      this.scaleBar(ctx);
    }
  }
  window.WarshipScene={SeaScene,portrait,colors:team};
})();
