/* CyberStudio interaction models. Geometry in millimetres with +Y up. */
window.studyFactories=Object.create(null);
window.studyKit=function(item,stage){
  const T=THREE;
  const val=(key,fallback,title)=>{
    for(const g of item.groups)if(!title||title===g.title){
      const r=g.rows.find(r=>r.key===key); if(r)return r.value;
    }
    return fallback;
  };
  function add(parent,o,x=0,y=0,z=0){
    if(parent)parent.add(o);
    o.position.set(x,y,z);
    return o;
  }
  const group=(p,...v)=>add(p,new T.Group(),...v);
  function mat(c,m=.05,r=.45,options={}){
    const material=new T.MeshStandardMaterial({color:new T.Color(c).convertSRGBToLinear(),metalness:m,roughness:r,envMapIntensity:1.12,...options});
    return material;
  }
  function mesh(p,g,m,...a){
    const o=new T.Mesh(g,m?.isMaterial||Array.isArray(m)?m:mat(m));
    o.castShadow=!m?.transparent||m.opacity>.45;o.receiveShadow=true;
    return add(p,o,...a);
  }
  function box(p,w,h,d,m,x=0,y=0,z=0,r=0){
    // A rounded box keeps the requested outer dimensions including its fillet.
    r=Math.max(0,Math.min(r,Math.min(w,h,d)*.4999));
    const n=r?7:1,g=new T.BoxGeometry(w,h,d,n,n,n);
    if(r){
      const a=g.attributes.position,b=g.attributes.normal;
      const v=new T.Vector3(),u=v.clone(),half=new T.Vector3(w/2-r,h/2-r,d/2-r),neg=half.clone().negate();
      for(let i=0;i<a.count;i++){
        v.fromBufferAttribute(a,i);
        for(const k of ['x','y','z']){
          const q=v[k]/(half[k]+r);
          v[k]=Math.sign(q)*(half[k]+r*(Math.abs(q)*n-1)/(n-1));
        }
        u.copy(v).clamp(neg,half);v.sub(u).normalize();
        if(v.lengthSq()>.5)b.setXYZ(i,v.x,v.y,v.z);
        v.multiplyScalar(r).add(u);a.setXYZ(i,v.x,v.y,v.z);
      }
    }
    return mesh(p,g,m,x,y,z);
  }
  function cyl(p,rt,rb,h,m,x=0,y=0,z=0,n=48){return mesh(p,new T.CylinderGeometry(rt,rb,h,n),m,x,y,z)}
  function ball(p,rx,ry,rz,m,x=0,y=0,z=0){return mesh(p,new T.SphereGeometry(1,32,20).scale(rx,ry,rz),m,x,y,z)}
  function torus(p,r,t,m,x=0,y=0,z=0){return mesh(p,new T.TorusGeometry(r,t,12,64),m,x,y,z)}
  return {item,T,stage,group,val,mat,mesh,box,cyl,ball,torus};
};

