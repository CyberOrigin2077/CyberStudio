def shell(m,wt,gloss):
 nt=m.node_tree;n=nt.nodes;n.clear();L=nt.links.new
 def new(t,x,y):
  o=n.new('ShaderNode'+t);o.location=(x,y);return o
 fres=new('Fresnel',-620,210);fres.inputs[0].default_value=1.42
 mult=new('Math',-390,230);mult.operation='MULTIPLY_ADD';mult.inputs[1].default_value=wt;mult.inputs[2].default_value=.012;mult.use_clamp=True;L(fres.outputs[0],mult.inputs[0])
 tr=new('BsdfTransparent',-280,0);tr.inputs[0].default_value=(.997,1.,1.,1)
 bs=new('BsdfAnisotropic',-280,-155);bs.inputs['Color'].default_value=(.81,.94,1.,1);bs.inputs['Roughness'].default_value=gloss
 mix=new('MixShader',0,80);L(mult.outputs[0],mix.inputs[0]);L(tr.outputs[0],mix.inputs[1]);L(bs.outputs[0],mix.inputs[2])
 out=new('OutputMaterial',250,90);L(mix.outputs[0],out.inputs[0])
def sidewater(m):
 nt=m.node_tree;n=nt.nodes;L=nt.links.new;bs=n['Principled BSDF']
 geo=n.new('ShaderNodeNewGeometry');geo.location=(-850,70)
 norm=n.new('ShaderNodeVectorMath');norm.operation='DOT_PRODUCT';norm.inputs[1].default_value=(0.,1.,0.);norm.location=(-620,210);L(geo.outputs['Normal'],norm.inputs[0])
 fac=n.new('ShaderNodeMapRange');fac.inputs['From Min'].default_value=.84;fac.inputs['From Max'].default_value=.997;fac.location=(-380,210);L(norm.outputs['Value'],fac.inputs[0])
 mix=n.new('ShaderNodeMixRGB');mix.location=(-190,160);mix.inputs[1].default_value=(.008,.23,.47,1);mix.inputs[2].default_value=(.15,.95,1.,1)
 L(fac.outputs[0],mix.inputs[0]);L(mix.outputs[0],bs.inputs['Base Color'])
 emis=n.new('ShaderNodeMath');emis.operation='MULTIPLY';emis.inputs[1].default_value=.55;emis.location=(-100,-300)
 L(fac.outputs[0],emis.inputs[0]);L(emis.outputs[0],bs.inputs['Emission Strength']);bs.inputs['Emission Color'].default_value=(.08,.92,1.,1)
shell(bpy.data.materials['PET / cool translucent'],1.15,.10)
shell(bpy.data.materials['Mould ridges'],1.43,.13)

