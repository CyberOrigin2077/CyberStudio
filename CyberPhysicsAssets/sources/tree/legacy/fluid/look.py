s=open('add2').read();cut=s.index('shell(bpy.data.materials');s=s[:cut]+open('studio.txt').read()+'\n'+s[s.index('water=bpy.data'):]
s=s.replace('(.65,.925,.975),.052,.94,1.,1.333,.62)','(.882,.969,.988),.048,.975,1.,1.333,.55)\nwindow(water,.18)').replace('(.008,.23,.47,1)','(.32,.79,.88,1)').replace('(.15,.95,1.,1)','(.52,.96,1.,1)').replace('(.006,.30,.58),.07,.48','(.30,.75,.9),.06,.92').replace('(.15,.25,.39,1)','(.81,.89,1.,1)').replace('(.037,.063,.10,1)','(.087,.158,.232,1)').replace('=.55;emis.location','=.32;emis.location')
s=s.replace('S.frame_set(430);bpy.ops.wm.save_as_mainfile','''# Soft graduated environment for the side view, visible also through the liquid.
bpy.ops.mesh.primitive_plane_add(size=1.);wall=bpy.context.object;wall.name="Frosted studio sweep";wall.parent=cam;wall.location=(0,0,-.91);wall.scale=(1.22,.49,1.)
bgmat=bpy.data.materials.new('Seamless blue-grey gradient');bgmat.use_nodes=True;wall.data.materials.append(bgmat)
nt=bgmat.node_tree;n=nt.nodes;n.clear();L=nt.links.new
uv=n.new('ShaderNodeTexCoord');xyz=n.new('ShaderNodeSeparateXYZ');L(uv.outputs['Generated'],xyz.inputs[0])
r=n.new('ShaderNodeValToRGB');L(xyz.outputs[1],r.inputs[0])
r.color_ramp.elements[0].position=.22;r.color_ramp.elements[0].color=(.045,.095,.15,1)
r.color_ramp.elements[1].position=.84;r.color_ramp.elements[1].color=(.27,.39,.53,1)
mid=r.color_ramp.elements.new(.47);mid.color=(.115,.217,.31,1)
em=n.new('ShaderNodeEmission');L(r.outputs[0],em.inputs[0]);L(em.outputs[0],n.new('ShaderNodeOutputMaterial').inputs[0])
S.frame_set(430);bpy.ops.wm.save_as_mainfile''')
open('add.py','w').write(s)