// Compact tool models in millimetres, local +Y up. The operator drives
// bounded joint coordinates. Handle offsets travel with the selected link.
(() => {
'use strict';
const factories=window.studyFactories, PI=Math.PI, D=PI/180;
function tool(id,create){
  factories[id]=K=>{
    const {T,mat,group,mesh,box,cyl,ball,val,item}=K;
    const root=new T.Group();root.name=item.title;
    const steel=mat(0xc6cbd0,.81,.27),edge=mat(0xf4f6fa,.77,.18),dark=mat(0x525761,.76,.38);
    const black=mat(0x272833,.08,.49),ink=mat(0x141621,.18,.37),red=mat(0xce2438,.19,.34);
    function ring(p,x,y,z,r,inside,h,m,steps=56) {
      const s=new T.Shape();s.absarc(0,0,r,0,2*PI,false);
      const hole=new T.Path();hole.absarc(0,0,inside,0,2*PI,true);s.holes.push(hole);
      const o=flat(p,s,m,h,Math.min(.18,(r-inside)*.19,h*.22),steps);
      o.position.set(x,y,z);return o;
    }
    function flat(p,s,m,h,b=.18,segments=22) {
      const geo=new T.ExtrudeGeometry(s,{depth:h-b*2,bevelEnabled:b>0,bevelSize:b,bevelThickness:b,bevelSegments:3,curveSegments:segments});
      geo.translate(0,0,-h/2+b);geo.rotateX(-PI/2);
      return mesh(p,geo,m);
    }
    function stamp(p,points,m,h,b=.15,y=0){
      const s=new T.Shape();points.forEach(([x,z],i)=>s[i?'lineTo':'moveTo'](x,-z));s.closePath();
      const o=flat(p,s,m,h,b);o.position.y=y;return o;
    }
    function lathe(p,profile,m,x=0,y=0,z=0,n=48){
      const g=new T.LatheGeometry(profile.map(([a,r])=>new T.Vector2(r,a)),n);
      g.rotateZ(-PI/2);return mesh(p,g,m,x,y,z);
    }
    function shaft(p,x0,x1,r,m,y=0,z=0,r1=r,n=40){
      const o=cyl(p,r1,r,x1-x0,m,(x1+x0)/2,y,z,n);o.rotation.z=-PI/2;return o;
    }
    function hose(p,a,r,m,seg=24,sides=10){
      const v=a.map(q=>new T.Vector3(...q));
      return mesh(p,new T.TubeGeometry(new T.CatmullRomCurve3(v),seg,r,sides,false),m);
    }
    const V=(key,fallback)=>val(key,fallback,'Body'), L=V('size_x_mm',100);
    const obs=i=>Number(item.metrics[i].value);
    const out=(label,value,unit)=>({label,value:+value.toFixed(3),unit});
    const grip=(x,y,z,width)=>({x,y,z,width});
    const result=create({...K,root,L,obs,grip,steel,edge,dark,black,ink,red,ring,flat,stamp,lathe,shaft,hose,out,V});
    return {root,...result};
  };
}
tool('folding-corkscrew',({T,root,group,L,flat,stamp,mat,mesh,box,cyl,ball,steel,edge,dark,hose,val,obs,grip,out})=>{
  const mint=mat(0x63bcbc,.15,.29), inset=mat(0x327c83,.2,.42),h=L/2;
  const plate=[[-h+1,-6],[-h+4,-8],[-30,-8],[-10,-7],[8,-8],[h-4,-8],[h,-5],[h,4],[h-2,6],[38,6],[32,4],[26,4],[22,6],[10,6],[-1,5],[-10,7],[-h+4,7],[-h+1,4]];
  // The two folding elements sweep opposite sectors parallel to the table.
  const body=group(root);
  for(const sign of [-1,1]){
    stamp(body,plate,steel,.58,.15,sign*5.58);
    stamp(body,plate.map(([x,z])=>[x*.982,z*.94]),mint,1.9,.62,sign*6.6);
    for(const x of [-42,-13,44]){
      cyl(body,2,2,.4,edge,x,7.55*sign,0);
      cyl(body,.89,.89,.45,dark,x,7.6*sign,0);
    }
    box(body,17,.27,.85,inset,12,7.56*sign,-2,.12);
  }
  for(const x of [-42,-13,44])cyl(body,1.85,1.85,11.6,dark,x,0,0);
  const worm=group(body,-13,0,4),lever=group(body,44,0,-4);
  const pitch=val('helix_pitch',8.17),radius=val('coil_diameter',8)/2,wire=val('wire_diameter',2.4)/2,turns=val('turns',5);
  const pts=[[0,0,0],[4,0,0],[7,0,5],[10,0,9]];
  for(let i=0;i<=100;i++){const a=i/100*turns*2*PI;pts.push([11+pitch*i/100*turns,radius*Math.sin(a),5+radius*Math.cos(a)]);}
  hose(worm,pts,wire,dark,192,10);
  const tip=pts[pts.length-1];const point=cyl(worm,.06,wire,4,dark,tip[0]+.2,tip[1]+2,tip[2],12); point.rotation.z=-.11;
  stamp(lever,[[1,-2.5],[-7,-2.5],[-13,-5.8],[-32,-6],[-44,-5.2],[-50,-8],[-51,-6],[-49,1],[-41,1],[-39,-2],[-13,-1],[1,3]],steel,3.5,.5);
  box(lever,17,3.9,1.3,edge,-23,0,-4.6,.35);
  const grasp=grip(-30,6.6,-.52,15.72);
  return {grasp,action:'Unfold',update({u}){
    const a=Math.min(val('upper_stop',110),obs(1))*u;
    worm.rotation.y=-D*a;lever.rotation.y=-D*val('lever_upper_stop',175)*Math.min(1,u*1.45);
    return out('Worm angle',a,'°');
  }};
});
function cutters(spring){return ({T,root,L,group,stamp,flat,box,mat,ball,cyl,mesh,hose,steel,dark,edge,black,red,val,grip,out})=>{
  const pivot=val('pivot_x',0),arms=[],paint=mat(0x941733,.14,.24),rubber=mat(0x20212a,.09,.48);
  const axle=group(root,pivot,0,0);
  for(const sign of [-1,1]){
    const a=group(axle);arms.push(a);
    const reach=val(sign<0?'radius_1':'radius_2',spring?31:92),thick=spring?5.5:1.8,y=sign*(thick/2+.018);
    const sh=(pts,m,h,b=.1,Y=y)=>stamp(a,pts.map(([x,z])=>[x,z*sign]),m,h,b,Y);
    if(!spring){
      sh([[-49,13],[-43,8],[-24,6],[-11,2],[-4,-5],[13,-6.7],[reach-4,-1.9],[reach,-.35],[reach-2,.25],[11,.6],[4,4],[-7,6],[-28,11],[-47,17]],steel,thick,.16);
      sh([[9,.39],[reach-2,.08],[reach-6,-.8],[12,-1.58]],edge,.065,.012,y+sign*.91);
      const s=new T.Shape(),hole=new T.Path(),cx=-66,cz=-sign*17;
      s.absellipse(cx,cz,26.2,14.2,0,PI*2,false,sign*.07);
      hole.absellipse(cx-1.6,cz,20.1,9.1,0,2*PI,true,sign*.07);s.holes.push(hole);
      flat(a,s,paint,8,1.2,32);
      sh([[-48,8],[-41,7],[-30,7.5],[-29,10.5],[-42,17],[-45,14]],paint,5.7,.78,0);
      sh([[-43,9.4],[-34,8.5],[-32,9.8],[-44,13]],mat(0xb92b46,.19,.3),.35,.08,2.88);
    }else{
      sh([[-52,9],[-49,3],[-24,2],[-12,1],[-6,-7],[5,-8],[12,-7],[reach,-2.5],[reach-1,.05],[12,1.1],[5,5],[-4,8],[-17,8]],dark,thick,.35);
      sh([[6,-3.4],[reach-1,-2.35],[reach-.5,-.12],[9,.9]],edge,.22,.055,y+sign*2.75);
      const cord=[[-23,0,sign*5.5],[-38,0,sign*8],[-68,0,sign*16],[-96,0,sign*17],[-113,0,sign*13.5]];
      hose(a,cord,5.95,rubber,24,14);ball(a,6,5.93,5.93,rubber,...cord[4]);
      hose(a,[[-21,0,sign*5.5],[-24,0,sign*5.8],[-27,0,sign*6.2]],6.03,red,6,14);
    }
  }
  const cap=spring?5.9:2.15;
  cyl(axle,spring?7.7:6.5,spring?7.7:6.5,cap*2+.3,dark);cyl(axle,3.6,3.9,.8,edge,0,cap+.34,0);
  box(axle,4.2,.12,.61,dark,0,cap+.79,0,.04).rotation.y=-.61;
  let coil;
  if(spring){
    const points=[];for(let i=0;i<=90;i++){const theta=PI*12*i/90;points.push([Math.cos(theta)*2.1,Math.sin(theta)*2.1,12*(i/90-.5)]);}
    coil=hose(axle,points,.32,edge,120,8);coil.position.x=-17;
  }
  const max=val('upper_stop',spring?48:115),start=val('opening_start',max);
  const grasp=grip(pivot,0,0,spring?15.4:13);
  return {grasp,action:spring?'Squeeze':'Open',update({u}){
    const angle=spring?Math.min(max,start)*(1-u):Math.min(max,start)*u;
    arms[0].rotation.y=-angle*D/2;arms[1].rotation.y=angle*D/2;
    if(coil)coil.scale.z=Math.max(1.5,2.3+34*Math.tan(angle*D/2))/12;
    return out('Opening',angle,'°');
  }};
};}
tool('pivot-scissors',cutters(false));tool('spring-shears',cutters(true));
tool('syringe-plunger',({T,root,group,mesh,mat,box,cyl,lathe,shaft,black,ink,steel,edge,grip,val,obs,out,V})=>{
  const pp=mat(0xd6e5e7,.055,.26,{transparent:true,opacity:.34,depthWrite:false,side:T.DoubleSide});
  const tip=mat(0xb5ccdb,.03,.3,{transparent:true,opacity:.63,depthWrite:false,side:T.DoubleSide}),pale=mat(0xf0f4f5,.02,.31);
  const bore=val('bore_diameter',14.1),a=V('size_z_mm',214.1)/2,F=obs(1)-a,B=F-val('maximum_depth',80.2)-2.5;
  lathe(root,[[B,0],[B,7.6],[B+.8,8],[F,8],[F,bore/2],[B+1,bore/2],[B+1,0]],pp);
  box(root,2,16,30,tip,F,0,0,1);
  lathe(root,[[-a,0],[-a,2.2],[-a+1,3.5],[B-6,3.85],[B-6,4.55],[B-4,4.55],[B-3,3],[B,3.5],[B,0]],tip);
  shaft(root,-a+3,B-7,.45,steel);shaft(root,B-11,B-2,2.5,edge);
  const ticks=[];
  for(let i=0;i<=50;i++){
    const x=B+4+i*1.4, span=i%5===0?.58:(i%2===0?.35:.24),w=i%5===0?.34:.19;
    const curved=(x,a)=>[x,8.04*Math.cos(a),8.04*Math.sin(a)];
    for(let j=0;j<7;j++){
      const a=.22+span*j/7,b=.22+span*(j+1)/7;
      ticks.push(...curved(x,a),...curved(x,b),...curved(x+w,b),...curved(x,a),...curved(x+w,b),...curved(x+w,a));
    }
  }
  const dial=new T.BufferGeometry();dial.setAttribute('position',new T.Float32BufferAttribute(ticks,3));
  dial.computeVertexNormals();mesh(root,dial,ink);
  const p=group(root);shaft(p,-2.35,2.35,bore/2-.065,black);
  for(const x of [-2.03,1.82])shaft(p,x-.28,x+.28,bore/2,ink);
  box(p,89,10.5,1.5,pale,46.9,0,0,.45);box(p,89,1.5,10.5,pale,46.9,0,0,.45);
  shaft(p,91.36,93.36,10,pale);shaft(p,89.5,91.4,6,pale);
  const start=val('start_depth',12.8),stroke=Math.min(obs(0),val('maximum_depth',80.2)-start);
  return {grasp:grip((B+F)/2,0,0,16),action:'Press',update({u}){
    const d=u*stroke;p.position.x=F-start-d;
    return out('Swept volume',PI*bore*bore*.00025*d,'mL');
  }};
});
tool('combination-wrench',({T,root,L,group,mat,stamp,flat,box,steel,edge,dark,grip,val,out})=>{
  const blank=group(root),x=L/2-16.28,R=val('effective_bore',22.14)/2;
  const steel2=mat(0xb1b8c0,.76,.33),mark=mat(0x7f8792,.72,.32);
  stamp(blank,[[-86,-13],[-72,-8],[-58,-7],[59,-7],[79,-9],[86,-11.5],[87,11.5],[79,9],[59,7],[-58,7],[-72,8],[-86,13]],steel,4.7,1);
  stamp(blank,[[-72,-4.3],[68,-4.3],[74,-2.7],[74,2.7],[68,4.3],[-72,4.3],[-76,2],[-76,-2]],steel2,.18,.08,2.35);
  const s=new T.Shape(),cx=-L/2+20;
  s.moveTo(cx-19,12);s.bezierCurveTo(cx-14,22,cx+4,23,cx+12,15);
  s.quadraticCurveTo(cx+24,5,cx+13,-12);s.bezierCurveTo(cx+6,-21,cx-3,-23,cx-13,-18);
  s.lineTo(cx-3,-11);s.lineTo(cx+4,-8);s.lineTo(cx+3,8.4);s.lineTo(cx-4,10);s.lineTo(cx-19,12);s.closePath();
  flat(blank,s,steel,7.5,.6);
  const ringShape=new T.Shape(),spline=new T.Path();ringShape.absarc(x,0,15.85,0,2*PI,false);
  for(let i=0;i<24;i++){let a=-PI*2*i/24,r=i%2?R:.895*R;spline[i?'lineTo':'moveTo'](x+Math.cos(a)*r,Math.sin(a)*r);}
  spline.closePath();ringShape.holes.push(spline);flat(blank,ringShape,steel,7.5,.39);
  // Seven-segment forged size mark.
  for(const [dx,num] of [[-62,1],[-57,9],[52,1],[57,9]]){
    for(const seg of num===1?[1,2]:[0,1,2,3,5,6]){
      const a=[[0,-3],[1.5,-1.5],[1.5,1.5],[0,3],[-1.5,1.5],[-1.5,-1.5],[0,0]][seg];
      box(blank,a[0]?.64:3,.16,a[0]?2.8:.64,mark,dx+a[0],2.48,a[1],.065);
    }
  }
  for(let i=-4;i<=4;i++)box(blank,1.2,.13,5.5,edge,i*3,2.5,0,.05).rotation.y=.43;
  const grasp=grip(0,0,0,16);
  return {grasp,action:'Turn',update({u}){
    blank.rotation.y=-u*PI/3;grasp.width=16/Math.cos(blank.rotation.y);return out('Trial torque',val('test_torque',1.88)*u,'N·m');
  }};
});
tool('screwdriver',({T,root,group,L,shaft,lathe,box,mat,ink,black,red,dark,grip,val,out,obs})=>{
  const driver=group(root),left=-L/2,right=L/2,start=left+obs(0),rad=val('shaft_diameter',4.5)/2;
  const shaftMat=mat(0x333640,.56,.3),core=mat(0x1a1820,.09,.38),rubber=mat(0xe03440,.15,.39);
  shaft(driver,left+5,start,rad,shaftMat);
  shaft(driver,left,left+5,rad*.52,shaftMat,0,0,rad,4);
  for(let i=0;i<2;i++)box(driver,5.1,3.05,.63,dark,left+2.9,0,0,.19).rotation.x=i*PI/2;
  lathe(driver,[[start-37,0],[start-37,4],[start-35.5,5],[start-17,5],[start-15,7],[start-12,7.1],[start-11,6.4],[start-3,7.7],[start,8.9],[start,0]],core);
  lathe(driver,[[start-.1,0],[start-.1,8],[start+.8,10.9],[start+3,11.8],[start+6,11.3],[start+16,11.1],[start+40,12.5],[right-13,12.7],[right-5,11.9],[right-2,10.3],[right,8.2],[right,0]],rubber,0,0,0,40);
  shaft(driver,start,start+2,11,core);shaft(driver,right-3.6,right-2,11.2,core,0,0,10.5);
  const shade=mat(0xa21e2c,.12,.49);
  for(let i=0;i<10;i++){
    const band=group(driver);band.rotation.x=i*PI/5;
    box(band,33,1.25,1.25,shade,start+43,12,0,.55);
    for(let j=0;j<3;j++)box(band,1.3,.65,3.1,red,start+8+j*3.3,11,0);
  }
  const elastic=val('trial_torque',.35)/val('shaft_torsion',28.49);
  return {grasp:grip(start+39,0,0,25.4),action:'Drive',update({u}){
    driver.rotation.x=-u*(PI*1.45-elastic);
    return out('Tip torque',u*val('trial_torque',.35),'N·m');
  }};
});
tool('hand-file',({T,root,L,group,box,shaft,lathe,stamp,mat,ink,dark,steel,edge,grip,val,obs,out})=>{
  const tool=group(root),x=-L/2,f=x+obs(0),e=L/2,amber=mat(0xf4bc14,.16,.36),stock=mat(0x686567,.64,.47);
  lathe(tool,[[x,0],[x,3],[x+1,5.3],[x+3,6.4],[x+8,7.3],[x+24,7.48],[f-17,6.75],[f-11,5.8],[f-3,6],[f,8],[f,0]],ink);
  shaft(tool,f-.5,f+2.7,9,amber,0,0,8);shaft(tool,f+2.7,f+3.3,4.3,ink);
  for(let i=0;i<3;i++){const a=group(tool);a.rotation.x=i*PI*2/3;
    box(a,29,1.25,5.5,amber,x+25,6.72,0,.61);
  }
  stamp(tool,[[f+2,-1.8],[f+30,-3.2],[e-5,-3.5],[e,-3],[e,3],[e-5,3.5],[f+30,3.2],[f+2,1.8]],stock,3,.21);
  // Pressed teeth are a single mesh, avoiding hundreds of separate draws.
  const data=[],pitch=val('tooth_spacing',.75);
  for(let i=f+27;i<e-5;i+=pitch){
    const a=i,b=i+2.4;data.push(a,1.512,-3,b,1.512,3,b+.32,1.512,3,a,1.512,-3,b+.32,1.512,3,a+.32,1.512,-3);
  }
  const geo=new T.BufferGeometry();geo.setAttribute('position',new T.Float32BufferAttribute(data,3));geo.computeVertexNormals();tool.add(new T.Mesh(geo,dark));
  const grasp=grip(x+24,0,0,15.25);
  return {grasp,action:'File',update({u}){
    tool.position.x=-u*31;grasp.x=x+24+tool.position.x;
    return out('Stroke',u*31,'mm');
  }};
});
tool('computer-mouse',({T,root,L,group,mesh,box,cyl,mat,ball,ink,black,dark,grip,val,out,V,hose})=>{
  const graphite=mat(0x292a31,.16,.32),pad=mat(0x41434c,.05,.49),side=mat(0x1b1d22,.07,.5),wheel=mat(0x111217,.1,.42);
  const A=L/2,B=V('size_y_mm',64.75)/2;
  // Contoured sections share an outline across the lower case and split keys.
  const breadth=x=>B*Math.pow(Math.max(.00001,1-Math.pow(Math.abs(x/A),2.9)),.41)*(1-.066*x/A);
  const height=x=>-3+22*Math.pow(Math.max(0,1-Math.pow(x/A,2)),.61)-6*Math.pow((x+13)/A,2);
  function surf(p,lo,hi,start,end,m,y0,base){
    const rows=40,cols=26,g=new T.BufferGeometry(),pos=[],idx=[];
    for(let i=0;i<=rows;i++){
      const x=lo+(hi-lo)*i/rows;
      for(let j=0;j<=cols;j++){
        const a=start+(end-start)*j/cols;
        const z=breadth(x)*Math.sin(a),y=base?-6+11.95*Math.cos(a):-6+Math.max(1.5,height(x)+6)*Math.pow(Math.max(0,Math.cos(a)),.69);
        pos.push(x,y-y0,z);
        if(i&&j){const k=i*(cols+1)+j;idx.push(k-cols-2,k,k-1,k-cols-2,k-cols-1,k);}
      }
    }
    g.setAttribute('position',new T.Float32BufferAttribute(pos,3));g.setIndex(idx);g.computeVertexNormals();mesh(p,g,m);
  }
  surf(root,-A,A,PI/2,1.5*PI,side,0,true);
  surf(root,-A,6,-PI/2,PI/2,graphite,0,false);
  const button=group(root,0,0,0);
  surf(button,6.58,A,-PI/2,-.012,graphite,0,false);surf(root,6.58,A,.012,PI/2,graphite,0,false);
  for(const sign of [-1,1]){
    const pts=[];for(let i=0;i<=24;i++){const x=-A+2+(L-4)*i/24;pts.push([x,-6.1,sign*breadth(x)]);}
    hose(root,pts,.55,pad,36,7);
  }
  for(const x of [-33,33])for(const z of [-9,9])ball(root,10,1.06,4,pad,x,-17.6,z);
  const rad=val('wheel_radius',11);
  ball(root,13.5,2.6,6.5,ink,25,12.9,0);
  const spool=group(root,25,8,0);
  cyl(spool,rad,rad,7,wheel).rotation.x=PI/2;
  for(let i=0;i<28;i++){let a=2*PI*i/28;box(spool,1,.55,6.5,pad,rad*Math.sin(a),rad*Math.cos(a),0).rotation.z=-a;}
  for(let z of [-1,1])cyl(spool,rad-.5,rad-.5,.7,dark,0,0,z*3.51).rotation.x=PI/2;
  box(root,8,1,3.5,pad,-25,18,0,.42);
  return {grasp:grip(-10,-4,0,2*breadth(-10)),action:'Click & scroll',update({u}){
    spool.rotation.z=u*2*PI*1.5;button.position.y=-val('button_stroke',.55)*u;return out('Button force',u*val('click_force',.65),'N');
  }};
});
tool('fork-and-cookie',({T,root,L,group,mat,mesh,box,cyl,ball,lathe,shaft,stamp,steel,edge,dark,val,grip,out})=>{
  const gripMat=mat(0x42251c,.12,.32),grain=mat(0x633728,.07,.46),x=-L/2;
  const fork=group(root,x+21,0,0),a=L-21,b=a-16;
  lathe(fork,[[-21,0],[-21,2.5],[-20.1,3.5],[-18,4],[16,4],[19,3.5],[21,2.4],[21,0]],gripMat);
  for(let j=0;j<9;j++)shaft(fork,-12+j*3.2,-11.45+j*3.2,4.03,grain);
  shaft(fork,17.9,21.4,3.9,edge,0,0,2.4);shaft(fork,21,b+1.7,1.1,steel);
  stamp(fork,[[b-4,-1],[b+1,-5],[b+4,-5],[b+4,5],[b+1,5],[b-4,1]],steel,.89,.09);
  for(const q of [-1,0,1])stamp(fork,[[b+3,q*4-.86],[a-1,q*4-.55],[a,q*4],[a-1,q*4+.55],[b+3,q*4+.86]],edge,.82,.09);
  const R=val('cookie_diameter',23)/2,H=val('cookie_thickness',7);
  const biscuit=group(fork,a-6,H/2+.416,0);
  const crumb=mat(0xbc763c,.015,.86),toast=mat(0x95512c,.03,.78),stampMat=mat(0xad6533,.02,.72),choc=mat(0x512b19,.03,.63);
  cyl(biscuit,R-.6,R-.7,H-1.35,crumb);cyl(biscuit,R-1,R-.6,.75,stampMat,0,H/2-.38);
  cyl(biscuit,R-.6,R-1,.75,toast,0,-H/2+.38);
  // A scalloped pressed edge and small cocoa inclusions are part of the biscuit.
  for(let i=0;i<22;i++){
    const theta=2*PI*i/22,rad=R-1.32;
    cyl(biscuit,1.1,1.1,H-1.55,i%3?crumb:stampMat,rad*Math.cos(theta),0,rad*Math.sin(theta),9);
  }
  for(let i=0;i<11;i++){
    const r=i<8?R-3.6:3.05,a=2*PI*i/(i<8?8:3);
    const chip=ball(biscuit,.78,.42,.59,i%3?toast:choc,r*Math.sin(a),H/2+.025,r*Math.cos(a));chip.rotation.y=2*a;
  }
  const limit=Math.atan(val('cookie_friction',.34));
  return {grasp:grip(x+21,0,0,8),action:'Balance',update({u}){
    const a=limit*.9*u;fork.rotation.z=a;
    return out('Tip rise',(L-27)*Math.sin(a),'mm');
  }};
});
tool('tape-roll',({T,root,group,mat,ring,box,mesh,grip,V,val,out})=>{
  const r=V('size_x_mm',92.85)/2,w=V('size_z_mm',17),b=val('bore_diameter',75.2)/2,c=b+val('core_thickness',2.2);
  const paper=mat(0xd9c5a9,.01,.62),white=mat(0xf9f3e5,.04,.4),liner=mat(0xece7e0,.03,.32),edge=mat(0xccc0ae,.04,.49),print=mat(0xca4c3c,.07,.52);
  const wheel=group(root);ring(wheel,0,0,0,c-.08,b,w,paper,48);
  const roll=ring(wheel,0,0,0,r-.07,c+.12,w-.13,liner,52);
  const stripe=mat(0xc0b8b1,.12,.4);
  for(let j=1;j<=6;j++){
    const rad=c+(r-c)*j/7;
    ring(wheel,0,w/2-.045,0,rad+.04,rad-.04,.04,j%2===0?stripe:edge,44);
  }
  // Alternating ink bars on the paper liner avoid raster decals and retain scale in GLB.
  for(let i=0;i<14;i++){
    const cell=group(wheel);cell.rotation.y=2*PI*i/14;
    box(cell,7,4,.26,print,0,1.6,b-.28);
    box(cell,6,1.05,.25,white,0,1.68,b-.44);
    box(cell,5.2,.94,.21,stripe,0,-3.1,b-.24);
  }
  const leader=group(root),foil=box(leader,1,w-.4,val('layer_thickness',.16),white,.5,0,0);
  const tag=box(root,4,w-.4,.21,edge,0,0,r+.15,.07);
  const thickness=val('layer_thickness',.16),len=val('remaining_length',10.76)*1000;
  const grasp=grip(-r+2.1,0,0,2*Math.sqrt(r*r-(r-2.1)**2));
  return {grasp,action:'Peel',update({u}){
    const extension=Math.min(len,1.1*r)*u;
    const radius=Math.sqrt(r*r-extension*thickness/PI);
    wheel.rotation.y=extension/((r+radius)*.5);
    roll.scale.set(radius/r,1,radius/r);
    leader.position.z=radius+.11;leader.scale.x=extension+.05;foil.visible=extension>.01;
    tag.position.x=extension+2;tag.position.z=radius+.12;
    grasp.width=2*Math.sqrt(radius*radius-grasp.x*grasp.x);
    return out('Peeled length',extension,'mm');
  }};
});
})();

