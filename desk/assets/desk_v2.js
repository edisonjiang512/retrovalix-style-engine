/* Trading Desk V2 replay desk. All numbers come from DESK (backtest output); nothing is simulated. */
(function(){
const DK=JSON.parse(document.getElementById('deskdata').textContent);
const C={bg:'#060a12',panel:'#0a111c',line:'#1a2438',line2:'#243049',txt:'#d3e2f1',dim:'#6b7f95',dim2:'#44566b',
 g:'#3de8a8',r:'#ff3050',a:'#f0b020',y:'#e8e060',b:'#4a8cf0',c:'#35d6ff',v:'#a58bf5',o:'#ff8a3d',t:'#5ee0c8'};
const $=id=>document.getElementById(id);
const ITEMS=DK.items, CFG=DK.cfg;
const fx=(v,d=2)=>v==null||isNaN(v)?'-':v.toFixed(d);
const sg=(v,d=2,u='')=>v==null||isNaN(v)?'-':(v>=0?'+':'')+v.toFixed(d)+u;
const money=(v,d=0)=>(v<0?'-':'')+'$'+Math.abs(v).toLocaleString('en-US',{minimumFractionDigits:d,maximumFractionDigits:d});
const clamp=(v,a,b)=>Math.max(a,Math.min(b,v));
const col=v=>v==null?C.dim:v>0?C.g:v<0?C.r:C.txt;
const S={d:DK.days.length-1,i:0,playing:false,speed:1,timer:null};
const cvs={};
function CV(id){
  if(cvs[id])return cvs[id];
  const c=$(id);const o={c,ctx:c.getContext('2d'),w:0,h:0};
  o.fit=function(){const r=c.getBoundingClientRect();const dpr=window.devicePixelRatio||1;
    const hh=parseFloat(c.dataset.h)||r.height;c.style.height=hh+'px';
    c.width=Math.round(r.width*dpr);c.height=Math.round(hh*dpr);o.ctx.setTransform(dpr,0,0,dpr,0,0);o.w=r.width;o.h=hh;};
  o.fit();cvs[id]=o;return o;
}
function clear(o){o.ctx.clearRect(0,0,o.w,o.h);}
function line(ctx,pts,color,w=1.2,dash=null){ctx.beginPath();let st=false;
  for(const p of pts){if(p==null||p[1]==null||isNaN(p[1])){st=false;continue;}if(!st){ctx.moveTo(p[0],p[1]);st=true;}else ctx.lineTo(p[0],p[1]);}
  ctx.strokeStyle=color;ctx.lineWidth=w;ctx.setLineDash(dash||[]);ctx.stroke();ctx.setLineDash([]);}
function txt(ctx,s,x,y,color=C.dim,size=9,align='left'){ctx.fillStyle=color;ctx.font=size+"px 'JetBrains Mono',Menlo,Consolas,monospace";ctx.textAlign=align;ctx.fillText(s,x,y);}
function glowLine(ctx,pts,color,w=1.5){ctx.save();ctx.shadowColor=color;ctx.shadowBlur=8;line(ctx,pts,color,w);ctx.restore();}
function rng(arr,pad=0.06){let lo=Infinity,hi=-Infinity;for(const v of arr){if(v==null||isNaN(v))continue;if(v<lo)lo=v;if(v>hi)hi=v;}
  if(lo===Infinity){lo=0;hi=1;}if(hi-lo<1e-9){hi=lo+1;}const p=(hi-lo)*pad;return [lo-p,hi+p];}
function grid(o,l,r,t,b,ny=4){const ctx=o.ctx;ctx.strokeStyle='#111b2b';ctx.lineWidth=1;for(let k=0;k<=ny;k++){const y=t+(b-t)*k/ny;ctx.beginPath();ctx.moveTo(l,y);ctx.lineTo(r,y);ctx.stroke();}}

const day=()=>DK.days[S.d];
const bit=(m,k)=>(m>>k)&1;
// ---------- derived readiness (display only, not probabilities) ----------
function ready(D,i){
  const m=D.chk[i];const soxl=D.score[i]/8;
  const mod=[D.vd[i]>0,bit(m,2),bit(m,5),(D.rvol[i]||0)>=1.0,D.semis[i]>=3].filter(Boolean).length/5;
  const cash=1-Math.max(soxl,mod);const s=soxl+mod+cash||1;return [soxl/s,mod/s,cash/s];
}
// ======================= header / marquee =======================
function renderHeader(D,i){
  $('hk_soxx').innerHTML=fx(D.c[i])+' <span style="color:'+col(D.chg[i])+'">'+sg(D.chg[i],2,'%')+'</span>';
  $('hk_soxl').textContent=fx(D.sl[i]);
  const sc=D.score[i];$('hk_score').innerHTML='<span class="'+(sc==8?'g':sc>=6?'c':'')+'">'+sc+'/8</span>';
  $('hk_rvol').textContent=D.rvol[i]==null?'-':fx(D.rvol[i])+'x';
  $('hk_nav').innerHTML='<span style="color:'+col(D.nav[i]-CFG.start)+'">'+money(D.nav[i])+'</span>';
  $('clk').innerHTML=D.t[i]+' <span class="mut" style="font-size:11px">ET</span><small>'+D.date+' - BAR '+(i+1)+'/'+D.n+'</small>';
}
let lastMq='';
function renderMarquee(D,i){
  const al=D.alerts.filter(a=>a.i<=i).slice(-1)[0];
  const e=D.events.filter(a=>a.i<=i&&a.k!=='SIGNAL').slice(-1)[0];
  const f=(l,v,c)=>'<span>'+l+' <b'+(c?' style="color:'+c+'"':'')+'>'+v+'</b></span>';
  const parts=[f('SOXX',fx(D.c[i])),f('VS VWAP',sg(D.vd[i],2,'%'),col(D.vd[i])),f('MOMENTUM',sg(D.mom[i],2,'%'),col(D.mom[i])),
    f('ACCEL',sg(D.acc[i],2,'pp'),col(D.acc[i])),f('FLOW PROXY',sg(D.flow[i],0,'%'),col(D.flow[i])),f('RVOL',D.rvol[i]==null?'-':fx(D.rvol[i])+'x'),
    f('SEMIS',D.semis[i]+'/6'),f('QQQ VS VWAP',sg(D.qd[i],2,'%'),col(D.qd[i])),f('VIX',D.vix==null?'-':fx(D.vix)+' ('+sg(D.vixc,1,'%')+')'),
    f('SCORE',D.score[i]+'/8'),f('DECISION',D.dec[i]),f('WINDOW',D.win[i].toUpperCase()),
    f('ALERT',al?al.tk+' '+al.rule:'none yet'),f('LAST EVENT',e?e.txt:'none yet')];
  const h=parts.join('<span class="mut"> &nbsp;&middot;&nbsp; </span>');
  if(h!==lastMq){lastMq=h;$('mq1').innerHTML=h+' &nbsp;&middot;&nbsp; '+h+' &nbsp;&middot;&nbsp; ';}
}
// ======================= fund (wallet analog) =======================
function drawPnlHist(){
  const o=CV('cv_pnlhist');clear(o);const ctx=o.ctx;const T=DK.trades.map(t=>t.ret);
  if(!T.length)return;const lo=Math.min(-3,Math.floor(Math.min(...T))),hi=Math.max(3,Math.ceil(Math.max(...T)));
  const nb=24,bw=(hi-lo)/nb,h=new Array(nb).fill(0);T.forEach(v=>{h[clamp(Math.floor((v-lo)/bw),0,nb-1)]++;});
  const l=8,r=o.w-8,t=8,b=o.h-18,mx=Math.max(...h)||1;
  grid(o,l,r,t,b,3);
  h.forEach((n,k)=>{const x=l+(r-l)*k/nb,w=(r-l)/nb-1,y=b-(b-t)*n/mx;const mid=lo+(k+.5)*bw;
    ctx.fillStyle=mid>=0?'rgba(61,232,168,.75)':'rgba(255,48,80,.75)';ctx.fillRect(x,y,w,b-y);});
  // kernel curve
  const pts=[];const bwK=(hi-lo)/18;for(let k=0;k<=120;k++){const x0=lo+(hi-lo)*k/120;let s=0;T.forEach(v=>{s+=Math.exp(-0.5*((x0-v)/bwK)**2);});pts.push([l+(r-l)*k/120,s]);}
  const pm=Math.max(...pts.map(p=>p[1]))||1;glowLine(ctx,pts.map(p=>[p[0],b-(b-t)*0.95*p[1]/pm]),C.a,1.6);
  const x0=l+(r-l)*(0-lo)/(hi-lo);ctx.strokeStyle='#fff';ctx.globalAlpha=.5;ctx.setLineDash([3,3]);ctx.beginPath();ctx.moveTo(x0,t);ctx.lineTo(x0,b);ctx.stroke();ctx.setLineDash([]);ctx.globalAlpha=1;
  const D=day();DK.trades.filter(q=>q.d===D.date).forEach(q=>{const x=l+(r-l)*(q.ret-lo)/(hi-lo);ctx.fillStyle=C.c;ctx.beginPath();ctx.moveTo(x,b+2);ctx.lineTo(x-4,b+9);ctx.lineTo(x+4,b+9);ctx.fill();});
  txt(ctx,lo+'%',l,o.h-3);txt(ctx,'0',x0,o.h-3,C.dim,9,'center');txt(ctx,'+'+hi+'%',r,o.h-3,C.dim,9,'right');
  txt(ctx,'net return per trade, % of position',l+2,t+8,C.dim2,8);
}
// ======================= SOXX candles =======================
function drawPrice(D,i){
  const o=CV('cv_price');clear(o);const ctx=o.ctx;const pl=6,pr=70,pt=8,pb=18,W=o.w-pl-pr,H=o.h-pt-pb,N=D.n;
  const vals=[];for(let k=0;k<=i;k++){vals.push(D.h[k],D.l[k],D.vwap[k]);if(D.orh[k]!=null){vals.push(D.orh[k],D.orl[k]);}}
  const inpos=D.pt[i]==='SOXX';if(inpos){vals.push(D.pst[i],D.pe[i]);}
  const [lo,hi]=rng(vals,.07);const Y=v=>pt+H*(1-(v-lo)/(hi-lo)),X=k=>pl+W*(k+.5)/N;
  grid(o,pl,pl+W,pt,pt+H,5);
  for(let k=0;k<=5;k++){const v=lo+(hi-lo)*(5-k)/5;txt(ctx,fx(v),o.w-pr+4,pt+H*k/5+3,C.dim,9);}
  D.ts.forEach((s,k)=>{if(s.endsWith(':00')){txt(ctx,s,X(k),o.h-5,C.dim2,8,'center');ctx.strokeStyle='#0f1828';ctx.beginPath();ctx.moveTo(X(k),pt);ctx.lineTo(X(k),pt+H);ctx.stroke();}});
  // opening range band + lines
  const orl=[],orh=[],vw=[];for(let k=0;k<=i;k++){orh.push(D.orh[k]==null?null:[X(k),Y(D.orh[k])]);orl.push(D.orl[k]==null?null:[X(k),Y(D.orl[k])]);vw.push([X(k),Y(D.vwap[k])]);}
  line(ctx,orh,C.a,1,[4,3]);line(ctx,orl,C.v,1,[4,3]);glowLine(ctx,vw,C.c,1.4);
  const bw=Math.max(2,W/N*0.62);
  for(let k=0;k<=i;k++){const up=D.c[k]>=D.o[k],cc=up?C.g:C.r;ctx.strokeStyle=cc;ctx.fillStyle=cc;ctx.lineWidth=1;
    ctx.beginPath();ctx.moveTo(X(k),Y(D.h[k]));ctx.lineTo(X(k),Y(D.l[k]));ctx.stroke();
    const y1=Y(Math.max(D.o[k],D.c[k])),y2=Y(Math.min(D.o[k],D.c[k]));ctx.fillRect(X(k)-bw/2,y1,bw,Math.max(1,y2-y1));}
  // markers
  D.events.filter(e=>e.i<=i&&(e.k==='ENTRY'||e.k==='EXIT')).forEach(e=>{const x=X(e.i);const ent=e.k==='ENTRY';
    const y=ent?Y(D.l[e.i])+9:Y(D.h[e.i])-9;ctx.fillStyle=ent?C.g:C.r;ctx.strokeStyle='#fff';ctx.lineWidth=.8;ctx.beginPath();
    if(ent){ctx.moveTo(x,y-6);ctx.lineTo(x-5,y+3);ctx.lineTo(x+5,y+3);}else{ctx.moveTo(x,y+6);ctx.lineTo(x-5,y-3);ctx.lineTo(x+5,y-3);}ctx.closePath();ctx.fill();ctx.stroke();});
  if(inpos){const L=[[D.pe[i],'ENTRY',C.txt,[2,3]],[D.pst[i],'STOP',C.r,[]],[D.ptg[i],'TGT',C.g,[]]];
    L.forEach(([v,n,cc,da])=>{if(v>lo&&v<hi){ctx.strokeStyle=cc;ctx.globalAlpha=.8;ctx.setLineDash(da);ctx.beginPath();ctx.moveTo(pl,Y(v));ctx.lineTo(pl+W,Y(v));ctx.stroke();ctx.setLineDash([]);ctx.globalAlpha=1;
      ctx.fillStyle=cc;ctx.fillRect(pl+W+1,Y(v)-6,pr-4,12);txt(ctx,n+' '+fx(v),pl+W+3,Y(v)+3,'#000',8.5);}});}
  if(D.pt[i]==='SOXL')txt(ctx,'SOXL position open: stop / target are on SOXL prices (see fill orbit)',pl+4,pt+10,C.y,8.5);
  // last price tag
  const last=D.c[i],lc=D.c[i]>=D.o[i]?C.g:C.r;ctx.fillStyle=lc;ctx.fillRect(pl+W+1,Y(last)-7,pr-3,14);txt(ctx,fx(last),pl+W+4,Y(last)+3.5,'#000',10);
  ctx.strokeStyle=lc;ctx.globalAlpha=.4;ctx.setLineDash([2,3]);ctx.beginPath();ctx.moveTo(X(i),Y(last));ctx.lineTo(pl+W,Y(last));ctx.stroke();ctx.setLineDash([]);ctx.globalAlpha=1;
  $('t_price').innerHTML='SOXX / 5M &middot; '+D.date;
  $('t_price2').innerHTML='<span class="'+(D.c[i]>=D.vwap[i]?'g':'r')+'">'+sg(D.vd[i],2,'%')+' vs VWAP</span>';
}
function drawVol(D,i){
  const o=CV('cv_vol');clear(o);const ctx=o.ctx;const nb=11;
  let lo=Infinity,hi=-Infinity;for(let k=0;k<=i;k++){lo=Math.min(lo,D.l[k]);hi=Math.max(hi,D.h[k]);}
  const step=(hi-lo)/nb||1,up=new Array(nb).fill(0),dn=new Array(nb).fill(0);
  for(let k=0;k<=i;k++){const tp=(D.h[k]+D.l[k]+D.c[k])/3;const j=clamp(Math.floor((tp-lo)/step),0,nb-1);(D.c[k]>=D.o[k]?up:dn)[j]+=D.v[k];}
  const tot=up.map((u,j)=>u+dn[j]),mx=Math.max(...tot)||1;const rh=(o.h-34)/nb;const lj=clamp(Math.floor((D.c[i]-lo)/step),0,nb-1);
  for(let j=nb-1;j>=0;j--){const y=14+(nb-1-j)*rh;const pr=lo+step*(j+.5);const bwid=(o.w-120)*tot[j]/mx;
    ctx.fillStyle='rgba(61,232,168,.78)';ctx.fillRect(50,y+1,(o.w-120)*up[j]/mx,rh-2);ctx.fillStyle='rgba(255,48,80,.78)';ctx.fillRect(50+(o.w-120)*up[j]/mx,y+1,(o.w-120)*dn[j]/mx,rh-2);
    if(j===lj){ctx.strokeStyle='#fff';ctx.lineWidth=1;ctx.strokeRect(1.5,y+.5,o.w-3,rh-1);}
    txt(ctx,fx(pr),6,y+rh*0.72,j===lj?'#fff':C.dim,9);txt(ctx,(tot[j]/1e6).toFixed(2)+'M',o.w-6,y+rh*0.72,C.txt,9,'right');}
  txt(ctx,'Last: '+fx(D.c[i])+'   VWAP '+fx(D.vwap[i])+'   range '+((hi/lo-1)*100).toFixed(2)+'%',6,o.h-6,C.txt,9);
  txt(ctx,'volume by price, day so far (up-bars green / down-bars red)',6,9,C.dim2,8);
}
// ======================= NAV / risk estimator =======================
let GL=null;
function globalSeries(){
  if(GL)return GL;let off=0;const nav=[],starts=[];DK.days.forEach(D=>{starts.push(off);D.nav.forEach(v=>nav.push(v));off+=D.n;});GL={nav,starts};return GL;
}
function drawNav(){
  const o=CV('cv_nav');clear(o);const ctx=o.ctx;const G=globalSeries();const l=44,r=o.w-6,t=8,b=o.h-16,N=G.nav.length;
  const [lo,hi]=rng(G.nav.concat([CFG.start*1.10]),.04);const X=k=>l+(r-l)*k/(N-1),Y=v=>t+(b-t)*(1-(v-lo)/(hi-lo));
  grid(o,l,r,t,b,4);for(let k=0;k<=4;k++){txt(ctx,money(lo+(hi-lo)*(4-k)/4),l-4,t+(b-t)*k/4+3,C.dim,8.5,'right');}
  [[CFG.start,'start',C.dim2],[CFG.start*1.10,'10% objective',C.a]].forEach(([v,n,cc])=>{if(v<hi){ctx.strokeStyle=cc;ctx.setLineDash([4,3]);ctx.beginPath();ctx.moveTo(l,Y(v));ctx.lineTo(r,Y(v));ctx.stroke();ctx.setLineDash([]);txt(ctx,n,r-2,Y(v)-3,cc,8,'right');}});
  const cur=G.starts[S.d]+S.i;const all=G.nav.map((v,k)=>[X(k),Y(v)]);
  ctx.save();ctx.globalAlpha=.28;line(ctx,all,C.t,1);ctx.restore();glowLine(ctx,all.slice(0,cur+1),C.t,1.6);
  // day band
  const d0=G.starts[S.d],d1=d0+day().n;ctx.fillStyle='rgba(53,214,255,.07)';ctx.fillRect(X(d0),t,X(d1)-X(d0),b-t);
  ctx.strokeStyle=C.y;ctx.lineWidth=1;ctx.beginPath();ctx.moveTo(X(cur),t);ctx.lineTo(X(cur),b);ctx.stroke();
  ctx.fillStyle=C.y;ctx.beginPath();ctx.arc(X(cur),Y(G.nav[cur]),3.5,0,7);ctx.fill();
  DK.days.forEach((D,k)=>{if(k%5===0)txt(ctx,D.date.slice(5),X(G.starts[k]),o.h-4,C.dim2,8,'center');});
  $('nav_now').innerHTML=money(G.nav[cur])+' <span style="color:'+col(G.nav[cur]-CFG.start)+'">'+sg((G.nav[cur]/CFG.start-1)*100,2,'%')+'</span>';
}
function drawTradeBars(){
  const o=CV('cv_tbars');clear(o);const ctx=o.ctx;const T=DK.trades;if(!T.length)return;const l=4,r=o.w-4,t=10,b=o.h-12;
  const m=Math.max(...T.map(x=>Math.abs(x.net)));const z=t+(b-t)/2;ctx.strokeStyle=C.line2;ctx.beginPath();ctx.moveTo(l,z);ctx.lineTo(r,z);ctx.stroke();
  const w=(r-l)/T.length;const cd=day().date;
  T.forEach((x,k)=>{const h=(b-t)/2*x.net/m;ctx.fillStyle=x.net>=0?C.g:C.r;ctx.globalAlpha=x.d<=cd?1:.3;ctx.fillRect(l+k*w+1,h>=0?z-h:z,w-2,Math.abs(h)||1);
    if(x.d===cd){ctx.fillStyle=C.y;ctx.fillRect(l+k*w+1,b+2,w-2,3);}});ctx.globalAlpha=1;
  txt(ctx,'net $ per trade (in order)',l,8,C.dim2,8);
}
function drawDayLoss(){
  const o=CV('cv_dloss');clear(o);const ctx=o.ctx;const l=4,r=o.w-4,t=10,b=o.h-12;const n=DK.days.length;const w=(r-l)/n;
  const lim=CFG.daily_loss*100;const worst=DK.days.map(D=>Math.min(0,...D.nav.map(v=>(v/D.dsn-1)*100)));const mx=Math.max(lim*1.2,...worst.map(Math.abs));
  const Y=v=>t+(b-t)*v/mx;ctx.strokeStyle=C.r;ctx.setLineDash([3,3]);ctx.beginPath();ctx.moveTo(l,Y(lim));ctx.lineTo(r,Y(lim));ctx.stroke();ctx.setLineDash([]);
  worst.forEach((v,k)=>{const h=Y(Math.abs(v))-t;ctx.fillStyle=Math.abs(v)>=lim?C.r:Math.abs(v)>=lim*.5?C.a:'#2c8f73';ctx.globalAlpha=k<=S.d?1:.3;ctx.fillRect(l+k*w+1,t,w-1.5,h);if(k===S.d){ctx.fillStyle=C.y;ctx.fillRect(l+k*w+1,b+2,w-1.5,3);}});ctx.globalAlpha=1;
  txt(ctx,'worst intraday day P&L, % of start NAV',l,8,C.dim2,8);txt(ctx,'-'+lim.toFixed(0)+'% limit',r,Y(lim)-2,C.r,8,'right');
}
// ======================= VWAP edge =======================
function drawEdge(D,i){
  const o=CV('cv_edge');clear(o);const ctx=o.ctx;const l=40,r=o.w-6,t=8,H=o.h,split=H*0.66,b=H-14,N=D.n;
  const X=k=>l+(r-l)*(k+.5)/N;const v1=[],v2=[];for(let k=0;k<=i;k++){v1.push(D.vd[k]);v2.push(D.qd[k]);}
  const [lo,hi]=rng(v1.concat(v2,[0]),.1);const Y=v=>t+(split-t)*(1-(v-lo)/(hi-lo));
  grid(o,l,r,t,split,4);for(let k=0;k<=4;k++)txt(ctx,sg(lo+(hi-lo)*(4-k)/4,2,'%'),l-4,t+(split-t)*k/4+3,C.dim,8,'right');
  const zy=Y(0);ctx.fillStyle='rgba(53,214,255,.05)';ctx.fillRect(l,zy-1,r-l,2);ctx.strokeStyle=C.c;ctx.globalAlpha=.6;ctx.beginPath();ctx.moveTo(l,zy);ctx.lineTo(r,zy);ctx.stroke();ctx.globalAlpha=1;
  txt(ctx,'VWAP',r-2,zy-3,C.c,8,'right');
  ctx.beginPath();ctx.moveTo(X(0),zy);for(let k=0;k<=i;k++)ctx.lineTo(X(k),Y(D.vd[k]));ctx.lineTo(X(i),zy);ctx.closePath();ctx.fillStyle='rgba(61,232,168,.08)';ctx.fill();
  line(ctx,v2.map((v,k)=>[X(k),Y(v)]),C.v,1,[2,2]);glowLine(ctx,v1.map((v,k)=>[X(k),Y(v)]),'#fff',1.5);
  ctx.fillStyle='#fff';ctx.beginPath();ctx.arc(X(i),Y(D.vd[i]),3,0,7);ctx.fill();
  txt(ctx,'SOXX vs VWAP %',l+4,t+9,'#fff',8.5);txt(ctx,'QQQ vs its VWAP %',l+100,t+9,C.v,8.5);
  // RVOL histogram
  const by=b,bt=split+8;const mx=Math.max(2.2,...D.rvol.slice(0,i+1).map(v=>v||0));const bw=(r-l)/N-1;
  [1.0,1.5].forEach(th=>{const y=by-(by-bt)*th/mx;ctx.strokeStyle=th===1.5?C.a:C.dim2;ctx.setLineDash([3,3]);ctx.beginPath();ctx.moveTo(l,y);ctx.lineTo(r,y);ctx.stroke();ctx.setLineDash([]);txt(ctx,th.toFixed(1)+'x',l-4,y+3,th===1.5?C.a:C.dim2,8,'right');});
  for(let k=0;k<=i;k++){const v=D.rvol[k]||0;const h=(by-bt)*v/mx;ctx.fillStyle=v>=1.5?C.g:v>=1?C.c:'#31445c';ctx.fillRect(X(k)-bw/2,by-h,bw,h);}
  txt(ctx,'RELATIVE VOLUME (vs median same 5-min slot, 20 sessions)',l+4,bt+2,C.dim2,8);
  D.ts.forEach((s,k)=>{if(s.endsWith(':00'))txt(ctx,s,X(k),H-3,C.dim2,8,'center');});
  // readouts
  const ro=[['VWAP DIST',sg(D.vd[i],2,'%'),col(D.vd[i])],['RVOL',D.rvol[i]==null?'-':fx(D.rvol[i])+'x',D.rvol[i]>=1.5?C.g:D.rvol[i]>=1?C.c:C.dim],
    ['SEMIS > VWAP',D.semis[i]+' / 6',D.semis[i]>=4?C.g:D.semis[i]>=3?C.c:C.r],['QQQ VS VWAP',sg(D.qd[i],2,'%'),col(D.qd[i])]];
  $('ro').innerHTML=ro.map(x=>'<div><small>'+x[0]+'</small><b style="color:'+x[2]+'">'+x[1]+'</b></div>').join('');
}
// ======================= model inputs (cards + sparklines) =======================
const CARDS=[
 {k:'vd',n:'Price vs VWAP',d:'SOXX close - session VWAP',c:C.b,f:v=>sg(v,2,'%'),ok:(D,i)=>D.vd[i]>0},
 {k:'mom',n:'Momentum 15m',d:'3-bar SOXX % change',c:C.r,f:v=>sg(v,2,'%'),ok:(D,i)=>D.mom[i]>0},
 {k:'acc',n:'Acceleration',d:'change of momentum / bar',c:C.c,f:v=>sg(v,2,'pp'),ok:(D,i)=>D.acc[i]>0},
 {k:'flow',n:'Flow proxy',d:'vol-weighted candle pressure',c:C.v,f:v=>sg(v,0,'%'),ok:(D,i)=>D.flow[i]>0},
 {k:'rvol',n:'Relative volume',d:'vs 20-session slot median',c:C.y,f:v=>fx(v)+'x',ok:(D,i)=>bit(D.chk[i],4)},
 {k:'semis',n:'Semis breadth',d:'of 6 above own VWAP',c:C.g,f:v=>v+'/6',ok:(D,i)=>bit(D.chk[i],6)},
 {k:'qd',n:'QQQ vs VWAP',d:'tech sentiment',c:C.o,f:v=>sg(v,2,'%'),ok:(D,i)=>bit(D.chk[i],5)},
 {k:'rs',n:'SOXX / SPY rel. str.',d:'ratio vs prev close',c:C.t,f:v=>sg(v,2,'%'),ok:(D,i)=>D.rs[i]>0},
 {k:'trk',n:'SOXL 3x tracking',d:'SOXL - 3xSOXX since open',c:'#ff6fae',f:v=>sg(v,2,'pp'),ok:(D,i)=>Math.abs(D.trk[i])<0.5},
 {k:'vix',n:'VIX (prior close)',d:'daily only, regime input',c:C.a,f:()=>fx(day().vix),ok:D=>!D.uncertain}
];
function spark(id,arr,color){
  const o=CV(id);clear(o);const ctx=o.ctx;const a=arr.filter(v=>v!=null);if(a.length<2)return;const [lo,hi]=rng(a,.1);
  const X=k=>2+(o.w-4)*k/(Math.max(arr.length-1,8)),Y=v=>2+(o.h-4)*(1-(v-lo)/(hi-lo));
  if(lo<0&&hi>0){ctx.strokeStyle=C.line2;ctx.beginPath();ctx.moveTo(0,Y(0));ctx.lineTo(o.w,Y(0));ctx.stroke();}
  const pts=arr.map((v,k)=>v==null?null:[X(k),Y(v)]);ctx.beginPath();let first=null,lastp=null;pts.forEach(p=>{if(!p)return;if(!first){first=p;ctx.moveTo(p[0],o.h);ctx.lineTo(p[0],p[1]);}else ctx.lineTo(p[0],p[1]);lastp=p;});
  ctx.lineTo(lastp[0],o.h);ctx.closePath();const gr=ctx.createLinearGradient(0,0,0,o.h);gr.addColorStop(0,color+'55');gr.addColorStop(1,color+'05');ctx.fillStyle=gr;ctx.fill();
  line(ctx,pts,color,1.3);ctx.fillStyle=color;ctx.beginPath();ctx.arc(lastp[0],lastp[1],2.2,0,7);ctx.fill();
}
function initCards(){
  $('inputs').innerHTML=CARDS.map((c,k)=>'<div class="card" id="card'+k+'" style="--cc:'+c.c+'"><span class="n">'+c.n+'</span><span class="val" id="cv'+k+'"></span><span class="d">'+c.d+'</span><canvas id="sp'+k+'" data-h="20"></canvas></div>').join('');
}
function renderCards(D,i){
  CARDS.forEach((c,k)=>{let v,arr;
    if(c.k==='vix'){v=D.vix;arr=DK.days.slice(0,S.d+1).map(x=>x.vix);}
    else{v=D[c.k][i];arr=D[c.k].slice(0,i+1);}
    $('cv'+k).innerHTML='<span style="color:'+(c.k==='rvol'||c.k==='semis'||c.k==='vix'?C.txt:col(v))+'">'+(v==null?'-':c.f(v))+'</span>';
    const ok=c.ok(D,i);$('card'+k).classList.toggle('dim',!ok);spark('sp'+k,arr,c.c);});
}
// ======================= signal sphere =======================
let PART=null,rot=0;
function initSphere(){
  PART=[];DK.days.forEach((D,di)=>{for(let k=0;k<D.n;k++){const lon=2*Math.PI*(k+0.9*di/DK.days.length)/D.n;const lat=clamp((D.score[k]-4)/4*0.93+clamp((D.vd[k]||0),-0.8,0.8)*0.12,-0.99,0.99);
    PART.push({di,k,lon,lat});}});
}
function decColor(D,k){const d=D.dec[k];return d==='SOXL'?C.g:d==='SOXX'?C.c:d.startsWith('HOLD')?C.a:'#5b7089';}
function drawSphere(){
  const o=CV('cv_sphere');clear(o);const ctx=o.ctx;const D=day(),i=S.i;const cx=o.w/2,cy=o.h/2+4,R=Math.min(o.w*0.40,o.h*0.43);
  rot+=0.004;
  // axis + ring labels
  ctx.strokeStyle='#162236';ctx.lineWidth=1;ctx.beginPath();ctx.moveTo(cx,cy-R*1.12);ctx.lineTo(cx,cy+R*1.12);ctx.stroke();
  for(let s=0;s<=8;s+=2){const y=cy-R*((s-4)/4*0.93);ctx.beginPath();ctx.moveTo(cx-4,y);ctx.lineTo(cx+4,y);ctx.stroke();txt(ctx,s+'/8',cx+8,y+3,C.dim2,8);}
  txt(ctx,'(SOXL 8/8)',cx,cy-R*1.16,C.g,10,'center');txt(ctx,'(CASH 0/8)',cx,cy+R*1.25,C.a,10,'center');
  const TILT=0.42,TC=Math.cos(TILT),TS=Math.sin(TILT);const proj=[];
  const dayStart=PART.findIndex(p=>p.di===S.d);
  for(let n=0;n<PART.length;n++){const p=PART[n];const L=p.lon+rot;const cl=Math.cos(p.lat);const x=cl*Math.sin(L),y0=Math.sin(p.lat),z0=cl*Math.cos(L);
    const y=y0*TC-z0*TS,z=y0*TS+z0*TC;proj.push([cx+x*R,cy-y*R,z]);}
  // limb
  const bg=ctx.createRadialGradient(cx-R*.3,cy-R*.3,R*.1,cx,cy,R);bg.addColorStop(0,'rgba(40,80,140,.16)');bg.addColorStop(1,'rgba(10,20,40,.05)');ctx.fillStyle=bg;ctx.beginPath();ctx.arc(cx,cy,R,0,7);ctx.fill();
  ctx.strokeStyle='rgba(80,120,170,.35)';ctx.beginPath();ctx.arc(cx,cy,R,0,7);ctx.stroke();
  const cur=dayStart+i;
  ctx.globalCompositeOperation='lighter';
  for(let n=0;n<PART.length;n++){const p=PART[n],q=proj[n];const Dd=DK.days[p.di];const isDay=p.di===S.d;const fut=isDay&&p.k>i;
    const depth=(q[2]+1)/2;const a=(isDay?(fut?0.2:1):0.45+0.5*depth)*(0.35+0.65*depth);
    ctx.globalAlpha=Math.min(1,a);ctx.fillStyle=isDay&&!fut?decColor(Dd,p.k):(fut?'#2a3a52':decColor(Dd,p.k));
    const sz=isDay&&!fut?3:1.7;ctx.fillRect(q[0]-sz/2,q[1]-sz/2,sz,sz);}
  ctx.globalAlpha=1;ctx.globalCompositeOperation='source-over';
  // today's path through the shell (front-facing segments only)
  ctx.lineWidth=1;ctx.strokeStyle='rgba(53,214,255,.35)';ctx.beginPath();let pen=false;
  for(let k=0;k<=i;k++){const q=proj[dayStart+k];if(q[2]<0){pen=false;continue;}if(!pen){ctx.moveTo(q[0],q[1]);pen=true;}else ctx.lineTo(q[0],q[1]);}ctx.stroke();
  // trade arcs (entry -> exit)
  D.events.filter(e=>e.k==='EXIT'&&e.i<=i).forEach(e=>{const en=D.events.filter(x=>x.k==='ENTRY'&&x.i<=e.i).slice(-1)[0];if(!en)return;const a=proj[dayStart+en.i],b=proj[dayStart+e.i];if(a[2]<0&&b[2]<0)return;
    ctx.strokeStyle=e.tone==='g'?C.g:C.r;ctx.lineWidth=1.4;ctx.beginPath();ctx.moveTo(a[0],a[1]);ctx.quadraticCurveTo((a[0]+b[0])/2+(cx-(a[0]+b[0])/2)*0.5,(a[1]+b[1])/2+(cy-(a[1]+b[1])/2)*0.5,b[0],b[1]);ctx.stroke();});
  // now marker (always drawn; a pulse ring)
  const q=proj[cur];const pulse=(Date.now()%1400)/1400;const front=q[2]>=0;
  ctx.globalAlpha=front?1:.45;ctx.fillStyle='#fff';ctx.beginPath();ctx.arc(q[0],q[1],3.2,0,7);ctx.fill();
  ctx.strokeStyle='rgba(255,255,255,'+(0.6*(1-pulse))+')';ctx.beginPath();ctx.arc(q[0],q[1],4+pulse*14,0,7);ctx.stroke();ctx.globalAlpha=1;
  txt(ctx,'NOW '+D.t[i]+' - '+D.score[i]+'/8 - '+D.dec[i],q[0]+9,q[1]-6,'#fff',9);
  // centre readout
  ctx.fillStyle='rgba(6,10,18,.62)';ctx.fillRect(cx-70,cy-26,140,52);
  txt(ctx,'CHECKLIST',cx,cy-12,C.dim,8.5,'center');txt(ctx,D.score[i]+' / 8',cx,cy+10,D.score[i]===8?C.g:C.txt,22,'center');
}
// ======================= orbit (position + events) =======================
function renderOrbit(D,i){
  const inpos=D.pt[i]!=null;let h='';
  const tk=inpos?D.pt[i]:D.would[i];
  if(inpos){
    const pnl=D.pu[i],pct=(D.ppx[i]/D.pe[i]-1)*100;const prog=clamp((D.ppx[i]-D.pst[i])/(D.ptg[i]-D.pst[i]),0,1);
    const pos=v=>clamp((v-D.pst[i])/(D.ptg[i]-D.pst[i]),0,1)*100;
    const risk=D.psh[i]*(D.pe[i]-D.pst[i]);const rp=risk/D.nav[i]*100;
    h+='<div class="ocard" style="border-left-color:'+C.g+'"><div class="row1"><span class="chip" style="background:'+C.g+'">HOLD</span><span class="bn '+(pnl>=0?'glow-g':'glow-r')+'">'+sg(pct,2,'%')+'</span></div>'
     +'<div class="nm">'+D.pt[i]+' &middot; LONG '+D.psh[i]+' sh &middot; since '+D.pet[i]+'</div>'
     +'<div class="segs">'+Array.from({length:20},(_,k)=>'<i class="'+(k<prog*20?'on':'')+'" style="'+(k<prog*20?'background:'+(pnl>=0?C.g:C.r):'')+'"></i>').join('')+'</div>'
     +'<div class="sub">stop &#9664; range &#9654; target</div>'
     +'<div class="lad"><div class="tr"></div><div class="mk" style="left:'+pos(D.pe[i])+'%;background:#fff"><label style="color:#fff">ENTRY</label></div><div class="mk" style="left:'+pos(D.ppx[i])+'%;background:'+C.y+'"><label style="color:'+C.y+';top:26px">LAST</label></div></div>'
     +'<div class="kv"><div><small>ENTRY</small><b>'+fx(D.pe[i])+'</b></div><div><small>STOP ('+D.pg[i]+')</small><b class="r">'+fx(D.pst[i])+'</b></div><div><small>TARGET</small><b class="g">'+fx(D.ptg[i])+'</b></div>'
     +'<div><small>LAST</small><b>'+fx(D.ppx[i])+'</b></div><div><small>OPEN P&amp;L</small><b style="color:'+col(pnl)+'">'+money(pnl,2)+'</b></div><div><small>RISK TO STOP</small><b>'+fx(rp,2)+'% NAV</b></div></div></div>';
  }else{
    const dc=D.dec[i];const lab=D.blk[i]?'BLOCKED':dc==='CASH'?'CASH':dc;const sc=D.score[i];
    const ch=lab==='CASH'?C.dim:lab==='BLOCKED'?C.a:C.y;
    h+='<div class="ocard" style="border-left-color:'+ch+'"><div class="row1"><span class="chip" style="background:'+ch+'">'+(lab==='CASH'?'FLAT':lab==='BLOCKED'?'BLOCK':'SIGNAL')+'</span><span class="bn" style="color:'+(sc===8?C.g:C.txt)+'">'+sc+'<span class="mut" style="font-size:18px">/8</span></span></div>'
     +'<div class="nm">'+(lab==='CASH'?'STAY IN CASH':lab==='BLOCKED'?'ENTRY BLOCKED':'ENTER '+lab)+' &middot; '+D.win[i].toUpperCase()+'</div>'
     +'<div class="segs">'+Array.from({length:8},(_,k)=>'<i class="'+(k<sc?'on':'')+'"></i>').join('')+'</div>'
     +'<div class="sub">'+(D.blk[i]||D.reason[i])+'</div>'
     +'<div class="kv"><div><small>WOULD-BE</small><b>'+D.would[i]+'</b></div><div><small>REGIME</small><b>'+(D.uncertain?'UNCERTAIN':'NORMAL')+'</b></div><div><small>CATALYST</small><b>'+(D.cat[i]||'none')+'</b></div></div></div>';
  }
  const ev=D.events.filter(e=>e.i<=i).reverse();
  const cmap={g:C.g,r:C.r,b:C.b,a:C.a,c:C.c};
  h+='<div class="sub" style="margin-top:2px">EVENT FEED &middot; '+ev.length+' today</div><div class="ev">'+(ev.length?ev.map(e=>'<div style="--cc:'+cmap[e.tone]+'"><div class="tp" style="background:none;border:0;padding:0"><span><i>'+e.k+'</i>'+e.txt+'</span><span>'+D.t[e.i]+'</span></div><div class="sb">'+e.sub+'</div></div>').join(''):'<div style="--cc:#46586e"><div class="sb">no events yet today</div></div>')+'</div>';
  $('orbit').innerHTML=h;
}
// ======================= wires (SVG) =======================
function drawWires(){
  const sh=$('shell');const svg=$('wires');const R0=sh.getBoundingClientRect();const D=day(),i=S.i;
  const sph=$('cv_sphere').getBoundingClientRect();const cx=sph.left-R0.left+sph.width/2,cy=sph.top-R0.top+sph.height/2+4,R=Math.min(sph.width*0.40,sph.height*0.43);
  let p='';CARDS.forEach((c,k)=>{const e=$('card'+k).getBoundingClientRect();const x0=e.right-R0.left+3,y0=e.top-R0.top+e.height/2;
    const ang=-0.5+k/(CARDS.length-1)*1.0;const x1=cx-R*Math.cos(ang*0.9)+4,y1=cy+R*Math.sin(ang*0.9)*0.9;const ok=c.ok(D,i);
    p+='<path d="M'+x0+','+y0+' C'+(x0+90)+','+y0+' '+(x1-110)+','+y1+' '+x1+','+y1+'" stroke="'+c.c+'" style="opacity:'+(ok?.75:.22)+'"/>';});
  const oc=$('orbit').firstElementChild.getBoundingClientRect();const ox=oc.left-R0.left-2,oy=oc.top-R0.top+oc.height/2;
  [[-0.35,C.y],[0,C.g],[0.35,C.r]].forEach(([a,cc],k)=>{const x1=cx+R*Math.cos(a),y1=cy+R*Math.sin(a)*0.7;p+='<path d="M'+x1+','+y1+' C'+(x1+90)+','+y1+' '+(ox-90)+','+(oy+(k-1)*12)+' '+ox+','+(oy+(k-1)*12)+'" stroke="'+cc+'" style="opacity:.5"/>';});
  svg.innerHTML=p;
}
// ======================= fund meters =======================
function renderMeters(D,i){
  const nav=D.nav[i],dayPct=(nav/D.dsn-1),dd=1-nav/D.hwm[i];const lim=CFG.daily_loss;
  const used=clamp(Math.max(0,-dayPct)/lim,0,1);const colr=used>=1?C.r:used>=.5?C.a:C.g;
  const ddc=dd>=CFG.dd_suspend?C.r:dd>=CFG.dd_review?C.a:C.g;
  const inpos=D.pt[i]!=null;const risk=inpos?D.psh[i]*(D.pe[i]-D.pst[i])/nav:0;const rpt=CFG.risk_per_trade;
  const prog=(nav-CFG.start)/(CFG.start*CFG.monthly_target);
  const M=[];
  M.push('<div class="meter"><div class="lb"><span>Daily loss used</span><span>limit -'+(lim*100).toFixed(0)+'%</span></div><div class="mv" style="color:'+colr+'">'+sg(dayPct*100,2,'%')+' <span class="mut" style="font-size:11px">'+(used*100).toFixed(0)+'% used</span></div>'
    +'<div class="bar"><i style="width:'+used*100+'%;background:'+colr+'"></i><u style="left:50%"></u><u class="r" style="left:100%"></u></div><div class="bar-s"><span>0</span><span>50%</span><span>-1% = exit &amp; stop</span></div></div>');
  M.push('<div class="meter"><div class="lb"><span>Drawdown vs high-water</span><span>3% review / 5% suspend</span></div><div class="mv" style="color:'+ddc+'">'+(dd>0?'-':'')+(dd*100).toFixed(2)+'%</div>'
    +'<div class="bar"><i style="width:'+clamp(dd/CFG.dd_suspend,0,1)*100+'%;background:'+ddc+'"></i><u class="a" style="left:'+CFG.dd_review/CFG.dd_suspend*100+'%"></u><u class="r" style="left:100%"></u></div><div class="bar-s"><span>0</span><span>3% pause</span><span>5% suspend</span></div></div>');
  M.push('<div class="meter"><div class="lb"><span>Trades used today</span><span>max '+CFG.max_trades+'</span></div><div class="mv">'+D.td[i]+' <span class="mut" style="font-size:11px">of '+CFG.max_trades+'</span></div>'
    +'<div class="pips">'+Array.from({length:CFG.max_trades},(_,k)=>'<i class="'+(k<D.td[i]?'on':'')+'"></i>').join('')+'</div><div class="bar-s"><span>losses today '+D.ld[i]+' of '+CFG.max_losses+'</span><span>2 losses = done</span></div></div>');
  M.push('<div class="meter"><div class="lb"><span>Open risk to stop</span><span>plan '+(rpt*100).toFixed(1)+'% NAV</span></div><div class="mv" style="color:'+(risk>rpt*1.02?C.r:C.txt)+'">'+(inpos?(risk*100).toFixed(2)+'%':'flat')+'</div>'
    +'<div class="bar"><i style="width:'+clamp(risk/rpt,0,1)*100+'%;background:'+C.c+'"></i><u class="a" style="left:100%"></u></div><div class="bar-s"><span>0</span><span>stop ratchets up &rarr; risk shrinks</span></div></div>');
  M.push('<div class="meter"><div class="lb"><span>10% month objective</span><span>flag only, never raises risk</span></div><div class="mv" style="color:'+col(prog)+'">'+sg(prog*100,0,'%')+' <span class="mut" style="font-size:11px">of $'+(CFG.start*CFG.monthly_target).toLocaleString()+'</span></div>'
    +'<div class="bar"><i style="width:'+clamp(prog,0,1)*100+'%;background:'+(prog>=0?C.g:C.r)+'"></i></div><div class="bar-s"><span>'+money(nav-CFG.start)+'</span><span>&nbsp;</span></div></div>');
  $('meters').innerHTML=M.join('');
  const st=D.fs[i]?'<span class="pill r">'+D.fs[i].toUpperCase()+'</span>':'<span class="pill g">TRADING ENABLED</span>';
  $('fstate').innerHTML=st+'<span class="pill c">WINDOW: '+D.win[i].toUpperCase()+'</span><span class="pill '+(D.uncertain?'a':'b')+'">VIX REGIME: '+(D.uncertain?'UNCERTAIN':'NORMAL')+(D.vix==null?'':' ('+fx(D.vix)+')')+'</span>'
    +(D.cat[i]?'<span class="pill a">CATALYST: '+D.cat[i]+'</span>':'')+(D.blk[i]?'<span class="pill a">'+D.blk[i]+'</span>':'');
}
function renderAlerts(D,i){
  const a=D.alerts.filter(x=>x.i<=i).reverse();$('al_n').textContent=a.length+' today';
  const cm=r=>/VIX|-/.test(r)&&/-\d/.test(r)?C.r:/RVOL/.test(r)?C.y:/VWAP/.test(r)?C.c:/breakout/.test(r)?C.g:/breakdown/.test(r)?C.r:/move/.test(r)?C.a:C.txt;
  $('alerts').innerHTML=a.slice(0,60).map(x=>'<div><span class="mut">'+D.t[x.i]+'</span><span style="color:'+C.c+'">'+x.tk+'</span><span style="color:'+cm(x.rule)+'">'+x.rule+' <span class="mut">'+x.msg+'</span></span></div>').join('')||'<div class="mut">no alerts yet today</div>';
}
// ======================= edge significance =======================
function drawCorr(){
  const o=CV('cv_corr');clear(o);const ctx=o.ctx;const K=DK.corr.tk,n=K.length,m=DK.corr.m;const l=34,t=16,cw=(o.w-l-4)/n,ch=(o.h-t-4)/n;
  K.forEach((a,r)=>{txt(ctx,a,l-3,t+r*ch+ch/2+3,C.dim,8,'right');txt(ctx,a,l+r*cw+cw/2,t-4,C.dim,8,'center');
    K.forEach((b,c)=>{const v=m[r][c];const al=clamp((v-0.4)/0.6,0.05,1);ctx.fillStyle=r===c?'#12304a':'rgba(53,214,255,'+al*0.65+')';ctx.fillRect(l+c*cw+1,t+r*ch+1,cw-2,ch-2);txt(ctx,v.toFixed(2).replace('0.','.'),l+c*cw+cw/2,t+r*ch+ch/2+3,r===c?C.dim2:'#fff',8.5,'center');});});
}
function drawPass(){
  const o=CV('cv_pass');clear(o);const ctx=o.ctx;const P=DK.pass;const rh=(o.h-6)/P.length;
  P.forEach((p,k)=>{const y=4+k*rh;const cc=p.v>.5?C.g:p.v>.25?C.a:C.r;txt(ctx,p.n,2,y+rh*0.7,C.dim,8.5);const x0=118,w=o.w-x0-34;ctx.fillStyle='#101b2d';ctx.fillRect(x0,y+3,w,rh-7);ctx.fillStyle=cc;ctx.fillRect(x0,y+3,w*p.v,rh-7);txt(ctx,(p.v*100).toFixed(0)+'%',o.w-2,y+rh*0.7,C.txt,9,'right');});
}
function drawCum(){
  const o=CV('cv_cum');clear(o);const ctx=o.ctx;const l=40,r=o.w-6,t=14,b=o.h-12;const T=DK.trades;const ser={SOXL:[0],SOXX:[0],ALL:[0]};
  T.forEach(x=>{['SOXL','SOXX'].forEach(k=>ser[k].push(ser[k][ser[k].length-1]+(x.tk===k?x.net:0)));ser.ALL.push(ser.ALL[ser.ALL.length-1]+x.net);});
  const [lo,hi]=rng([].concat(ser.SOXL,ser.SOXX,ser.ALL,[0]),.1);const n=T.length;const X=k=>l+(r-l)*k/Math.max(n,1),Y=v=>t+(b-t)*(1-(v-lo)/(hi-lo));
  grid(o,l,r,t,b,3);for(let k=0;k<=3;k++)txt(ctx,money(lo+(hi-lo)*(3-k)/3),l-3,t+(b-t)*k/3+3,C.dim,8,'right');
  ctx.strokeStyle=C.line2;ctx.beginPath();ctx.moveTo(l,Y(0));ctx.lineTo(r,Y(0));ctx.stroke();
  [['SOXL',C.g],['SOXX',C.c],['ALL',C.a]].forEach(([k,cc],j)=>{glowLine(ctx,ser[k].map((v,q)=>[X(q),Y(v)]),cc,1.4);txt(ctx,k+' '+money(ser[k][n]),l+4+j*90,t-4,cc,8.5);});
  const nd=T.filter(x=>x.d<=day().date).length;ctx.strokeStyle=C.y;ctx.beginPath();ctx.moveTo(X(nd),t);ctx.lineTo(X(nd),b);ctx.stroke();
}
function drawBoot(){
  const o=CV('cv_boot');clear(o);const ctx=o.ctx;const B=DK.boot;if(!B.hist){txt(ctx,'not enough trades',10,20,C.dim);return;}
  const l=8,r=o.w-8,t=24,b=o.h-18;const lo=B.edges[0],hi=B.edges[B.edges.length-1];const X=v=>l+(r-l)*(v-lo)/(hi-lo);const mx=Math.max(...B.hist);
  B.hist.forEach((h,k)=>{const x=X(B.edges[k]),w=X(B.edges[k+1])-x-1,y=b-(b-t)*h/mx;const mid=(B.edges[k]+B.edges[k+1])/2;
    ctx.fillStyle=mid>=0?'rgba(61,232,168,.55)':'rgba(165,139,245,.6)';ctx.fillRect(x,y,w,b-y);});
  ctx.fillStyle='rgba(255,255,255,.07)';ctx.fillRect(X(B.lo),t,X(B.hi)-X(B.lo),b-t);
  ctx.strokeStyle='#fff';ctx.setLineDash([3,3]);ctx.beginPath();ctx.moveTo(X(0),t);ctx.lineTo(X(0),b);ctx.stroke();ctx.setLineDash([]);
  ctx.strokeStyle=C.y;ctx.beginPath();ctx.moveTo(X(B.mean),t);ctx.lineTo(X(B.mean),b);ctx.stroke();
  txt(ctx,'mean '+sg(B.mean,2,'%')+'  95% CI ['+B.lo.toFixed(2)+', '+B.hi.toFixed(2)+']  P(mean>0) '+(B.p_pos*100).toFixed(0)+'%',l,12,C.y,9);
  txt(ctx,lo.toFixed(1)+'%',l,o.h-4,C.dim);txt(ctx,'0',X(0),o.h-4,C.dim,9,'center');txt(ctx,hi.toFixed(1)+'%',r,o.h-4,C.dim,9,'right');
}
// ======================= decision =======================
function renderDecision(D,i){
  const m=D.chk[i];const px=D.c[i];
  const R=[
   ['TIM',ITEMS[0],bit(m,0),0.6,D.win[i]],
   ['VWP',ITEMS[1],bit(m,1),clamp(D.vd[i]/0.5,-1,1),sg(D.vd[i],2,'% vs VWAP')],
   ['BRK',ITEMS[2],bit(m,2),D.orh[i]==null?-0.3:clamp((px/D.orh[i]-1)*100/0.4,-1,1),D.orh[i]==null?'range forming':sg((px/D.orh[i]-1)*100,2,'% vs 30m high')],
   ['HLH',ITEMS[3],bit(m,3),0.6,bit(m,3)?'3 higher highs/lows':'no HH/HL run'],
   ['VOL',ITEMS[4],bit(m,4),clamp(((D.rvol[i]||0)-1.5)/1.5,-1,1),'RVOL '+fx(D.rvol[i])+'x / 1.5x'],
   ['QQQ',ITEMS[5],bit(m,5),clamp(D.qd[i]/0.4,-1,1),sg(D.qd[i],2,'% vs VWAP')],
   ['SEM',ITEMS[6],bit(m,6),clamp((D.semis[i]-3.5)/2.5,-1,1),D.semis[i]+'/6 above (need 4)'],
   ['CAT',ITEMS[7],bit(m,7),0.6,D.cat[i]||'clear']];
  // value column (second line style): rebuild with value text
  $('sstack').innerHTML=R.map(r=>'<div class="srow"><span class="'+(r[2]?'g':'r')+'" style="font-weight:700">'+r[0]+'</span><span class="nm"><b>'+r[1].slice(0,46)+'</b> <span class="'+(r[2]?'g':'r')+'">'+r[4]+'</span></span><span class="sx"><i class="'+(r[2]?'p':'f')+'" style="width:'+Math.abs(r[3])*50+'%"></i></span></div>').join('');
  const sc=D.score[i];$('st_head').innerHTML='STATE &middot; <b class="'+(sc===8?'g':sc>=6?'c':'a')+'">'+sc+' of 8 pass</b> &middot; would-be '+D.would[i];
  const w=ready(D,i);
  $('dw').innerHTML=[['SOXL READINESS',w[0],C.g,sc+'/8 checks'],['SOXX FALLBACK',w[1],C.c,'5 moderate conditions'],['STAY CASH',w[2],C.a,'default']].map(x=>'<div class="hbar"><div class="t"><span>'+x[0]+'</span><b>'+x[1].toFixed(3)+'</b></div><div class="b"><i style="width:'+x[1]*100+'%;background:'+x[2]+'"></i></div></div>').join('')
    +'<div class="sub">readiness shares, not probabilities</div>';
  // triangle
  const o=CV('cv_tri');clear(o);const ctx=o.ctx;const cx=o.w/2,top=[cx,18],bl=[cx-72,o.h-30],br=[cx+72,o.h-30];
  ctx.strokeStyle=C.line2;ctx.beginPath();ctx.moveTo(...top);ctx.lineTo(...br);ctx.lineTo(...bl);ctx.closePath();ctx.stroke();
  ctx.strokeStyle='#111b2b';[[top,[(bl[0]+br[0])/2,bl[1]]],[bl,[(top[0]+br[0])/2,(top[1]+br[1])/2]],[br,[(top[0]+bl[0])/2,(top[1]+bl[1])/2]]].forEach(([a,b])=>{ctx.beginPath();ctx.moveTo(...a);ctx.lineTo(...b);ctx.stroke();});
  txt(ctx,'SOXL',top[0],12,C.g,9,'center');txt(ctx,'SOXX',br[0]+8,br[1]+14,C.c,9,'center');txt(ctx,'CASH',bl[0]-8,bl[1]+14,C.a,9,'center');
  const P=k=>{const q=ready(D,k);return [q[0]*top[0]+q[1]*br[0]+q[2]*bl[0],q[0]*top[1]+q[1]*br[1]+q[2]*bl[1]];};
  for(let k=0;k<=i;k++){const p=P(k);ctx.fillStyle='rgba(53,214,255,'+(0.12+0.5*k/Math.max(i,1))+')';ctx.beginPath();ctx.arc(p[0],p[1],1.6,0,7);ctx.fill();}
  const cp=P(i);const g=ctx.createRadialGradient(cp[0],cp[1],0,cp[0],cp[1],14);g.addColorStop(0,'rgba(255,255,255,.95)');g.addColorStop(.3,'rgba(120,180,255,.5)');g.addColorStop(1,'rgba(120,180,255,0)');ctx.fillStyle=g;ctx.beginPath();ctx.arc(cp[0],cp[1],14,0,7);ctx.fill();
  // decision mix today
  const cnt={SOXL:0,SOXX:0,CASH:0,HOLD:0};for(let k=0;k<=i;k++){const d=D.dec[k];cnt[d.startsWith('HOLD')?'HOLD':d]++;}const tot=i+1;
  $('dmix').innerHTML=[['STAY CASH',cnt.CASH,C.a],['SOXL SIGNAL',cnt.SOXL,C.g],['SOXX SIGNAL',cnt.SOXX,C.c],['HOLDING',cnt.HOLD,C.y]].map(x=>'<div class="hbar"><div class="t"><span>'+x[0]+'</span><b>'+x[1]+' &middot; '+(x[1]/tot*100).toFixed(0)+'%</b></div><div class="b"><i style="width:'+x[1]/tot*100+'%;background:'+x[2]+'"></i></div></div>').join('');
  const act=D.pt[i]?'HOLD '+D.pt[i]:D.blk[i]?'BLOCKED - STAY CASH':D.dec[i]==='CASH'?'STAY CASH':'TAKE '+D.dec[i];
  $('dchips').innerHTML='<span class="pill '+(act.startsWith('STAY')||act.startsWith('BLOCK')?'a':'g')+'" style="font-size:11px;padding:3px 9px">'+act+'</span><span class="pill c">SCORE '+sc+'/8</span><span class="pill">RVOL '+fx(D.rvol[i])+'x</span><span class="pill g">RULE CHECK '+DK.fund.compliance+'</span><span class="pill">'+D.reason[i].slice(0,48)+'</span>';
}
// ======================= master render =======================
function render(quiet){
  const D=day(),i=S.i;
  renderHeader(D,i);renderMarquee(D,i);drawPrice(D,i);drawVol(D,i);drawEdge(D,i);renderCards(D,i);renderOrbit(D,i);renderMeters(D,i);renderAlerts(D,i);renderDecision(D,i);
  drawNav();drawTradeBars();drawDayLoss();drawPnlHist();drawCum();
  $('scrub').max=D.n-1;$('scrub').value=i;drawWires();
  $('playbtn').textContent=S.playing?'\u275A\u275A PAUSE':'\u25B6 PLAY';$('playbtn').classList.toggle('on',S.playing);
  $('rstat').textContent=S.playing?'REPLAYING':'PAUSED';
  if(!quiet)history.replaceState(null,'','#d='+D.date+'&i='+i);
}
function step(n){const D=day();S.i=clamp(S.i+n,0,D.n-1);if(S.i>=D.n-1&&S.playing&&n>0){play(false);}render();}
function play(on){S.playing=on;clearInterval(S.timer);if(on){if(S.i>=day().n-1)S.i=0;S.timer=setInterval(()=>step(1),700/S.speed);}render();}
function setDay(k,i){S.d=k;S.i=clamp(i==null?0:i,0,day().n-1);play(false);}
function init(){
  initCards();initSphere();
  $('daysel').innerHTML=DK.days.map((D,k)=>'<option value="'+k+'">'+D.date+(D.events.some(e=>e.k==='ENTRY')?' ('+D.events.filter(e=>e.k==='ENTRY').length+' trade'+(D.events.filter(e=>e.k==='ENTRY').length>1?'s':'')+')':'')+'</option>').join('');
  $('daysel').onchange=e=>setDay(+e.target.value,0);
  $('playbtn').onclick=()=>play(!S.playing);
  $('b_prev').onclick=()=>{play(false);step(-1);};$('b_next').onclick=()=>{play(false);step(1);};
  $('b_start').onclick=()=>{play(false);S.i=0;render();};$('b_end').onclick=()=>{play(false);S.i=day().n-1;render();};
  $('speed').onchange=e=>{S.speed=+e.target.value;if(S.playing)play(true);};
  $('scrub').oninput=e=>{play(false);S.i=+e.target.value;render();};
  document.addEventListener('keydown',e=>{if(e.target.tagName==='SELECT')return;if(e.code==='Space'){e.preventDefault();play(!S.playing);}else if(e.code==='ArrowRight'){step(1);}else if(e.code==='ArrowLeft'){step(-1);}});
  const hp=new URLSearchParams(location.hash.slice(1));let k=S.d,i=null;
  if(hp.get('d')){const f=DK.days.findIndex(D=>D.date===hp.get('d'));if(f>=0)k=f;}
  else{ // default: latest session that has a trade, paused while the position is open
    for(let q=DK.days.length-1;q>=0;q--){if(DK.days[q].events.some(e=>e.k==='ENTRY')){k=q;break;}}
    const en=DK.days[k].events.filter(e=>e.k==='ENTRY')[0];const ex=DK.days[k].events.filter(e=>e.k==='EXIT')[0];i=en?Math.round(en.i+(ex?ex.i-en.i:20)*0.6):0;}
  if(hp.get('i')!=null)i=+hp.get('i');
  $('daysel').value=k;S.d=k;S.i=clamp(i==null?0:i,0,DK.days[k].n-1);
  if(hp.get('play')==='1'){S.speed=+(hp.get('speed')||1);$('speed').value=S.speed;}
  ['cv_corr','cv_pass','cv_boot'].forEach(CV);drawCorr();drawPass();drawBoot();
  if(hp.get('selftest')==='1'){let n=0,err='';try{DK.days.forEach((D,k)=>{S.d=k;[0,1,2,Math.floor(D.n/3),Math.floor(D.n/2),D.n-2,D.n-1].concat(D.events.map(e=>e.i)).forEach(q=>{S.i=clamp(q,0,D.n-1);render(true);drawSphere();n++;});});}catch(e){err=String(e)+' d='+S.d+' i='+S.i;}
    document.title=err?'SELFTEST FAIL '+err:'SELFTEST OK '+n;S.d=DK.days.length-1;}
  render();if(hp.get('play')==='1')play(true);
  (function loop(){drawSphere();requestAnimationFrame(loop);})();
  let rz;window.addEventListener('resize',()=>{clearTimeout(rz);rz=setTimeout(()=>{Object.values(cvs).forEach(o=>o.fit());drawCorr();drawPass();drawBoot();render();},120);});
}
init();
})();
