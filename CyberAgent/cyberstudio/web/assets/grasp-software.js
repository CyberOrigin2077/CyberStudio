// Low-power fallback for browsers without WebGL2. Rasterise the same transformed
// GLB and Wuji triangles into a bounded canvas, using an inverse-depth buffer.
import { Matrix3, Matrix4 } from './salon/three.js'

export function softwareRenderer() {
  const canvas=document.createElement('canvas')
  const ctx=canvas.getContext('2d')
  const vp=new Matrix4(), local=new Matrix4(), normal=new Matrix3()
  let image, depth, scratch=new Float32Array(0), w=0,h=0
  function setSize(width,height) {
    const ratio=Math.min(1,820/width,620/height)
    const x=Math.max(1,Math.round(ratio*width)),y=Math.max(1,Math.round(ratio*height))
    if(x===w&&y===h)return
    canvas.width=w=x;canvas.height=h=y
    image=ctx.createImageData(w,h)
    depth=new Float32Array(w*h)
  }
  function draw(mesh) {
    if(!mesh.isMesh)return
    const g=mesh.geometry,m=mesh.material
    const p=g.getAttribute('position'), n=g.getAttribute('normal'),indices=g.index?.array
    if(!p || m.opacity===0)return
    const count=p.count
    if(scratch.length<count*4)scratch=new Float32Array(count*4)
    const v=scratch, mat=local.multiplyMatrices(vp,mesh.matrixWorld).elements
    const nm=normal.getNormalMatrix(mesh.matrixWorld).elements
    const c=m.color.clone().convertLinearToSRGB()
    const R=255*c.r,G=255*c.g,B=255*c.b
    for(let i=0;i<count;i++) {
      const x=p.getX(i),y=p.getY(i),z=p.getZ(i),j=i*4
      const iw=1/(mat[3]*x+mat[7]*y+mat[11]*z+mat[15])
      v[j]=((mat[0]*x+mat[4]*y+mat[8]*z+mat[12])*iw+1)*.5*w
      v[j+1]=(1-(mat[1]*x+mat[5]*y+mat[9]*z+mat[13])*iw)*.5*h
      v[j+2]=iw
      if(n){
        const a=n.getX(i),b=n.getY(i),d=n.getZ(i)
        const nx=nm[0]*a+nm[3]*b+nm[6]*d, ny=nm[1]*a+nm[4]*b+nm[7]*d, nz=nm[2]*a+nm[5]*b+nm[8]*d
        v[j+3]=.46+.6*Math.max(0,(-.38*nx-.42*ny+.82*nz)/Math.max(Math.sqrt(nx*nx+ny*ny+nz*nz),1e-9))
      }else v[j+3]=.9
    }
    const pixels=image.data,end=indices?.length||count
    for(let i=0;i<end;i+=3){
      const a=(indices?indices[i]:i)*4,b=(indices?indices[i+1]:i+1)*4,d=(indices?indices[i+2]:i+2)*4
      if(v[a+2]<=0||v[b+2]<=0||v[d+2]<=0)continue
      const ax=v[a],ay=v[a+1],bx=v[b],by=v[b+1],dx=v[d],dy=v[d+1]
      const area=(bx-ax)*(dy-ay)-(by-ay)*(dx-ax)
      if(Math.abs(area)<1e-5)continue
      const x0=Math.max(0,Math.ceil(Math.min(ax,bx,dx)-.5)), y0=Math.max(0,Math.ceil(Math.min(ay,by,dy)-.5))
      const x1=Math.min(w-1,Math.floor(Math.max(ax,bx,dx)-.5)), y1=Math.min(h-1,Math.floor(Math.max(ay,by,dy)-.5))
      if(x0>x1||y0>y1)continue
      const ux=(dy-ay)/area,uy=(ax-dx)/area,tx=(ay-by)/area,ty=(bx-ax)/area
      for(let y=y0;y<=y1;y++){
        let u=ux*(x0+.5-ax)+uy*(y+.5-ay), t=tx*(x0+.5-ax)+ty*(y+.5-ay)
        for(let x=x0;x<=x1;x++,u+=ux,t+=tx){
          const s=1-u-t
          if(s<0||u<0||t<0)continue
          const index=y*w+x
          const z=s*v[a+2]+u*v[b+2]+t*v[d+2]
          if(z<=depth[index])continue
          depth[index]=z
          const shade=s*v[a+3]+u*v[b+3]+t*v[d+3]
          pixels[4*index]=R*shade
          pixels[4*index+1]=G*shade
          pixels[4*index+2]=B*shade
          pixels[4*index+3]=255
        }
      }
    }
  }
  function render(scene,camera){
    if(!image)return
    image.data.fill(0);depth.fill(0)
    scene.updateMatrixWorld()
    camera.updateMatrixWorld()
    vp.multiplyMatrices(camera.projectionMatrix,camera.matrixWorldInverse)
    scene.traverseVisible(draw)
    ctx.putImageData(image,0,0)
  }
  return {domElement:canvas,render,setSize,dispose(){canvas.width=canvas.height=1;image=depth=scratch=null}}
}