// Soft and composite study geometry. Coordinates in mm, loads in N.
// All deformation starts from the reference mesh, never from the previous frame.
(() => {
'use strict';
const registry=window.studyFactories, PI=Math.PI, TAU=2*PI,
  sin=Math.sin, cos=Math.cos, sqrt=Math.sqrt, abs=Math.abs, pow=Math.pow,
  clamp=(x,a=0,b=1)=>Math.max(a,Math.min(b,x)),
  readout=(label,v,unit)=>({label,value:+v.toFixed(2),unit});
function rng(seed){return ()=>((seed=Math.imul(seed,1664525)+1013904223>>>0)/4294967296)}
// Seeded colour and microrelief maps are shared by every texel in the same contact pose.
function maps(T,kind){
  const W=256,H=kind==='banana'?512:256,R=rng(19741),a=new Uint8ClampedArray(W*H*4),b=new Uint8ClampedArray(a.length);
  function paint(x,y,col,h){
    let i=(y*W+x)*4; for(let c=0;c<3;c++){a[i+c]=clamp(col[c],0,255);b[i+c]=clamp(h,0,255)}a[i+3]=b[i+3]=255;
  }
  for(let y=0;y<H;y++)for(let x=0;x<W;x++){
    let u=x/W,v=y/H,f=R(),g=R(),p=sin(TAU*(3*u+v))*.3+sin(TAU*(4*v-u))*.3+sin(TAU*(8*u+5*v))*.16;
    if(kind==='orange'){
      const d=(g<.14?-27:0)+p*9+f*12;
      paint(x,y,[244+d*.48,143+d,14+d*.32],90+f*58+(g<.14?-52:0));
    }else if(kind==='banana'){
      const ridge=pow(.5+.5*cos(5*TAU*u+.55*sin(v*PI)),8),fruit=clamp(Math.min(v,1-v)*48),streak=sin(TAU*23*u+cos(v*6));
      let n=f*6+g*7+p*9+streak*4-32*ridge,tip=1-fruit;
      paint(x,y,[239+n-186*tip,198+n-165*tip,53+n*.6-38*tip],110+g*26+ridge*44);
    }else{
      const fz=R()*36+12*sin(TAU*21*u)*sin(TAU*32*v);
      paint(x,y,[20+fz*.5,24+fz*.45,32+fz*.4],f*228);
    }
  }
  if(kind==='banana')for(let n=0;n<420;n++){
    const x0=R()*W,y0=R()*H,r=.48+pow(R(),5)*4.6,s=r*(1+R()*1.1),strength=.3+R()*.57;
    for(let y=Math.max(0,Math.floor(y0-s));y<=Math.min(H-1,y0+s);y++) for(let x=Math.floor(x0-r);x<=x0+r;x++){
      let v=clamp((1-Math.hypot((x-x0)/r,(y-y0)/s))*2.7)*strength*(.72+R()*.35);
      let i=(y*W+(x+W)%W)*4;
      for(let c=0;c<3;c++)a[i+c]=a[i+c]*(1-v)+[58,30,10][c]*v;
      b[i]=b[i+1]=b[i+2]=110*(1-v*.32);
    }
  }
  const tex=(pixels,col)=>{
    const t=new T.DataTexture(pixels,W,H,T.RGBAFormat); t.wrapS=T.RepeatWrapping;
    t.minFilter=T.LinearMipmapLinearFilter;t.magFilter=T.LinearFilter;t.generateMipmaps=true;
    if(col)t.encoding=T.sRGBEncoding;t.needsUpdate=true;return t;
  };
  return {map:tex(a,true),bumpMap:tex(b,false),bumpScale:kind==='felt'?.18:kind==='banana'?.065:.13};
}
// Exact solution of a damped mode with constant target over each integration interval.
function mode(omega,zeta){
  let x=0,v=0;const a=omega*zeta,b=omega*sqrt(1-zeta*zeta);
  return (target,dt,reset)=>{
    if(reset){x=0;v=0;return x}
    const h=Math.min(.1,Math.max(0,dt)),q=x-target,e=Math.exp(-a*h),c=cos(b*h),s=sin(b*h)/b;
    x=target+e*((c+a*s)*q+s*v);v=e*(-omega*omega*s*q+(c-a*s)*v);
    return x;
  };
}
function grid(T,N,M,fn,reverse=false,seam=true){
  const geo=new T.BufferGeometry(),xyz=new Float32Array((N+1)*(M+1)*3),uv=[],indices=[];
  for(let j=0;j<=M;j++)for(let i=0;i<=N;i++){
    uv.push(i/N,j/M);
    if(j<M&&i<N){const k=j*(N+1)+i,l=k+N+1;
      if(reverse)indices.push(k,k+1,l,l,k+1,l+1);
      else indices.push(k,l,k+1,l,l+1,k+1);
    }
  }
  geo.setIndex(indices);geo.setAttribute('position',new T.BufferAttribute(xyz,3));geo.setAttribute('uv',new T.Float32BufferAttribute(uv,2));
  const refresh=callback=>{
    for(let j=0;j<=M;j++)for(let i=0;i<=N;i++)xyz.set(callback(i/N,j/M),(j*(N+1)+i)*3);
    geo.attributes.position.needsUpdate=true;geo.computeVertexNormals();
    if(seam){
      const n=geo.attributes.normal.array;
      for(let j=0;j<=M;j++)for(let k=0;k<3;k++){let i=j*(N+1)*3+k,t=i+N*3;n[i]=n[t]=(n[i]+n[t])*.5}
      geo.attributes.normal.needsUpdate=true;
    }
    geo.computeBoundingBox();geo.computeBoundingSphere();
  };
  refresh(fn);return {geo,refresh};
}
function shell(K,parent,profile,material,segments=80){
  const T=K.T, a=profile.map(([r,y])=>new T.Vector2(r,y));
  return K.mesh(parent,new T.LatheGeometry(a,segments),material);
}
function ring(K,g,r,t,y,m){
  const o=K.torus(g,r,t,m,0,y,0);o.rotation.x=PI/2;return o;
}
function groupValue(K,title,key,fallback){return K.val(key,fallback,title)}
registry['orange-squeeze']=K=>{
  const {T,group,mat,mesh,ball,val}=K,root=group(),r=val('size_x_mm',75.83,'Body')/2,
    p=groupValue.bind(null,K,'Peel and pith'),c=groupValue.bind(null,K,'Pulp and juice'),
    t=p('peel_thickness_mm',4),f=t/r,
    inv=f*(1-p('poisson_ratio',-.03)**2)/p('young_modulus_pa',19850)+(1-f)*(1-c('poisson_ratio',.47)**2)/c('young_modulus_pa',160000),
    omega=sqrt(2*sqrt(.002*r*.001)/(inv*val('mass_g',205.593,'Body')*.001)),
    filter=mode(omega,p('damping_ratio',.28)*f+c('damping_ratio',.32)*(1-f));
  const fruit=group(root),geometry=new T.SphereGeometry(r,80,52),pos=geometry.attributes.position;
  const base=new Float32Array(pos.array.length);
  for(let i=0;i<pos.count;i++){
    let x=pos.getX(i),y=pos.getY(i),z=pos.getZ(i),u=Math.atan2(z,x),d=Math.hypot(x,z),wrinkle=Math.exp(-d*d/97);
    const k=1+.004*sin(x*.23)*sin(y*.19)*cos(z*.1)+.008*wrinkle*sin(10*u);
    base.set([x*k,(y*.989-Math.sign(y)*wrinkle*(y>0?3.8:1.6))*k,z*k],i*3);
  }
  const skin=mat(0xffffff,0,.53,maps(T,'orange'));mesh(fruit,geometry,skin);
  const calyx=group(fruit,0,r*.989-3.45,0),leaf=mat(0x718134,0,.84),stem=mat(0x726032,0,.87);
  for(let i=0;i<7;i++){
    let a=i*TAU/7;const petal=ball(calyx,.96,.42,2.7,leaf,sin(a)*1.85,.04,cos(a)*1.85);
    petal.rotation.order='YXZ';petal.rotation.y=a;petal.rotation.x=-.22;
  }
  K.cyl(calyx,1.14,1.57,2.2,stem,0,1.05,0,18).rotation.z=.21;
  let indent=-1;
  function shape(d){
    if(abs(d-indent)<.002)return;indent=d;
    const bulge=1+.225*d/r;
    for(let i=0;i<pos.count;i++){
      const x=base[3*i],y=base[3*i+1],z=base[3*i+2],w=pow(abs(z)/r,3.3);
      pos.setXYZ(i,x*bulge,y*bulge,z-Math.sign(z)*w*d);
    }
    calyx.position.y=(r*.989-3.45)*bulge;
    pos.needsUpdate=true;geometry.computeVertexNormals();geometry.computeBoundingBox();geometry.computeBoundingSphere();
  }
  shape(0);
  return {root,action:'Squeeze',grasp:{x:0,y:0,z:0,get width(){return 2*(r-indent)}},update({dt,u,reset}){
    const target=pow(.75*5.2*u*inv/sqrt(r*.001),2/3)*1000;
    shape(clamp(filter(target,dt,reset),0,r*p('damage_onset_strain',.18)*.95));
    return readout('Compression',2*indent,'mm');
  }};
};
registry['banana-handling']=K=>{
  const {T,group,mesh,mat,val}=K,root=group(),L=val('size_x_mm',182.415,'Body'),r=val('size_y_mm',43,'Body')/2,
    arc=val('centerline_mm',197.008,'Peel'),E=val('effective_bending_nm2',.138162,'Peel'),tau=val('retardation_s',34.2175,'Pulp creep'),
    stiffness=48*E/pow(L*.001,3),bend=mode(sqrt(stiffness/(val('mass_g',181.689,'Body')*.0005)),val('damping_ratio',.27,'Pulp'));
  let angle=.7;for(let i=0;i<6;i++)angle-=(sin(angle)/angle-L/arc)*angle*angle/(angle*cos(angle)-sin(angle));
  const radius=arc/(2*angle),R=val('young_modulus_pa',554000,'Pulp')/val('kelvin_modulus_pa',947000,'Pulp creep');
  let flex=0,delayed=0,last=-99;
  function profile(u,v){
    const a=(v*2-1)*angle,phi=TAU*u+.13*sin(PI*v),s=sin(PI*v),base=clamp(v*17),tip=clamp((1-v)*19);
    const taper=(.24+.77*pow(s,.53))*pow(base,.25)*pow(tip,.34),rho=r*taper*(1+.035*cos(5*phi)+.009*cos(10*phi));
    const x=radius*sin(a),q=Math.min(v,1-v),y=radius*(1-cos(a))-12.5-flex*q*(3-4*q*q);
    return [x-rho*cos(phi)*sin(a),y+rho*cos(phi)*cos(a),rho*sin(phi)*.96+2.3*sin(TAU*v)];
  }
  const body=grid(T,52,72,profile,true);mesh(root,body.geo,mat(0xffffff,0,.51,maps(T,'banana')));
  return {root,action:'Flex',grasp:{x:0,get y(){return -12.5-flex},z:0,width:r*1.922},update({dt,u,reset}){
    if(reset)delayed=0;else delayed+=(u-delayed)*(1-Math.exp(-dt/tau));
    flex=clamp(bend((u+delayed*R)*7.7/stiffness*1000,dt,reset),0,10);
    if(abs(flex-last)>.005){last=flex;body.refresh(profile)}
    return readout('Midpoint flex',flex,'mm');
  }};
};
registry['shuttlecock-pinch']=K=>{
  const {T,group,mesh,mat,val}=K,root=group(),h=val('size_z_mm',90.655,'Body'),r=val('size_x_mm',22.045,'Part 1 · Nose')*.5,
    H=val('size_z_mm',21,'Part 1 · Nose'),R=val('skirt_diameter_mm',65,'Skirt bending')/2,n=val('rib_count',16,'Skirt bending'),
    k=val('tip_stiffness_n_m',.202627,'Skirt bending')*n*.5,
    filter=mode(sqrt(k/(val('mass_g',1.7136,'Part 3 · Skirt')*.0003)),val('damping_ratio',.12,'Flexible skirt')),
    ivory=mat(0xf1ede5,.01,.74),thread=mat(0xd9cdb0,.02,.68),band=mat(0x11352b,.11,.36),rootY=-h*.5;
  const profile=[[.012,rootY]];for(let i=1;i<=12;i++)profile.push([r*sin(PI*i/24),rootY+r*(1-cos(PI*i/24))]);
  profile.push([r,rootY+H-.8],[r-.65,rootY+H],[0,rootY+H]);shell(K,root,profile,ivory);
  K.cyl(root,r+.44,r+.44,6,band,0,rootY+H-3,0,64);
  for(let s of [H-5.8,H-.25])ring(K,root,r+.39,.16,rootY+s,mat(0x1a221d,.1,.4));
  const skirt=group(root,0,rootY+H,0),rise=h-H;
  const plume=mat(0xfbf9f4,0,.57,{side:T.DoubleSide}), shaft=mat(0xf0e9d7,0,.42), sizes=[];
  function web(k,a,z,w,tipOffset){
    const theta=k*TAU/n+.095*z+.046*a,a2=theta+.13*a*z;
    const rad=(r-1.6)+(R-r+1.6)*(.92*z+.08*z*z)+.9*a*z;
    return [sin(a2)*rad+cos(a2)*w*a,z*rise-tipOffset,cos(a2)*rad-sin(a2)*w*a];
  }
  for(let j=0;j<n;j++){
    let geom=grid(T,10,15,(u,v)=>{
      let a=2*u-1,q=.31+.69*v,width=(.92+3.65*pow(v,.46))*(1-.45*pow(v,12));
      return web(j,a,q,width,(pow(abs(a),2)*3.1+.45*a)*v*v+.4*sin(3*j));
    },true,false);
    const feather=mesh(skirt,geom.geo,plume);feather.name='Feather '+(j+1);
    const spine=grid(T,7,12,(u,v)=>{
      let z=v*.976,p=web(j,0,z,0,0),a=j*TAU/n+.095*z,f=.68-.41*z;
      p[0]+=f*sin(TAU*u)+sin(a)*.28;p[2]+=f*cos(TAU*u)+cos(a)*.28;return p;
    },true);mesh(skirt,spine.geo,shaft);
  }
  for(let v of [.13,.16,.32,.355]){
    const y=v*rise,rad=(r-1.6)+(R-r+1.6)*(.92*v+.08*v*v);
    ring(K,skirt,rad+.51,.43,y,thread);
  }
  // Bake the local ring matrices so that the mode acts continuously across the binding.
  skirt.traverse(o=>{if(o.isMesh){o.updateMatrix();o.geometry=o.geometry.clone().applyMatrix4(o.matrix);
    o.position.set(0,0,0);o.scale.set(1,1,1);o.quaternion.identity();
    const g=o.geometry;sizes.push([g,g.attributes.position.array.slice()])}});
  let d=0,last=0;
  return {root,action:'Pinch',grasp:{x:0,y:rootY+H+rise*.78,z:0,get width(){return 2*((r-1.6)+(R-r+1.6)*.766-.2-.558*d)}},update({dt,u,reset}){
    d=clamp(filter(.014*u/k*1000,dt,reset),0,R*.38);
    if(abs(d-last)>.008){last=d;
      for(const [g,p]of sizes){
        const a=g.attributes.position;
        for(let i=0;i<a.count;i++){
          let v=clamp(p[3*i+1]/rise),s=v*v*(3-v)*.5*d/R;
          a.setXYZ(i,p[3*i]*(1+.35*s),p[3*i+1],p[3*i+2]*(1-s));
        }
        a.needsUpdate=true;g.computeVertexNormals();g.computeBoundingBox();g.computeBoundingSphere();
      }
    }
    return readout('Rim compression',2*d,'mm');
  }};
};
registry['rubber-band']=K=>{
  const {T,group,mesh,mat,val}=K,root=group(),L=val('circumference_mm',200,'Elastic loop'),w=val('strip_width_mm',2,'Elastic loop'),
    h=val('strip_thickness_mm',1,'Elastic loop'),limit=val('stretch_limit',5.5,'Elastic loop'),G=val('shear_modulus_pa',503356,'Latex'),
    k=val('axial_stiffness_n_m',60,'Elastic loop'),mass=val('mass_g',.396,'Body')*.001,
    elastic=mode(sqrt(k/mass),val('damping_ratio',.06,'Latex'));
  let span=0,r=L/TAU,stretch=1,prev=-1;
  const band=group(root),gold=mat(0xd1a761,0,.56,{side:T.DoubleSide});
  // A capsule with exact perimeter 2*span + 2*pi*r and constant strip volume.
  function loop(u,v){
    const f=u*4,i=Math.min(3,Math.floor(f)),q=f-i,theta=i===0?-PI/2:i===1?PI*(q-.5):i===2?PI/2:PI*(q+.5);
    const x=span*(i===0?q-.5:i===1?.5:i===2?.5-q:-.5);
    const sy=sin(TAU*v),cx=cos(TAU*v);
    const wide=1/sqrt(stretch),R=r+Math.sign(cx)*pow(abs(cx),.29)*h*.5*wide;
    const Y=Math.sign(sy)*pow(abs(sy),.29)*w*.5*wide;
    return [x+R*cos(theta),Y,R*sin(theta)];
  }
  const g=grid(T,128,16,loop);mesh(band,g.geo,gold).name='Continuous latex strip';
  return {root,action:'Stretch',frameSize:153,grasp:{get x(){return -span*.5+.08},y:0,z:0,get width(){return 2*r+h/sqrt(stretch)}},update({dt,u,reset}){
    let a=clamp(elastic(u,dt,reset),0,1);
    if(Math.abs(a-prev)>.0002){
      prev=a;r=L/TAU*(1-.696*Math.min(1,a*1.9));stretch=1+Math.min(limit-1,.58)*pow(a,1.45);
      span=(L*stretch-TAU*r)*.5;g.refresh(loop);
    }
    return readout('Tension',2*w*h*1e-6*G*(stretch-1/(stretch*stretch)),'N');
  }};
};
// Four calibrated tag36h11 patterns. Each row is a byte in camera reading order.
const markerRows=[[0,16,52,10,12,92,86,0],[0,72,90,12,30,116,54,0],[0,56,16,72,2,36,118,0],[0,12,38,74,114,112,78,0]];
function marker(T,id){
  const a=new Uint8ClampedArray(8*8*4);
  for(let y=0;y<8;y++)for(let x=0;x<8;x++){
    const white=markerRows[id][7-y]&(128>>x),k=4*(8*y+x);
    a.set(white?[248,248,245,255]:[15,18,25,255],k);
  }
  const tex=new T.DataTexture(a,8,8,T.RGBAFormat);tex.minFilter=tex.magFilter=T.NearestFilter;
  tex.encoding=T.sRGBEncoding;tex.needsUpdate=true;return tex;
}
registry['marked-cube']=K=>{
  const {T,group,mesh,box,mat,val}=K,root=group(),g=group(root),d=val('body_edge',71.5519,'Marker construction'),
    edge=val('marker_edge',55.1672,'Marker construction'),paper=val('size_x_mm',68.9591,'Part 3 · Marker 1');
  box(g,d,d,d,mat(0x275292,.04,.37),0,0,0,1.15).name='PLA shell';
  const sheet=mat(0xf6f5ee,0,.71),S=new T.PlaneGeometry(edge,edge);
  // Tag x and y directions after a half turn around Y. The visible faces correspond to tags 0, 1 and 3.
  const axes=[[[-1,0,0],[0,0,-1]],[[0,0,-1],[0,-1,0]],[[-1,0,0],[0,0,1]],[[-1,0,0],[0,1,0]]];
  for(let i=0;i<4;i++){
    const [u,v]=axes[i].map(a=>new T.Vector3(...a));v.negate();
    const n=new T.Vector3().crossVectors(u,v),panel=group(g);
    panel.quaternion.setFromRotationMatrix(new T.Matrix4().makeBasis(u,v,n));panel.position.copy(n).multiplyScalar(d/2+.08);
    box(panel,paper,paper,.16,sheet,0,0,0,.065).name='Printed panel '+i;
    mesh(panel,S,mat(0xffffff,0,.68,{map:marker(T,i)}),0,0,.09).name='Tag 36h11 · '+i;
  }
  // Use the real rounded cross section rather than a diagonal box at the corner.
  const ray=new T.Raycaster(),grasp={x:0,y:0,z:.08,width:d+.16},unit=new T.Vector3();
  let prev=-1;
  function hits(origin){
    const pt=origin.clone().applyMatrix4(root.matrixWorld);
    const dir=unit.copy(origin).negate().transformDirection(root.matrixWorld);
    ray.set(pt,dir);
    const hit=ray.intersectObject(g,true)[0];
    return hit?root.worldToLocal(hit.point).z:Math.sign(origin.z)*d/2;
  }
  return {root,action:'Turn',grasp,update({u}){
    const a=g.rotation.y=u*PI*.5;
    if(Math.abs(a-prev)>.00001){
      prev=a;root.updateWorldMatrix(true,true);
      const front=hits(new T.Vector3(.001,0,110)),back=hits(new T.Vector3(.001,0,-110));
      grasp.width=front-back;grasp.z=(front+back)*.5;
    }
    return readout('Rotation',a*180/PI,'°');
  }};
};
registry['red-building-block']=K=>{
  const {group,mat,box,val}=K,root=group(),g=group(root),x=val('size_x_mm',38.2584,'Body'),z=val('size_y_mm',41.8364,'Body'),y=val('size_z_mm',31.7817,'Body');
  const red=mat(0xc91e31,.018,.31),rim=mat(0xb71e2c,.012,.42);
  box(g,x,y,z,red,0,0,0,1.26).name='Red ABS block';
  box(g,x+.055,.17,z+.055,rim,0,-y/2+2,0,.074).name='Mold line';
  let a=0;
  return {root,action:'Roll',grasp:{x:0,y:0,z:0,width:z},update({u}){
    a=u*PI*.5;g.rotation.z=a;
    return readout('Roll angle',a*180/PI,'°');
  }};
};
registry['thread-spool']=K=>{
  const {T,group,mat,val,mesh,cyl}=K,root=group(),g=group(root),h=val('size_z_mm',21.6,'Body'),R=val('size_x_mm',56.057,'Body')/2,
    t=val('size_z_mm',1.8,'Part 1 · Lower flange'),hole=val('bore_diameter',19.0594,'Spool')/2,
    winding=val('winding_radius',20,'Spool'),d=val('line_diameter',.55,'Spool'),
    plastic=mat(0x55d481,0,.34),rim=mat(0x3eb565,0,.4),strand=mat(0xddd9c4,.08,.39),start=h/2-t;
  const section=[[hole+.4,-h/2],[R-.58,-h/2],[R-.17,-h/2+.22],[R,-h/2+.56],[R,-start-.35],[R-.36,-start],[hole+2,-start],
    [hole+2,start],[R-.36,start],[R,start+.35],[R,h/2-.56],[R-.17,h/2-.22],[R-.58,h/2],[hole+.4,h/2],[hole,h/2-.3],[hole,-h/2+.3],[hole+.4,-h/2]];
  shell(K,g,section,plastic).name='Hollow bobbin and flanges';
  for(let sign of [-1,1]){
    ring(K,g,R-1.15,.23,sign*(h/2-.11),plastic);
    ring(K,g,hole+1.03,.19,sign*(h/2-.09),rim);
  }
  for(let i=0;i<4;i++){
    const notch=group(g);notch.rotation.y=i*PI/2;
    K.box(notch,1.34,.13,2.47,rim,0,h/2-.03,R-2.73,.06).name='Winding mark';
  }
  const p=[];
  for(let i=0;i<=32*32;i++){
    const q=i/(32*32),a=q*32*TAU;
    p.push(new T.Vector3((winding-d/2)*cos(a),q*(2*start-d)-start+d/2,(winding-d/2)*sin(a)));
  }
  const yarn=new T.CatmullRomCurve3(p);
  mesh(g,new T.TubeGeometry(yarn,32*36,d*.48,5,false),strand).name='Wound filament';
  cyl(g,winding-d*.8,winding-d*.8,2*start,mat(0xbcb9a7,0,.48),0,0,0,72).name='Thread pack';
  const lead=cyl(root,d*.5,d*.5,1,strand,0,0,winding-.25,8);lead.rotation.z=-PI*.5;lead.name='Free filament end';
  const turns=.5,grasp={x:0,y:h/2-t/2,z:0,width:R*2};
  return {root,action:'Unwind',grasp,frameSize:109,update({u}){
    const angle=u*turns*TAU,len=9+winding*angle;
    g.rotation.y=angle;lead.position.set(len*.5,0,winding-.25);lead.scale.y=len;
    return readout('Payout',angle*winding,'mm');
  }};
};
registry['board-eraser']=K=>{
  const {T,group,mat,box,val}=K,root=group(),L=val('size_y_mm',105.713,'Body'),w=val('size_x_mm',47.6414,'Body'),
    h=val('size_z_mm',25.0138,'Body'),t=val('size_z_mm',5,'Part 3 · Wiping layer'),k=val('pad_stiffness',32434,'Wiping pad'),
    c=val('pad_damping',4,'Wiping pad'),m=val('mass_g',25.1017,'Body')*.001,filter=mode(sqrt(k/m),c/(2*sqrt(k*m)));
  const backing=group(root),felt=mat(0xffffff,0,.98,maps(T,'felt')),plastic=mat(0x38404b,.04,.46);
  box(backing,L,h-t,w,plastic,0,t/2,0,3.1).name='Molded backing';
  box(backing,L-.4,1.7,w-.4,mat(0x262c35,.04,.51),0,t-h/2+.65,0,.63).name='Pad backing lip';
  const plane=box(root,val('size_y_mm',101.397,'Part 3 · Wiping layer'),t,val('size_x_mm',45.6961,'Part 3 · Wiping layer'),felt,0,(t-h)*.5,0,.93);
  plane.name='Felt pad';
  for(let i=-4;i<=4;i++)box(backing,1.51,.48,w*.65,plastic,i*5,h*.5-.03,0,.22).name='Grip rib';
  const sy=plane.scale.y;let d=0;
  return {root,action:'Press',grasp:{x:0,get y(){return t*.5-d},z:0,width:w},update({dt,u,reset}){
    d=clamp(filter(16*u/k*1000,dt,reset),0,.6);
    plane.scale.y=sy*(1-d/t);plane.position.y=(t-h-d)/2;backing.position.y=-d;
    return readout('Compression',d,'mm');
  }};
};
registry['candle-cup']=K=>{
  const {T,group,mesh,mat,cyl,val}=K,root=group(),r=val('size_x_mm',49.5085,'Body')/2,h=val('size_z_mm',51,'Body'),
    a=r-val('glass_wall',2.3,'Candle'),floor=val('base_height',6,'Candle')-h/2,level=floor+val('wax_height',31.5,'Candle');
  const glass=mat(0xd3e1e2,.09,.13,{opacity:.22,transparent:true,side:T.DoubleSide,depthWrite:false,envMapIntensity:1.3}),
    polish=mat(0xd5edef,.19,.17,{opacity:.58,transparent:true,depthWrite:false}),
    ivory=mat(0xffecbd,0,.57),cord=mat(0x564433,0,.94);
  const cup=shell(K,root,[[0,-h/2],[r-2,-h/2],[r-.72,-h/2+.26],[r,-h/2+1.45],[r,h*.5-.81],[r-.62,h/2],[a+.48,h/2],[a,h/2-.81],[a,floor+1.3],[a-.78,floor],[0,floor]],glass,96);
  cup.name='Glass tumbler';cup.renderOrder=5;cup.castShadow=false;
  for(const [rad,y,size] of [[r-1.12,h/2-.43,.75],[r-1.17,-h/2+.98,.87],[a-.37,floor+.3,.51]]){
    const lip=ring(K,root,rad,size,y,polish);lip.castShadow=false;lip.renderOrder=6;lip.name='Polished glass bead';
  }
  shell(K,root,[[0,floor+.02],[a-.75,floor+.02],[a-.05,floor+.9],[a-.05,level-.31],[a-.33,level+.12],[a-1.62,level],[7,level],[3.3,level-.54],[0,level-.63]],ivory).name='Ivory wax';
  const wick=cyl(root,.65,.83,6.2,cord,.45,level+2.47,0,14);wick.rotation.z=-.18;wick.name='Wick';
  const flame=group(root,.94,level+4.58,0),fire=new T.MeshBasicMaterial({color:0xffb43a,opacity:.66,transparent:true,depthWrite:false}),
    hot=new T.MeshBasicMaterial({color:0xfff8c5}),fp=[[0,0],[1.6,.42],[3.17,2.8],[3.25,5.2],[2.5,8.8],[1.3,12.3],[0,17.2]];
  shell(K,flame,fp,fire,30).name='Flame envelope';
  shell(K,flame,fp.map(([x,y])=>[x*.67,y*.68]),hot,24).name='Flame core';
  const light=new T.PointLight(0xffb45b,0,72,1.4);light.position.y=7;flame.add(light);flame.visible=false;
  flame.scale.setScalar(.0001);
  return {root,action:'Light',grasp:{x:0,y:0,z:0,width:r*2},update({u,t,tilt}){
    const power=u*(1+.025*sin(11*t)+.035*cos(7*t));
    flame.visible=u>.01;flame.scale.set(Math.max(.0001,u),Math.max(.0001,power),Math.max(.0001,u));
    flame.rotation.z=-tilt+.063*sin(t*8);light.intensity=u*1.4;
    return readout('Flame height',power*17.2,'mm');
  }};
};
for (const id of ['orange-squeeze','banana-handling','shuttlecock-pinch','rubber-band','marked-cube','red-building-block','thread-spool','board-eraser','candle-cup']){
  const build=registry[id];
  registry[id]=K=>{
    const model=build(K);model.root.name=K.item.title;
    let n=0;model.root.traverse(o=>{if(o.isMesh&&!o.name)o.name=id+' • '+(++n)});
    return model;
  };
}
})();

