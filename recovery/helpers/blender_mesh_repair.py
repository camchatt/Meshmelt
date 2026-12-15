import sys,json,time
from pathlib import Path
import bpy
import numpy as np
args=sys.argv[sys.argv.index('--')+1:];source,destination=map(Path,args[:2]);start=time.monotonic()
with np.load(source,allow_pickle=False) as data:
    vertices=data['vertices'];faces=data['faces']
mesh=bpy.data.meshes.new('SourceGeometry');mesh.from_pydata(vertices.tolist(),[],faces.tolist());mesh.update()
obj=bpy.data.objects.new('RepairCandidate',mesh);bpy.context.collection.objects.link(obj)
bpy.context.view_layer.objects.active=obj;obj.select_set(True)
empty=bpy.data.collections.new('EmptyBooleanOperand');bpy.context.scene.collection.children.link(empty)
modifier=obj.modifiers.new(name='ResolveSurfaceCrossings',type='BOOLEAN')
modifier.operation='UNION';modifier.solver='EXACT';modifier.operand_type='COLLECTION';modifier.collection=empty
modifier.use_self=True
bpy.ops.object.modifier_apply(modifier=modifier.name)
result=obj.data;result.calc_loop_triangles()
output_vertices=np.asarray([vertex.co[:] for vertex in result.vertices],dtype=np.float64)
output_faces=np.asarray([triangle.vertices[:] for triangle in result.loop_triangles],dtype=np.int64)
np.savez(destination,vertices=output_vertices,faces=output_faces)
report={'engine':'Blender Exact Boolean','version':bpy.app.version_string,'operand':'empty collection','operation':'UNION','self_intersections':True,'source_vertices':len(vertices),'source_triangles':len(faces),'result_vertices':len(output_vertices),'result_triangles':len(output_faces),'seconds':time.monotonic()-start}
destination.with_suffix('.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8');print(json.dumps(report),flush=True)