/* Vessel-local reduced free surfaces. Lengths in mm, liquid inventories in mL.
   Ladles use the fitted paraboloid, jars use a bounded free surface and a yield
   threshold. A dose or a transfer always leaves the source mass ledger. */
(() => {
  'use strict';
  const ids=['peanut-butter-stir','peanut-butter-scoop','peanut-butter-pour','ladle-wine','ladle-vinegar','glue-dispensing','alcohol-sprayer'];
  const clamp=(x,a=0,b=1)=>Math.min(b,Math.max(a,x)), PI=Math.PI, tau=2*PI;
  const ease=(x)=>{x=clamp(x);return x*x*(3-2*x)};
  for(const id of ids) window.studyFactories[id]=K=>{
    const {T,mat,box,cyl,ball,group,mesh,torus}=K;
    const V=(x,y,z)=>new T.Vector3(x,y,z), val=(k,f,g)=>K.val(k,f,g);
    const root=new T.Group();root.name=id;
    const stage=K.stage, extra=group(stage);extra.name='Transfer surface';
    const jar=id.startsWith('peanut'),ladle=id.startsWith('ladle'), vinegar=id.endsWith('vinegar');
    const stir=id.endsWith('stir'),scoop=id.endsWith('scoop'),pour=id.endsWith('pour'),spray=id==='alcohol-sprayer',glue=id==='glue-dispensing';
    const H=val('size_z_mm',100,'Body'), L=val('size_x_mm',70,'Body'), R=val('size_y_mm',70,'Body')/2;
    const v0=val('initial_volume_ml',70,'Fluid'),rho=val('density_kg_m3',1000,'Fluid')*.001;
    const dry=val('empty_mass_g',40,'Body'),cap=val('capacity_ml',v0*1.5),rate=val('flow_rate_ml_s',1);
    const bottom=-H/2, rimX=ladle?R-L/2:0, floor=bottom+(ladle?2.8:val('base_mm',2));
    const depth=ladle?val('bowl_depth_mm',R*.76):jar?H-val('base_mm',2):val('fill_height_mm',60)*cap/v0;
    const a=ladle?val('outlet_radius_mm',R-2.6,'Ladle and pan'):R-val('wall_mm',1);
    const lip=floor+depth, onset=val('onset_tilt_deg',47)*PI/180;
    let amount=v0, lastU=0, leanX=0,leanZ=0,vx=0,vz=0,phase=0,spoonLoad=0,discharged=0;
    const ivory=mat(0xf5eedb,.02,.27),white=mat(0xf3f4ee,.035,.24),navy=mat(0x192534,.1,.36);
    const gold=mat(0xd5a267,.38,.34),blue=mat(0x155bba,.07,.31),metal=mat(0xc3cbd0,.8,.25);
    const wood=mat(0xb88150,.04,.42),darkWood=mat(0x875133,.04,.55);
    const paste=mat(0xad5722,.025,.24),fluid=jar?paste:mat(ladle?(vinegar?0x370f05:0xe8a934):spray?0x9acfd9:0xeef0dc,.02,.13,
      {transparent:!glue,opacity:vinegar?.97:ladle?.82:spray?.69:1,side:T.DoubleSide,depthWrite:true});
    const glass=mat(jar?0xffdfac:0xe0f3f8,.02,.18,{transparent:true,opacity:jar?.20:spray?.26:.45,depthWrite:false,side:T.FrontSide});
    const highlight=mat(0xf4fbff,.06,.15,{transparent:true,opacity:.45,depthWrite:false});
    const axis=(p,m,r,t,y,x=0,z=0)=>{const o=torus(p,r,t,m,x,y,z);o.rotation.x=PI/2;return o};
    function lathe(p,m,path,x=0,y=0,z=0,N=80){
      return mesh(p,new T.LatheGeometry(path.map(([r,h])=>new T.Vector2(r,h)),N),m,x,y,z);
    }
    function tube(p,m,pts,r,n=24){
      const geo=new T.TubeGeometry(new T.CatmullRomCurve3(pts.map(q=>V(...q))),n,r,10,false);
      return mesh(p,geo,m);
    }
    function xTube(p,m,r0,r1,length,x,y,z=0){
      const o=cyl(p,r0,r1,length,m,x,y,z,48);o.rotation.z=-PI/2;return o;
    }
    function ribs(p,r,h,y,m,N=36){
      // Fluted profile in one draw call
      const P=[],I=[];
      for(let i=0;i<=N*4;i++){
        const b=tau*i/(N*4),q=r*(i%4===1?1.032:1);
        P.push(q*Math.cos(b),-h/2,q*Math.sin(b),q*Math.cos(b),h/2,q*Math.sin(b));
        if(i){const j=2*i;I.push(j-2,j-1,j,j,j-1,j+1)}
      }
      const g=new T.BufferGeometry();g.setAttribute('position',new T.Float32BufferAttribute(P,3));g.setIndex(I);g.computeVertexNormals();mesh(p,g,m,0,y,0);
    }
    // A polar graph with all edges pinned to the inner contour. The deforming
    // free surface never extends past its contact line.
    function disc(p,m,N=64,B=12){
      const g=new T.BufferGeometry(),xyz=new Float32Array((1+B*N)*3),indices=[],uv=[];
      for(let j=0;j<=B;j++)for(let i=0;i<(j?N:1);i++){
        const t=tau*i/N,f=j/B;uv.push([f*Math.cos(t),f*Math.sin(t),f]);
        if(j){
          const a=1+(j-1)*N+i,b=1+(j-1)*N+(i+1)%N;
          if(j===1)indices.push(0,b,a);else indices.push(a-N,b,a,a-N,b-N,b);
        }
      }
      const pos=new T.BufferAttribute(xyz,3);pos.setUsage(T.DynamicDrawUsage);g.setAttribute('position',pos);g.setIndex(indices);
      const o=mesh(p,g,m);o.frustumCulled=false;o.castShadow=false;
      return (x,z,r,fn)=>{
        for(let k=0;k<uv.length;k++){const [u,v,f]=uv[k];pos.setXYZ(k,x+r*u,fn(u,v,f),z+r*v)}
        pos.needsUpdate=true;g.computeVertexNormals();
      }
    }
    const surface=disc(root,fluid),silver=mat(0xcdd8dc,.54,.19);
    let side,spoon,spoonTop,pump,trigger,shell,grasp,action,tiltMax,autoLift,frameSize;
    if(ladle){
      const p=group(root,rimX,floor,0),path=[[0,-2.8]];
      for(let j=1;j<=32;j++){const f=j/32;path.push([R*f,(depth+2.8)*f*f-2.8])}
      path.push([R-.5,depth+.8],[a+.7,depth+.8]);
      for(let j=32;j>=0;j--){const f=j/32;path.push([a*f,depth*f*f])}
      lathe(p,ivory,path);axis(p,ivory,R-1.25,1.27,depth);
      const start=rimX+R-2, neckEnd=L/2-2.78*R;
      const stalk=tube(root,ivory,[[start-1,lip-1.6,0],[start+12,lip-1,0],[(start+neckEnd)/2,lip,0],[neckEnd+3,lip,0]],6.1);
      stalk.scale.y=.76;stalk.position.y=.24*lip;
      const gripL=L/2-neckEnd;
      const handle=lathe(root,wood,[[0,0],[8.4,0],[9.4,2],[9.9,10],[10.25,gripL-11],[10,gripL-5],[9,gripL-2],[6,gripL],[0,gripL]],neckEnd,lip);handle.rotation.z=-PI/2;
      xTube(root,gold,9.5,9.5,3,neckEnd+1,lip);
      for(const d of [5.6,9,gripL-9,gripL-6])xTube(root,darkWood,d<11?9.92:10.24,d<11?9.92:10.24,.65,neckEnd+d,lip);
      // Fine longitudinal rays echo the grain in the source handle.
      for(let i=0;i<8;i++){
        const b=i*tau/8;
        tube(root,i%2?darkWood:gold,[12,34,71,gripL-12].map((t,j)=>[neckEnd+t,lip+(9.89+.0029*t)*Math.cos(b+.018*Math.sin(i*1.5+j)),(9.89+.0029*t)*Math.sin(b+.018*Math.sin(i*1.5+j))]),.10,10);
      }
      grasp={x:neckEnd+gripL*.57,y:lip,z:0,width:20.5};
      action='Pour';tiltMax=.96;autoLift=165;frameSize=410;
    }else{
      // A sealed or open cylinder. The inside collar is visible above the label.
      const shellR=R-.2;
      shell=group(root);
      const profile=[[0,bottom],[R-3,bottom],[R-1,bottom+.6],[R,bottom+2.5],[R,lip-(jar?6:9)]];
      if(jar)profile.push([R-.25,lip-3],[R,lip],[a,lip],[a,lip-3]);
      else profile.push([R-1,lip-5],[R-4,lip-1],[R-6,lip+.5],[spray?14:9,lip+(spray?10:4)],[0,lip+(spray?10:4)]);
      lathe(shell,glass,profile).renderOrder=4;
      axis(shell,white,shellR-1.45,1.13,bottom+1.3);
      if(jar){
        axis(shell,highlight,R-.58,.72,lip+.14);
        for(let j=0;j<3;j++)axis(shell,highlight,R-.42,.51,lip-1.8-1.7*j);
      }
      const h=jar?H*.37:depth*(spray?.29:.48),yc=jar?bottom+H*.363:floor+depth*(spray?.68:.54);
      mesh(shell,new T.CylinderGeometry(R+.12,R+.12,h,72,1,true),jar?navy:white,0,yc,0);
      const band=jar?ivory:navy;
      mesh(shell,new T.CylinderGeometry(R+.22,R+.22,h*(jar?.62:.48),72,1,true),band,0,yc,0);
      for(const s of [-1,1])axis(shell,jar?gold:navy,R+.1,.23,yc+s*h*.47);
      const mark=group(shell,0,yc,R+.4);
      if(jar){
        ball(mark,3.1,5.4,.75,mat(0xad6328,.05,.38),-2,.35,0).rotation.z=-.4;
        ball(mark,2.4,4.6,.72,gold,2.4,-.7,.1).rotation.z=.45;
      }else{
        const accent=spray?mat(0x92dcd5,.08,.4):blue;
        for(let j=-1;j<2;j++)box(mark,1.25,5.3-j*1.2,.32,accent,j*2.2,0,0,.1).rotation.z=-.23;
      }
      // Wall-conforming liquid side. Top ring remains exactly continuous with the polar cap.
      const geom=new T.BufferGeometry(),pos=new T.BufferAttribute(new Float32Array(64*6),3),ix=[];
      for(let i=0;i<64;i++){const k=i*2,l=(k+2)%128;ix.push(k,k+1,l,l,k+1,l+1)}
      geom.setAttribute('position',pos);geom.setIndex(ix);
      const bottomFilm=mesh(root,new T.CircleGeometry(a-.1,64),fluid,0,floor,0);
      bottomFilm.rotation.x=PI/2;bottomFilm.castShadow=false;
      const skirt=mesh(root,geom,fluid);skirt.frustumCulled=false;skirt.castShadow=false;
      side=(y,sign=1)=>{bottomFilm.position.y=sign>0?floor:lip;bottomFilm.rotation.x=sign*PI/2;for(let i=0;i<64;i++){
        const th=tau*i/64,x=Math.cos(th),z=Math.sin(th);
        pos.setXYZ(i*2,x*(a-.1),sign>0?floor:y(x,z,1),z*(a-.1));
        pos.setXYZ(i*2+1,x*(a-.1),sign>0?y(x,z,1):lip,z*(a-.1))
      }pos.needsUpdate=true;geom.computeVertexNormals()};
      if(jar){
        grasp={x:0,y:bottom+.43*H,z:0,width:2*R+.7};
        action=stir?'Stir':scoop?'Scoop':'Pour';tiltMax=pour?1.45:0;autoLift=pour?80:0;frameSize=pour?222:stir?201:247;
        if(!pour){
          spoon=group(root);const spoonWidth=stir?11:18;
          ball(spoon,spoonWidth,2.2,stir?15:22,silver);
          tube(spoon,silver,[[0,.6,0],[1,8,0],[7,21,0],[16,46,0],[36,90,0]],2.7);
          box(spoon,8.5,60,4,silver,29,75,0,1.9).rotation.z=-.405;
          spoonTop=ball(spoon,spoonWidth,6.5,22,paste,0,3.5,0);
        }
      }else if(spray){
        grasp={x:0,y:bottom+depth*.50,z:0,width:2*R+.6};
        action='Spray';tiltMax=0;autoLift=0;frameSize=300;
        const neck=group(root,0,lip,0);cyl(neck,15.5,15.5,15,white,0,16,0);ribs(neck,15.5,10,16,white);
        tube(root,white,[[5,floor+3,1],[0,floor+30,0],[0,lip-10,0],[0,lip+14,0]],1.6);
        cyl(neck,10,13,22,white,0,32,0);
        pump=group(neck,0,H/2-lip-11,0);
        box(pump,61,22,25,white,-6,0,0,5.5);
        box(pump,34,23,24,white,6,-6,0,4.5).rotation.z=.17;
        xTube(pump,navy,7.4,7.4,6.5,-39.75,0);
        xTube(pump,white,5.7,5.7,1,-43,0);
        xTube(pump,navy,1.5,1.5,.65,-43.51,0);
        trigger=group(pump,-22,-10,0);
        box(trigger,7,30,13,white,-3,-14,0,2.9).rotation.z=-.26;
        box(trigger,8,17,14,white,-5.7,-34,0,3.2).rotation.z=.12;
      }else{
        grasp={x:0,y:bottom+depth*.44,z:0,width:2*R+.55};
        action='Dispense';tiltMax=2.56;autoLift=65;frameSize=177;
        const neck=group(root,0,lip,0),d=H/2-lip;
        lathe(neck,white,[[0,0],[R-4,0],[11,5],[10,9],[9,d-14],[4,d-11],[2.6,d-1],[2.3,d],[0,d]]);
        ribs(neck,10.4,9,10,blue,28);axis(neck,blue,9.25,.63,d-13);
        cyl(neck,1,1,.3,navy,0,d,0);
      }
    }
    let support,stream,pool,dish,mist,drip,bridge,flow=0,flight=0,received=0,origin=null;
    if(spray){
      const count=99, g=new T.BufferGeometry(),positions=new Float32Array(count*3);
      const p=new T.BufferAttribute(positions,3);g.setAttribute('position',p);
      const haze=new T.PointsMaterial({color:0xb9e1fa,transparent:true,opacity:.5,size:1.3,depthWrite:false,sizeAttenuation:true});
      mist=new T.Points(g,haze);mist.frustumCulled=false;pump.add(mist);
    }
    if(pour||ladle||glue){
      // Place a shallow receiving surface in the table frame. It never rotates with the handle.
      dish=group(extra);dish.name=ladle?'Receiving pan':glue?'Paper':'Ceramic tray';
      if(pour){
        const w=val('tray_width_mm',74),d=val('tray_length_mm',115);
        box(dish,w,2,d,ivory,0,1,0,1);
        for(const j of [-1,1]){
          box(dish,2,9,d,ivory,j*(w/2-1),5.5,0,1);
          box(dish,w,9,2,ivory,0,5.5,j*(d/2-1),1);
        }
      }else if(glue){
        box(dish,68,.18,75,mat(0xdce3dd,.02,.78),0,.11,0,.06);
        for(let i=-2;i<=2;i++)box(dish,60,.08,.17,mat(0xa7b3bc,0,.8),0,.23,i*13);
      }else{
        const rr=val('pan_radius_mm',134);
        // A broad, shallow porcelain receiver, with its support plane at table height.
        const panMat=mat(0xe4cfbb,.015,.41);
        const floorY=2.45;
        lathe(dish,panMat,[[0,0],[rr*.81,0],[rr*.918,3.1],[rr,22],[rr-2.6,22.5],[rr-14,6.4],[rr*.81,floorY],[0,floorY]],0,0,0,96);
        const mix=(x,x0,x1,y0,y1)=>y0+(y1-y0)*clamp((x-x0)/(x1-x0));
        support=()=>{
          let raise=0;
          root.traverseVisible(o=>{
            if(!o.isMesh||o===bridge)return;
            const p=o.geometry.attributes.position.array,e=o.matrixWorld.elements;
            for(let i=0;i<p.length;i+=3){
              const y=e[1]*p[i]+e[5]*p[i+1]+e[9]*p[i+2]+e[13]-dish.position.y;
              if(y+raise>23.26)continue;
              const x=e[0]*p[i]+e[4]*p[i+1]+e[8]*p[i+2]+e[12]-dish.position.x;
              const z=e[2]*p[i]+e[6]*p[i+1]+e[10]*p[i+2]+e[14]-dish.position.z;
              const rho=Math.sqrt(x*x+z*z);
              if(rho>rr)continue;
              const h=rho<rr*.81?floorY:rho<rr-14?mix(rho,rr*.81,rr-14,floorY,6.4):mix(rho,rr-14,rr-2.6,6.4,23.25);
              raise=Math.max(raise,h-y);
            }
          });
          return raise;
        };
        axis(dish,ivory,rr-1.3,1.25,22);
      }
      if(!glue){
        const c=ladle?1.95:2.6;
        bridge=tube(root,fluid,[[rimX-a+1,lip-.75,0],[rimX-a+.35,lip+c,0],[rimX-R-.8,lip+c+.52,0],[rimX-R-2.4,lip+c-.3,0]],ladle?1.11:2.0,14);
        bridge.visible=false;bridge.castShadow=false;
      }
      const beadG=new T.BufferGeometry(),N=28,M=12,beadP=new T.BufferAttribute(new Float32Array((N+1)*M*3),3),I=[];
      for(let k=0;k<N;k++)for(let j=0;j<M;j++){
        const a=k*M+j,b=k*M+(j+1)%M;
        I.push(a,a+M,b,b,a+M,b+M)
      }
      beadG.setAttribute('position',beadP);beadG.setIndex(I);
      const jet=mesh(extra,beadG,fluid);jet.castShadow=false;jet.frustumCulled=false;jet.visible=false;
      // The deposited volume is a half ellipsoid on top of the receiver.
      pool=mesh(extra,new T.SphereGeometry(1,48,16,0,tau,0,PI/2),fluid);pool.visible=false;pool.castShadow=false;
      drip=ball(extra,1,1,1,fluid,0,0,0);drip.visible=false;
      stream=(start,target,r,progress,strength,time)=>{
        jet.visible=strength>.005&&start.y>target.y+.5;
        if(!jet.visible)return;
        const fall=start.y-target.y,dx=target.x-start.x;
        for(let i=0;i<=N;i++){
          const z=i/N*progress,f=z*(.33+.67*z);
          const sx=start.x+dx*(1-Math.exp(-z*4))/(1-Math.exp(-4));
          const sy=start.y-fall*f,sz=start.z+(target.z-start.z)*z;
          const rr=Math.max(.008,r*strength*(1-.36*z)*(1+(pour?.062:.018)*Math.sin(10*z-5*time))*(1+.28*Math.pow(z,9)));
          for(let j=0;j<M;j++){
            const w=tau*j/M;beadP.setXYZ(i*M+j,sx+rr*Math.cos(w),sy,sz+rr*Math.sin(w))
          }
        }beadP.needsUpdate=true;beadG.computeVertexNormals()
      };
    }
    // Jar capacity beneath a tilted plane via vertical strips. Used when an
    // end of the plane crosses the vessel floor or closed roof.
    const weights=Array.from({length:48},(_,j)=>{const x=(j+.5)/24-1;return [x,Math.sqrt(1-x*x)]});
    const total=weights.reduce((s,p)=>s+p[1],0);
    const vol=(h,s)=>{let b=0;for(const [x,w]of weights)b+=clamp(h-s*x,0,depth)*w;return b/total};
    function plane(h,s,open){
      if(s<1e-5)return [h,0];
      if(open&&s>depth-h){
        if(h>=depth*.5)return [h,depth-h];
        if(vol(depth-s,s)>h){
          let lo=depth*.5,hi=s;
          for(let i=0;i<13;i++){const m=(hi+lo)*.5;if(vol(depth-m,m)>h)lo=m;else hi=m}
          return [depth-hi,hi]
        }
      }
      if(s<=Math.min(h,depth-h))return [h,s];
      let lo=-s,hi=depth+s;
      for(let j=0;j<14;j++){const m=(lo+hi)*.5;if(vol(m,s)>h)hi=m;else lo=m}
      return [(lo+hi)*.5,s]
    }
    const toStage=(x,y,z=0)=>extra.worldToLocal(root.localToWorld(V(x,y,z)));
    let lastTilt=0;
    function update({dt=.016,t=0,u=0,tilt=0,ax=0,az=0,lift=0,reset=false,tableY=0}={}){
      if(reset){
        amount=v0;lastU=0;leanX=leanZ=vx=vz=phase=spoonLoad=discharged=0;
        flow=flight=received=0;origin=null;lastTilt=0;
      }
      dt=clamp(dt,0,.065);u=clamp(u);
      root.updateWorldMatrix(true,true);extra.updateWorldMatrix(true,true);
      const center=toStage(0,0),spill=val('transfer_volume_ml',18),ang=Math.abs(tilt);
      const a0=ladle||pour?Math.max(0,tilt-onset):0;
      let Q=0;
      if(ladle){
        const hold=cap*Math.pow(Math.max(0,1-a*Math.tan(Math.min(ang,1.15))/(2*depth)),4);
        const head=val('overflow_head_mm',4.5),excess=Math.max(0,(Math.pow(amount/cap,.25)-Math.pow(hold/cap,.25))*2*depth);
        Q=Math.min(rate*Math.pow(clamp(excess/head,0,1.9),1.5),Math.max(0,amount-hold)*11);
        if(tilt<onset-.001)Q=0;
      }else if(pour){
        // Nominal flow at a 20° head margin. The yield threshold is independent
        // of the Newtonian lip criterion used by the two ladles.
        const n=val('flow_index',.78),over=clamp(a0/.35,0,2.3);
        Q=rate*Math.pow(over,1/n)*clamp((amount/v0-.16)/.47);
      }else if(glue){
        Q=rate*ease((ang-1.68)/.55)*ease((u-.53)/.32)
      }else if(spray){
        const dd=Math.min(amount,Math.max(0,u-lastU)*val('dose_ml',.879));
        amount-=dd;Q=dd/Math.max(.001,dt);trigger.rotation.z=.68*u;
        pump.position.y=H/2-lip-11-.9*u;
        const b=val('cone_angle_deg',38)*PI/360;
        const samples=mist.geometry.getAttribute('position');
        const diff=Q>0?1:0;
        flow+=(diff-flow)*(1-Math.exp(-dt*18));
        mist.visible=flow>.015;mist.material.opacity=flow*.64;
        if(mist.visible){
          for(let k=0;k<samples.count;k++){
            const w=(k*.618034+t*3.3)%1,phi=k*2.39996,len=w*110,rad=len*Math.tan(b)*Math.sqrt((k*.3911)%1);
            samples.setXYZ(k,-44-len,Math.cos(phi)*rad-4*w*w,Math.sin(phi)*rad)
          }samples.needsUpdate=true
        }
      }
      if((ladle||pour||glue)&&dt>0){
        Q=Math.min(amount/dt,Q);amount=Math.max(0,amount-Q*dt);discharged=v0-amount
      }
      if(stir||scoop){
        const f=val('orbit_radius_mm',14),freq=(K.item.metrics[1].value+K.item.metrics[2].value)*.5;
        phase+=dt*tau*freq*u;
        if(stir){
          spoon.position.set(-2+f*Math.sin(phase),floor+depth*amount/cap-10-1.8*Math.cos(phase*2),f*.78*Math.cos(phase));
          spoon.rotation.y=-.21*Math.cos(phase);
          spoonTop.visible=false;
        }else{
          const rise=ease((u-.10)/.72),away=ease((u-.59)/.41);
          spoon.position.set(-6+10*rise-37*away,floor+depth*v0/cap-8+65*rise,0);
          spoon.rotation.z=.09-.18*rise;
          spoon.rotation.y=-.13*rise;
          spoonLoad=Math.min(v0,spill)*ease((u-.16)/.27);
          amount=v0-spoonLoad;spoonTop.visible=spoonLoad>.01;
          spoonTop.scale.set(1,Math.max(.01,spoonLoad/spill),1);
        }
      }
      lastU=u;
      // Integrate slosh using a damped first mode. A bounded inertial response
      // and a pinned edge keep liquid inside a moving vessel.
      const w=jar?7:glue?9:18,damping=jar?.9:glue?.72:.28;
      const dv=clamp((tilt-lastTilt)/Math.max(dt,.001),-3,3);lastTilt=tilt;
      const tx=clamp(ax/9.81+dv*.022,-.22,.22),tz=clamp(az/9.81,-.22,.22);
      const count=Math.max(1,Math.ceil(dt*160)),ds=dt/count;
      for(let i=0;i<count;i++){
        vx+=ds*((tx-leanX)*w*w-2*damping*w*vx);
        vz+=ds*((tz-leanZ)*w*w-2*damping*w*vz);
        leanX+=ds*vx;leanZ+=ds*vz;
      }
      const pulse=clamp(Math.hypot(vx,vz)*.23,0,.85);
      if(ladle){
        const F=Math.pow(clamp(amount/cap),.25);
        const rad=(a-.12)*F,margin=(a-.12)-rad;
        const wave=clamp(1-a0*5);
        let cx=-a*a/(2*depth)*(Math.tan(clamp(tilt,-1.28,1.28))+wave*leanX),cz=-a*a/(2*depth)*leanZ*wave;
        const k=Math.min(1,margin/Math.max(.00001,Math.hypot(cx,cz)));cx*=k;cz*=k;
        // Intersect a sphere-free paraboloid and an inclined liquid plane analytically.
        surface(rimX+cx,cz,rad,(x,z,r)=>floor+depth*(cx*cx+cz*cz+rad*rad+2*rad*(x*cx+z*cz))/(a*a)
          +(1-r*r)*Math.min(.6,.12*depth*F*F)*pulse*Math.sin(4*x+t*10+z*3)+.10);
      }else{
        const r=a-.10,cos=Math.cos(tilt),sideSign=cos<0?-1:1;
        const xx=(Math.sin(tilt)+leanX)/(cos<0?Math.min(-.025,cos):Math.max(.025,cos));
        const zz=leanZ/Math.max(.06,Math.abs(cos)),len=Math.hypot(xx,zz);
        const [level,s]=plane(depth*(cos<0?1-amount/cap:amount/cap),len*r,jar);
        const fn=(x,z,b)=>floor+clamp(level-s*(x*xx+z*zz)/Math.max(1e-8,len)+(1-b*b)*(
          stir?(1.5*Math.sin(5*b-2*phase+x)-3.5*Math.exp(-((x-.46*Math.sin(phase))**2+(z-.33*Math.cos(phase))**2)*10))*u:
          scoop?-.85*Math.exp(-b*b*6)*u:pulse*Math.sin(t*10+z*4+x*2)),0,depth-.04);
        surface(0,0,r,fn);side(fn,sideSign);
        if(glue){shell.scale.x=1-.028*u;shell.scale.z=1+.029*u}
      }
      if(stream){
        const y0=tableY+(pour?2.12:glue?.33:2.51);
        const start=glue?toStage(0,H/2+.3):toStage(rimX-R-2.4,lip+(ladle?1.65:2.3));
        const ready=Q>.0004&&start.y>y0+1&&amount>=0;
        flow+=((ready?1:0)-flow)*(1-Math.exp(-dt*(ready?17:26)));
        if(flow<.005)flight=0;else flight=clamp(flight+dt*Math.sqrt(4905/Math.max(1,start.y-y0)));
        const offset=glue?-1:pour?-12:-21;
        const catchX=ladle?-134:pour?-85:-50;
        if(!origin)origin=V(center.x+catchX,tableY,center.z);
        dish.position.copy(origin);
        const dx=glue?30:pour?val('tray_width_mm',74)/2-11:val('pan_radius_mm',134)*.68;
        const targetX=clamp(start.x+offset,origin.x-dx,origin.x+dx),targetZ=clamp(start.z,origin.z-dx,origin.z+dx);
        if(discharged>0&&flight===1)received=discharged;
        if(discharged>0&&flow<.005)received=discharged;
        if(received>.0001){
          const ratio=pour?2.15:glue?1.9:9.4;
          const rz=Math.cbrt(received*1000*ratio*3/(2*PI)),height=rz/ratio;
          if(!pool.visible)pool.position.set(targetX,y0,targetZ);
          pool.visible=true;
          const b=pour?Math.min(22,rz):rz;
          pool.position.x=clamp(pool.position.x,origin.x-dx+b*.68,origin.x+dx-b*.68);
          pool.position.z=clamp(pool.position.z,origin.z-dx+b*.68,origin.z+dx-b*.68);
          pool.scale.set(b,Math.min(height,Math.max(.01,start.y-y0-1)),rz);
        }else pool.visible=false;
        const footprint=pool.visible?((targetX-pool.position.x)/pool.scale.x)**2+((targetZ-pool.position.z)/pool.scale.z)**2:1;
        const target=V(targetX,y0+(pool.visible?pool.scale.y*Math.sqrt(Math.max(0,1-footprint))*.94:0),targetZ);
        const radius=glue?.66:pour?3.5:Math.max(1.55,Math.sqrt(Math.max(Q,.05)*1000/(Math.PI*650)));
        stream(start,target,radius,flight,flow,t);
        if(bridge){bridge.visible=flow>.035;bridge.scale.z=Math.max(.005,flow)}
        drip.visible=flow>.015;
        if(drip.visible){
          drip.position.copy(start);drip.scale.set(radius*flow,radius*flow*1.15,radius*flow)
        }
      }
      return {label:'Remaining',value:Math.round(amount*1000)/1000,unit:'mL',mass:dry+amount*rho};
    }
    return {root,action,update,grasp,frameSize,autoLift,tiltMax,support};
  };
})();

// Three translational degrees of freedom. The hand prescribes orientation.
// Signed lift is relative to the current lowest vertex. Each proxy translates
// against the same table plane. All contact and solver quantities are SI.
window.studyDynamics=(()=>{
  let runtime;
  const H=.002;
  const start=()=>runtime ||= import('/assets/physics/live/vendor/mujoco.js').then(m=>m.default());
  return function(K){
    const mass=K.val('mass_g',100,'Body')*.001;
    const mu=K.val('sliding_friction',.3,'Table contact');
    const rest=K.val('restitution',.2,'Table contact');
    const stiffness=K.val('normal_stiffness_n_m',1300,'Glove contact');
    const finger=K.val('nominal_normal_per_finger_n',1,'Glove contact');
    const gripMu=K.val('static_friction',.6,'Glove contact');
    let engine,m,d,closed=false,carry=0,actual=mass;
    const pos=[0,0,0],vel=[0,0,0],acc=[0,0,0];
    function reset(){
      carry=0;pos.fill(0);vel.fill(0);acc.fill(0);
      if(d)engine.mj_resetData(m,d);
    }
    const ready=start().then(mj=>{
      if(closed)return;
      const inv=mass*.001;
      m=mj.MjModel.from_xml_string('<mujoco><compiler inertiafromgeom="false"/>'+
        '<option timestep=".002" gravity="0 -9.81 0" iterations="14" integrator="implicitfast" cone="elliptic"/>'+
        '<size memory="2M"/><worldbody><geom type="plane" size="0 0 .05" zaxis="0 1 0" friction="'+mu+' .001 .0001"/>'+
        '<body pos="0 .01 0"><joint type="slide" axis="1 0 0"/><joint type="slide" axis="0 1 0"/><joint type="slide" axis="0 0 1"/>'+
        '<inertial pos="0 0 0" mass="'+mass+'" diaginertia="'+[inv,inv,inv].join(' ')+'"/>'+
        '<geom type="sphere" size=".01" solref=".005 1" solimp=".98 .999 .0002" friction="'+mu+' .001 .0001"/></body></worldbody></mujoco>');
      d=new mj.MjData(m);d.qpos.set(pos);d.qvel.set(vel);engine=mj;
    }).catch(e=>{console.warn('Using the analytic contact integrator',e.message)});
    function step(dt,goal,held,load){
      carry+=Math.min(.05,dt);
      const wt=Math.max(.0001,Math.min(mass,load*.001));
      if(d&&Math.abs(wt-actual)>.00001){
        const q=d.qpos.slice(),v=d.qvel.slice();
        m.body_mass[1]=wt;
        engine.mj_setConst(m,d);d.qpos.set(q);d.qvel.set(v);actual=wt;
      }
      const omega=Math.min(25,Math.sqrt(stiffness/wt)),maxA=Math.max(12,2*gripMu*finger/wt);
      const last=vel.slice();let steps=0;
      for(;carry>=H;carry-=H){
        steps++;
        for(let j=0;j<3;j++){
          const a=held?Math.min(maxA,Math.max(-maxA,(goal[j]*.001-pos[j])*omega*omega-2*omega*vel[j]+(j===1?9.81:0))):0;
          if(d)d.qfrc_applied[j]=actual*a;
          else {
            vel[j]+=(a-(j===1?9.81:0))*H;
            if(j!==1&&pos[1]<=0&&!held)vel[j]=Math.sign(vel[j])*Math.max(Math.abs(vel[j])-mu*9.81*H,0);
            pos[j]+=vel[j]*H;
          }
        }
        if(d){engine.mj_step(m,d);for(let j=0;j<3;j++){pos[j]=d.qpos[j];vel[j]=d.qvel[j]}}
        if(pos[1]<0){
          pos[1]=0;vel[1]=vel[1]<-.15&&!held?-vel[1]*rest:0;
          if(d){d.qpos[1]=0;d.qvel[1]=vel[1]}
        }
      }
      if(steps)for(let j=0;j<3;j++)acc[j]+=(Math.max(-8,Math.min(8,(vel[j]-last[j])/(steps*H)))-acc[j])*(1-Math.exp(-dt*14));
    }
    return {pos,vel,acc,step,reset,ready,get engine(){return d?'MuJoCo':'Analytic'},dispose(){closed=true;d?.delete();m?.delete();d=m=null}};
  }
})();

// One pooled WebGL renderer per gallery. Stop the solver when the dialog closes.
window.studyPlayer=(()=>{
  'use strict';
  const T=THREE, v=(...x)=>new T.Vector3(...x), clamp=(x,l,h)=>Math.min(h,Math.max(l,x));
  const ease=x=>(x=clamp(x,0,1),x*x*(3-2*x));
  const fmt=x=>Number.isFinite(+x)?Number((+x).toFixed(Math.abs(x)<1?3:2)).toString():String(x);
  let engine,rigReady,rig,active;
  function release(root){
    const shapes=new Set(),mats=new Set(),maps=new Set();
    root.traverse(o=>{
      if(o.geometry)shapes.add(o.geometry);
      if(o.material)for(const m of [].concat(o.material)){
        mats.add(m);for(const t of Object.values(m))if(t?.isTexture&&!t.userData?.shared)maps.add(t);
      }
    });
    for(const x of [...shapes,...maps,...mats])x.dispose();
    root.removeFromParent?.();
  }
  function studioMap(renderer){
    const sc=new T.Scene(),panel=new T.PlaneGeometry(1,1);
    sc.background=new T.Color(.28,.31,.35);
    for(const [x,y,z,w,h,p]of [[-3,2,0,3,6,4],[3,1,-2,.55,5,6],[0,4,1,5,3,3],[1,2,4,2,4,1.4],[0,-3,0,9,9,.1]]){
      const box=new T.Mesh(panel,new T.MeshBasicMaterial({color:new T.Color(p,p,p),side:T.DoubleSide}));
      box.position.set(x,y,z);box.scale.set(w,h,1);box.lookAt(0,0,0);sc.add(box);
    }
    const pm=new T.PMREMGenerator(renderer),probe=pm.fromScene(sc,.04,.1,12);
    pm.dispose();release(sc);(probe.texture.userData ||= {}).shared=true;return probe.texture;
  }
  function create(){
    const scene=new T.Scene(),camera=new T.PerspectiveCamera(31,1,.1,20000);
    const renderer=new T.WebGLRenderer({antialias:true,alpha:false,preserveDrawingBuffer:false,powerPreference:'low-power'});
    renderer.outputEncoding=T.sRGBEncoding;renderer.toneMapping=T.ACESFilmicToneMapping;renderer.toneMappingExposure=.92;
    renderer.shadowMap.enabled=true;renderer.shadowMap.type=T.PCFSoftShadowMap;
    scene.background=new T.Color(0x20262a).convertSRGBToLinear();
    scene.environment=studioMap(renderer);
    const hemi=new T.HemisphereLight(0xfff9f4,0x93a6c0,.54);
    const sun=new T.DirectionalLight(0xfff3dc,1.42),rim=new T.DirectionalLight(0xd6f1ff,.78);
    sun.castShadow=true;sun.shadow.mapSize.set(1024,1024);sun.shadow.bias=-.00025;
    scene.add(hemi,sun,rim,sun.target);
    const canvas=renderer.domElement;canvas.className='sim-webgl';canvas.tabIndex=0;
    canvas.setAttribute('aria-label','Drag the object to move it. Drag the background to orbit. Scroll to zoom.');
    return {renderer,scene,camera,sun,rim,canvas};
  }
  // Smooth brushed slate with a subtle radial wash and a fine registration circle.
  function bench(stage,size){
    const c=document.createElement('canvas');c.width=c.height=1024;
    const ctx=c.getContext('2d'),grad=ctx.createRadialGradient(430,465,0,512,512,590);
    grad.addColorStop(0,'#565c60');grad.addColorStop(.28,'#343b41');grad.addColorStop(.68,'#22282e');grad.addColorStop(1,'#151b20');
    ctx.fillStyle=grad;ctx.fillRect(0,0,1024,1024);
    let seed=42;const rand=()=>((seed=(Math.imul(1664525,seed)+1013904223)>>>0)/4294967296);
    const d=ctx.getImageData(0,0,1024,1024);
    for(let i=0;i<d.data.length;i+=4){const a=(rand()-.5)*4;for(let j=0;j<3;j++)d.data[i+j]+=a;}
    ctx.putImageData(d,0,0);ctx.lineWidth=.68;ctx.strokeStyle='#e6f5ff30';
    ctx.beginPath();ctx.arc(512,512,103,0,Math.PI*2);ctx.stroke();
    ctx.translate(512,512);
    for(let i=0;i<72;i++){ctx.rotate(Math.PI/36);ctx.beginPath();ctx.moveTo(106,0);ctx.lineTo(i%9?107.6:111.5,0);ctx.stroke()}
    const tex=new T.CanvasTexture(c);tex.encoding=T.sRGBEncoding;tex.anisotropy=4;
    tex.repeat.set(360/7,360/7);tex.offset.set(.5-180/7,.5-180/7);
    const plane=new T.Mesh(new T.PlaneGeometry(size*360,size*360,90,90),new T.MeshStandardMaterial({roughness:.75,metalness:.15,map:tex,envMapIntensity:.18}));
    plane.rotation.x=-Math.PI/2;plane.position.y=-.07;plane.receiveShadow=true;stage.add(plane);
    const a=document.createElement('canvas');a.width=a.height=128;const cx=a.getContext('2d'),fade=cx.createRadialGradient(64,64,1,64,64,64);
    fade.addColorStop(0,'#010408fb');fade.addColorStop(.5,'#030405b5');fade.addColorStop(1,'#01020300');
    cx.fillStyle=fade;cx.fillRect(0,0,128,128);
    const shade=new T.Mesh(new T.PlaneGeometry(1,1),new T.MeshBasicMaterial({transparent:true,depthWrite:false,map:new T.CanvasTexture(a)}));
    shade.rotation.x=-Math.PI/2;stage.add(shade);return shade;
  }
  function requestHand(E){
    if(rigReady)return rigReady;
    const mount=new T.Group();
    return rigReady=window.loadDexHand(mount,'/assets/physics/live/').then(h=>{
      // Solve in metres and display the calibrated hand in the millimetre workspace.
      mount.scale.setScalar(1000);mount.visible=false;E.scene.add(mount);rig={mount,h};
    }).catch(e=>{console.warn('CyberDex',e);rigReady=null});
  }
  function poseHand(E,holder,g,alpha,id){
    if(!rig)return;
    const {mount,h}=rig; mount.visible=alpha>0.02;
    if(!mount.visible)return;
    const w=clamp(g.width+2.65,13,140);
    const rot=holder.quaternion.clone();
    // Keep the palm on the upper side when turning a nozzle through a large angle.
    const side=id==='peanut-butter-stir'||id==='peanut-butter-scoop'?-1.28:
      id==='peanut-butter-pour'?1.37+.56*ease(holder.rotation.z/1.45):id==='alcohol-sprayer'||id==='glue-dispensing'?1.37:0;
    const twist=Math.max(side,holder.rotation.z-1.15);
    rot.multiply(new T.Quaternion().setFromAxisAngle(v(0,0,1),-twist));
    const world=v(g.x,g.y,g.z).applyQuaternion(holder.quaternion).add(holder.position);
    const padOffset=v(-7,-1+(1-alpha)*74,-.7).applyQuaternion(rot);world.add(padOffset);
    world.y+=45*(1-alpha);
    h.move({point:v(0,1,0),quaternion:rot,width:w*.001,open:1-alpha},true,.016,true);
    h.grip.position.copy(world.multiplyScalar(.001));mount.updateMatrixWorld(true);
    // Resolve the calibrated link meshes against the same support plane. Only
    // examine vertices whose transformed bounding boxes touch the tabletop.
    let low=0;
    const box=new T.Box3();
    for(const link of h.links)for(const mesh of link.children){
      if(!mesh.isMesh||!mesh.geometry.boundingBox)continue;
      if(box.copy(mesh.geometry.boundingBox).applyMatrix4(mesh.matrixWorld).min.y>=low)continue;
      const a=mesh.geometry.attributes.position.array,e=mesh.matrixWorld.elements;
      for(let i=0;i<a.length;i+=3)low=Math.min(low,e[1]*a[i]+e[5]*a[i+1]+e[9]*a[i+2]+e[13]);
    }
    if(low<0){h.grip.position.y-=low*.001;mount.updateMatrixWorld(true)}
  }
  function open(mount,item){
    stop();
    const E=engine ||= create(),{canvas,camera,renderer,scene,sun,rim}=E;
    const stage=new T.Group(),holder=new T.Group();scene.add(stage);stage.add(holder);
    const K=studyKit(item,stage),asset=studyFactories[item.id](K);
    const root=asset.root;holder.add(root);
    const state=studyDynamics(K),initialMass=K.val('mass_g',100,'Body');
    const init={t:0,u:0,dt:0,tilt:0,ax:0,az:0,lift:0,tableY:0,reset:true};
    let result=asset.update(init)||{};
    root.updateMatrixWorld(true);
    const bound=new T.Box3().setFromObject(root),sz=bound.getSize(v()),center=bound.getCenter(v());
    const size=Math.max(sz.x,sz.y,sz.z,12);
    if(!Number.isFinite(size))throw new Error('Invalid study geometry');
    const radius=sz.length(),rise=asset.autoLift||clamp(size*.43,40,118);
    const shadow=bench(stage,size*1.08);
    sun.position.set(-size*1.85,size*3,size*1.7);rim.position.set(size*1.5,size*2,-size*2.3);
    const r=size*1.8+70;
    Object.assign(sun.shadow.camera,{left:-r,right:r,top:r,bottom:-r,near:1,far:size*10+400});sun.shadow.camera.updateProjectionMatrix();
    sun.shadow.normalBias=size*.0016;
    const ctrl=new AbortController(),on=(el,name,f,opts={})=>el.addEventListener(name,f,{...opts,signal:ctrl.signal});
    const holderUI=document.createElement('section');holderUI.className='sim-bench';holderUI.dataset.model=item.id;
    holderUI.innerHTML='<div class="sim-stage"><div class="sim-nav"><button type="button" class="sim-home" title="Reset model and camera" aria-label="Reset model and camera">↺</button><button type="button" class="sim-screen" title="Enlarge view" aria-label="Enlarge view">⛶</button></div><div class="sim-status"></div><div class="sim-readings"><span></span><strong></strong></div></div><div class="sim-tools"><button type="button" class="sim-grip">Lift</button><button type="button" class="sim-action"></button><input class="sim-range" type="range" min="0" max="100" step="1" value="0" aria-label="Action progress"></div><div class="sim-help">Drag object to move · Drag background to orbit · Scroll to zoom</div>';
    const $=s=>holderUI.querySelector(s),viewport=$('.sim-stage'),liftBtn=$('.sim-grip'),action=$('.sim-action'),range=$('.sim-range');
    const status=$('.sim-status'),live=$('.sim-readings span'),value=$('.sim-readings strong');
    const set=(node,s)=>{if(node.textContent!==s)node.textContent=s};
    action.textContent=asset.action;range.setAttribute('aria-label',asset.action+' progress');
    viewport.prepend(canvas);mount.prepend(holderUI);
    const chooser=mount.closest('dialog')||mount;
    let t=0,last=0,raf=0,playing=true,held=false,hand=0,u=0,demand=0,drag=null,reset=true,tilt=0,zoom=1,focus=0,scope=0,fluidLift=0,rest=-bound.min.y,activeHand=false,lowering=false;
    let yaw=.27,pitch=item.id.startsWith('peanut-butter')?.54:sz.y<.36*size?.74:.34;
    const goal=[0,0,0],ray=new T.Raycaster(),look=v(0,center.y+rest,0),direction=v();
    let mass=initialMass,aimYaw=yaw,aimPitch=pitch,aimZoom=1;
    function setGrip(next){
      if(!next&&asset.tiltMax&&u>.002){lowering=true;demand=0;range.value=0;return}
      lowering=false;held=next;
      if(held){goal[0]=state.pos[0]*1000;goal[1]=rise;goal[2]=state.pos[2]*1000;
        requestHand(E).then(()=>{if(!rig&&playing){held=false;demand=0;range.value=0;set(liftBtn,'Retry lift');status.title='Hand asset unavailable. Retry to reload.'}})}
      else {goal[1]=0;if(asset.tiltMax){demand=0;range.value=0}}
    }
    function command(target){
      demand=clamp(target,0,1);if(demand>0)lowering=false;
      if(asset.tiltMax&&demand>.005&&!held)setGrip(true);
      range.value=Math.round(100*demand);
    }
    function resetPose(){
      goal.fill(0);drag=null;state.reset();t=u=tilt=hand=fluidLift=focus=0;reset=true;held=false;lowering=false;
      mass=initialMass;scope=0;aimZoom=zoom=1;aimYaw=yaw=.27;aimPitch=pitch=item.id.startsWith('peanut-butter')?.54:sz.y<.36*size?.74:.34;command(0);
      holder.rotation.set(0,0,0);holder.position.set(0,rest,0);
    }
    function resize(){
      const w=viewport.clientWidth,h=viewport.clientHeight;
      if(!w||!h)return;
      renderer.setPixelRatio(Math.min(1.65,devicePixelRatio||1));renderer.setSize(w,h,false);
      camera.aspect=w/h;camera.updateProjectionMatrix();
    }
    const obs=new ResizeObserver(resize);obs.observe(viewport);resize();
    on(liftBtn,'click',()=>setGrip(!held));on(action,'click',()=>command(demand>.02?0:1));
    on(range,'input',()=>command(+range.value*.01));on(range,'keydown',e=>e.stopPropagation());
    on($('.sim-home'),'click',resetPose);
    on($('.sim-screen'),'click',()=>{chooser.classList.toggle('sim-expanded');resize()});
    on(canvas,'wheel',e=>{e.preventDefault();aimZoom=clamp(aimZoom*Math.exp(e.deltaY*.001),.52,2.15)},{passive:false});
    on(canvas,'pointerdown',e=>{
      if(drag)return;
      const b=canvas.getBoundingClientRect();ray.setFromCamera({x:(e.clientX-b.x)/b.width*2-1,y:1-(e.clientY-b.y)/b.height*2},camera);
      const pick=ray.intersectObject(root,true).some(x=>x.object.visible)&&!e.shiftKey&&e.button===0;
      if(pick)setGrip(true);
      drag={id:e.pointerId,pick,x:e.clientX,y:e.clientY,ox:state.pos[0]*1000,oy:state.pos[1]*1000,oz:state.pos[2]*1000,yaw,pitch};
      canvas.setPointerCapture(e.pointerId);canvas.style.cursor='grabbing';
    });
    on(canvas,'pointermove',e=>{
      if(!drag||drag.id!==e.pointerId)return;
      const dx=e.clientX-drag.x,dy=e.clientY-drag.y;
      if(drag.pick){
        const k=scope/Math.max(canvas.clientHeight,1);
        goal[0]=clamp(drag.ox+Math.cos(yaw)*dx*k,-size*.75,size*.75);
        goal[2]=clamp(drag.oz-Math.sin(yaw)*dx*k,-size*.75,size*.75);
        goal[1]=clamp(drag.oy-dy*k+Math.min(24,size*.18),0,Math.max(175,size*1.25));
      }else{aimYaw=drag.yaw-dx*.009;aimPitch=clamp(drag.pitch+dy*.008,.075,1.47)}
    });
    const up=e=>{if(drag?.id===e.pointerId){if(drag.pick&&!asset.tiltMax)setGrip(false);drag=null;canvas.style.cursor='grab'}};
    on(canvas,'pointerup',up);on(canvas,'pointercancel',up);on(canvas,'lostpointercapture',up);
    function frame(time){
      if(!playing)return;
      raf=requestAnimationFrame(frame);
      if(document.hidden||!viewport.clientWidth)return;
      const dt=last?clamp((time-last)*.001,.0001,.05):.016;last=time;t+=dt;
      const smooth=(a,b,w)=>a+(b-a)*(1-Math.exp(-dt*w));
      if(lowering&&u<=.002)setGrip(false);
      const target=held&&rig?1:0;hand=clamp(hand+Math.sign(target-hand)*Math.min(dt*5,Math.abs(target-hand)),0,1);
      activeHand=held&&hand>.99;
      if(asset.tiltMax)fluidLift=ease((state.pos[1]*1000/rise-.4)/.56);
      const limit=asset.tiltMax?dt*.87:dt*1.65;
      const targetU=asset.tiltMax?demand*fluidLift:demand;
      u+=clamp(targetU-u,-limit,limit);tilt=(asset.tiltMax||0)*ease(u);
      const powering=activeHand;
      state.step(dt,goal,powering,mass);
      let [x,y,z]=state.pos.map(x=>x*1000);
      holder.rotation.z=tilt;
      holder.position.set(x,y+rest,z);holder.updateMatrixWorld(true);
      const info=asset.update({t,dt,u,tilt,ax:state.acc[0],az:state.acc[2],lift:y,reset,tableY:0})||result;
      reset=false;result=info;
      if(info.mass>0)mass=info.mass;
      // Solve table support from the visible surface instead of the oriented box.
      holder.updateMatrixWorld(true);
      if(y<size*.9+3){
        let lowest=Infinity;
        root.traverseVisible(o=>{
          if(!o.isMesh||o.material?.visible===false||o.userData.ignoreTable)return;
          const a=o.geometry.attributes.position;
          if(!a)return;
          const e=o.matrixWorld.elements;
          if(!o.geometry.boundingBox)o.geometry.computeBoundingBox();
          const b=o.geometry.boundingBox;
          const lo=e[13]+e[1]*(e[1]<0?b.max.x:b.min.x)+e[5]*(e[5]<0?b.max.y:b.min.y)+e[9]*(e[9]<0?b.max.z:b.min.z);
          if(lo>=lowest-.005)return;
          if(Math.abs(e[1])+Math.abs(e[9])<1e-7){lowest=Math.min(lowest,lo);return}
          const p=a.array;
          for(let i=0;i<p.length;i+=3)lowest=Math.min(lowest,e[1]*p[i]+e[5]*p[i+1]+e[9]*p[i+2]+e[13]);
        });
        if(Number.isFinite(lowest)){
          if(tilt<.0001)rest-=lowest-y;
          holder.position.y+=tilt>.0001?Math.max(0,-lowest):y-lowest;
        }
      }
      holder.updateMatrixWorld(true);
      if(asset.support&&y<28){
        // Keep the ladle above both the pan floor and the raised, rounded rim.
        const dy=asset.support();
        if(dy>0){holder.position.y+=dy;holder.updateMatrixWorld(true)}
      }
      shadow.position.set(x+center.x,.08,z+center.z);
      shadow.scale.set((sz.x*1.36+8+y*.65),(sz.z*1.45+6+y*.65),1);shadow.material.opacity=.62*Math.exp(-y/(size*.15));
      poseHand(E,holder,asset.grasp,ease(hand),item.id);
      yaw=smooth(yaw,aimYaw,18);pitch=smooth(pitch,aimPitch,18);zoom=smooth(zoom,aimZoom,13);
      const f=1-Math.exp(-dt*5);
      focus+=(Math.max(hand,asset.tiltMax?u:0)-focus)*f;
      const wanted=Math.max(asset.support?size*1.61/camera.aspect:0,sz.y*1.37,sz.x*1.35/camera.aspect,sz.z*1.26, radius*.86);
      const extent=Math.max(wanted,asset.frameSize||0,sz.y+rise+65,size*.98+135,asset.tiltMax?300:226);
      const expand=item.id==='rubber-band'||item.id==='thread-spool'||item.id==='peanut-butter-scoop';
      const h=Math.max(wanted+(extent-wanted)*focus,expand?(asset.frameSize||0)*u*1.26:0)*zoom;
      scope=h;
      const targetY=Math.max(size*.07,rest+center.y)+(y*.68+Math.min(47,rise*(asset.tiltMax&&rise<100?.30:.49)))*focus;
      look.lerp(v(x*.8+center.x*Math.cos(tilt)-(asset.support?47*(1-focus):0),targetY,z*.8+center.z),last===time&&t<.025?1:f);
      const dist=h/(2*Math.tan(camera.fov*Math.PI/360));
      camera.near=Math.max(1,dist*.04);camera.far=dist*74;camera.updateProjectionMatrix();
      direction.set(Math.sin(yaw)*Math.cos(pitch),Math.sin(pitch),Math.cos(yaw)*Math.cos(pitch));
      camera.position.copy(look).addScaledVector(direction,dist);camera.lookAt(look);
      renderer.render(scene,camera);
      set(liftBtn,held?'Release':(!rig&&status.title?'Retry lift':'Lift'));liftBtn.setAttribute('aria-pressed',String(held));
      set(action,demand>.02?'Return':asset.action);action.setAttribute('aria-pressed',String(demand>.02));
      set(live,fmt(mass)+' g');
      if(item.groups.some(g=>g.title==='Fluid')){
        const number=document.querySelector('[data-live-mass]');
        if(number)set(number,fmt(mass)+' g');
      }set(value,info.label+'  '+fmt(info.value)+(info.unit&&info.unit!=='1'?' '+info.unit:''));
      set(status,lowering?'Returning':held?(hand<.99?'Grasping':'In hand'):y>1?'Released':'On table');
      holderUI.dataset.engine=state.engine;
      holderUI.dataset.lift=y.toFixed(2);holderUI.dataset.mass=mass.toFixed(4);holderUI.dataset.action=u.toFixed(4);
    }
    active={root,asset,state,stage,E,holder,resetPose,holderUI,stop(){
      playing=false;cancelAnimationFrame(raf);ctrl.abort();obs.disconnect();chooser.classList.remove('sim-expanded');
      if(rig)rig.mount.visible=false;state.dispose();scene.remove(stage);release(stage);holderUI.remove();
    }};
    frame(performance.now());
    return active;
  }
  function stop(){if(active){active.stop();active=null}}
  return {open,stop,get current(){return active}};
})();
