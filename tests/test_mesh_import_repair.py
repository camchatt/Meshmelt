import io,json,tempfile,unittest,zipfile
from pathlib import Path
from unittest.mock import patch
import numpy as np
import trimesh
from recovery.mesh_import import import_mesh,prepare_import
from recovery.mesh_repair import repair_mesh,repair_mesh_file,inspect_mesh


def package_model(xml,extras=None):
    buffer=io.BytesIO()
    with zipfile.ZipFile(buffer,'w',compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr('3D/3dmodel.model',xml)
        for name,data in (extras or {}).items():archive.writestr(name,data)
    return buffer.getvalue()


def model_xml(unit='inch',tail=None):
    mesh=trimesh.creation.box(bounds=[[0,0,0],[1,1,1]])
    vertices=''.join(f'<vertex x="{x}" y="{y}" z="{z}"/>' for x,y,z in mesh.vertices)
    triangles=''.join(f'<triangle v1="{a}" v2="{b}" v3="{c}"/>' for a,b,c in mesh.faces)
    return f'''<model xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02" unit="{unit}"><resources>
    <object id="1" type="model"><mesh><vertices>{vertices}</vertices><triangles>{triangles}</triangles></mesh></object>
    <object id="2" type="model"><components><component objectid="1" transform="1 0 0 0 1 0 0 0 1 2 0 0"/></components></object>
    </resources>{tail or '<build><item objectid="1"/><item objectid="2" transform="1 0 0 0 1 0 0 0 1 0 3 0"/></build>'}</model>'''


class MeshImportTests(unittest.TestCase):
    def test_3mf_instances_transforms_and_explicit_units(self):
        mesh,report=import_mesh(package_model(model_xml()),'assembly.3mf')
        self.assertEqual(len(mesh.faces),24)
        self.assertEqual(len(report['instances']),2)
        np.testing.assert_allclose(mesh.bounds,[[0,0,0],[76.2,101.6,25.4]],atol=1e-9)
        self.assertEqual(report['source_units'],'inch')
        self.assertEqual(report['unit_authority'],'3MF model metadata')

    def test_obj_geometry_does_not_fetch_materials(self):
        data=b'mtllib https://example.invalid/material.mtl\no test\nv 0 0 0\nv 1 0 0\nv 1 1 0\nv 0 1 0\nf -4 -3 -2 -1\n'
        with patch('urllib.request.urlopen',side_effect=AssertionError('Network fetch forbidden')):
            mesh,report=import_mesh(data,'part.obj')
        self.assertEqual(len(mesh.faces),2)
        self.assertFalse(report['external_resources_loaded'])
        self.assertEqual(report['source_units'],'unspecified')

    def test_original_stl_bytes_are_preserved(self):
        data=trimesh.creation.box().export(file_type='stl')
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);original=root/'original.stl';working=root/'imported.stl';original.write_bytes(data)
            report=prepare_import(original,working,root/'import.json')
            self.assertEqual(original.read_bytes(),data)
            self.assertEqual(working.read_bytes(),data)
            self.assertTrue(report['original_immutable'])

    def test_explicit_units_normalize_stl_and_obj_to_the_same_physical_size(self):
        for extension in ('stl', 'obj'):
            for unit, size in (('inch', 1.), ('centimeter', 2.54), ('meter', 0.0254)):
                with self.subTest(extension=extension, unit=unit), tempfile.TemporaryDirectory() as directory:
                    root = Path(directory)
                    original = root / ('original.' + extension)
                    normalized = root / 'imported.stl'
                    mesh = trimesh.creation.box(extents=[size, size, size])
                    mesh.export(original)
                    original_bytes = original.read_bytes()
                    report = prepare_import(original, normalized, root / 'report.json', source_unit=unit)
                    result = trimesh.load(normalized, force='mesh', process=False)
                    np.testing.assert_allclose(result.extents, [25.4] * 3, atol=1e-5, rtol=0)
                    self.assertEqual(original.read_bytes(), original_bytes)
                    self.assertEqual(report['interpreted_source_unit'], unit)
                    self.assertEqual(report['unit_authority'], 'user selection')
                    self.assertEqual(report['working_units'], 'mm')

    def test_unit_override_is_rejected_for_3mf_and_invalid_stl_units(self):
        with self.assertRaisesRegex(ValueError, '3MF imports use'):
            import_mesh(package_model(model_xml()), 'part.3mf', source_unit='millimeter')
        with self.assertRaisesRegex(ValueError, 'supported source unit'):
            import_mesh(trimesh.creation.box().export(file_type='stl'), 'part.stl', source_unit='yard')

    def test_unsafe_3mf_packages_and_graphs_rejected(self):
        cases=[package_model(model_xml(),{'../escape.model':b'bad'}),
               package_model('<!DOCTYPE model [<!ENTITY x SYSTEM "file:///secret">]>'+model_xml()),
               package_model(model_xml(),{'padding.bin':b'A'*(2*1024*1024)}),
               package_model(model_xml(),{'_rels/.rels':b'<Relationships><Relationship TargetMode="External" Target="https://example.invalid/file"/></Relationships>'}),
               package_model('<model><resources><object id="1"><components><component objectid="1"/></components></object></resources><build><item objectid="1"/></build></model>')]
        for data in cases:
            with self.subTest(size=len(data)),self.assertRaises(ValueError):import_mesh(data,'bad.3mf')


class MultiFile3MFTests(unittest.TestCase):
    @staticmethod
    def assembly(unit='millimeter', component_path='/3D/Objects/parts.model'):
        child=model_xml(unit=unit).replace('id="2" type="model"','id="2" type="other"')
        # Root references two distinct IDs in one model file, like a Bambu
        # project. The child's build must not create extra instances.
        root=f'''<model xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02"
          xmlns:p="http://schemas.microsoft.com/3dmanufacturing/production/2015/06" unit="millimeter">
          <resources><object id="3"><components>
          <component p:path="{component_path}" objectid="1"/>
          <component p:path="{component_path}" objectid="2" transform="-2 0 0 0 2 0 0 0 3 10 0 0"/>
          </components></object></resources>
          <build><item objectid="3" transform="1 0 0 0 1 0 0 0 1 0 20 0"/></build></model>'''
        return root,child

    def test_two_objects_same_part_nested_transforms_reflection_and_child_build_ignored(self):
        root,child=self.assembly()
        mesh,report=import_mesh(package_model(root,{'3D/Objects/parts.model':child}),'project.3mf')
        self.assertEqual(len(mesh.faces),24)
        self.assertEqual([p['object_id'] for p in report['instances']],['1','1'])
        # Object 2 is an assembly containing object 1: mirror * translation
        # must compose in that order. Reflections retain outward winding.
        np.testing.assert_allclose(mesh.bounds,[[0,20,0],[6,22,3]])
        self.assertGreater(mesh.volume,0)
        self.assertEqual(len(report['instances']),2)
        self.assertFalse(report['slicer_roles_interpreted'])

    def test_mesh_object_ids_types_and_file_scopes_preserved(self):
        root,child=self.assembly()
        # Actual failure: two separate meshes in one referenced model part.
        from lxml import etree
        tree=etree.fromstring(child.encode());objects=tree.findall('./{*}resources/{*}object')
        second=objects[1];second.remove(second[0]);second.append(etree.fromstring(etree.tostring(objects[0][0])))
        mesh,report=import_mesh(package_model(root,{'3D/Objects/parts.model':etree.tostring(tree)}),'project.3mf')
        self.assertEqual(len(mesh.faces),24)
        self.assertEqual([p['object_id'] for p in report['instances']],['1','2'])
        self.assertEqual([p['object_type'] for p in report['instances']],['model','other'])
        np.testing.assert_allclose(mesh.bounds,[[0,20,0],[10,22,3]])
        # Root object ID 1 does not shadow child ID 1.
        root=root.replace('object id="3"','object id="1"').replace('objectid="3"','objectid="1"')
        again,_=import_mesh(package_model(root,{'3D/Objects/parts.model':etree.tostring(tree)}),'scoped.3mf')
        np.testing.assert_allclose(again.vertices,mesh.vertices)

    def test_root_build_crossfile_and_model_unit_conversion(self):
        root,child=self.assembly(unit='inch')
        root=root[:root.index('<resources>')]+'''<resources/><build><item p:path="/3D/Objects/parts.model"
             objectid="2" transform="1 0 0 0 1 0 0 0 1 0 20 0"/></build></model>'''
        mesh,report=import_mesh(package_model(root,{'3D/Objects/parts.model':child}),'inch-part.3mf')
        np.testing.assert_allclose(mesh.bounds,[[50.8,20,0],[76.2,45.4,25.4]])
        self.assertEqual(report['instances'][0]['source_units'],'inch')

    def test_crossfile_graph_failures_and_budgets_are_bounded(self):
        root,child=self.assembly()
        cases=[(root.replace('objectid="2"','objectid="99"'),child),
               (root.replace('/3D/Objects/parts.model','/3D/missing.model'),child),
               (root,child.replace('<component objectid="1"','<component xmlns:p="urn:p" p:path="/3D/3dmodel.model" objectid="1"')),
               (root.replace('1 0 0 0 1 0 0 0 1 0 20 0','0 0 0 0 0 0 0 0 0 0 20 0'),child),
               (root.replace('/3D/Objects/parts.model','/3D/Objects/../parts.model'),child),
               (root,child.replace('v1="1"','v1="999"')),
               (root,child.replace('<mesh>','<unused>').replace('</mesh>','</unused>'))]
        for main,other in cases:
            with self.subTest(main=main[:40]),self.assertRaises(ValueError):
                import_mesh(package_model(main,{'3D/Objects/parts.model':other}),'bad.3mf')
        with patch('recovery.mesh_import.MAX_TRIANGLES',20),self.assertRaisesRegex(ValueError,'expanded'):
            import_mesh(package_model(root,{'3D/Objects/parts.model':child}),'expanded.3mf')
        # Leaf instances can explode even with just one stored triangle mesh.
        many=root.replace('</components>',('<component p:path="/3D/Objects/parts.model" objectid="1"/>'*1000)+'</components>')
        with self.assertRaisesRegex(ValueError,'instance limit'):
            import_mesh(package_model(many,{'3D/Objects/parts.model':child}),'instances.3mf')


class MeshRepairTests(unittest.TestCase):
    def test_duplicates_degenerate_faces_and_winding_repaired_without_source_mutation(self):
        mesh=trimesh.creation.box();faces=np.vstack([mesh.faces,mesh.faces[:1],[[0,0,0]]]);faces[2]=faces[2,::-1]
        source=trimesh.Trimesh(mesh.vertices.copy(),faces,process=False);before=source.faces.copy()
        result,report=repair_mesh(source)
        self.assertEqual(report['status'],'ready');self.assertTrue(report['after']['watertight'])
        self.assertAlmostEqual(result.volume,1)
        self.assertEqual(len(result.faces),12)
        np.testing.assert_array_equal(source.faces,before)

    def test_small_missing_triangle_is_filled_but_large_opening_is_not(self):
        mesh=trimesh.creation.box(extents=(100,20,20))
        for _ in range(3):
            v,f=trimesh.remesh.subdivide(mesh.vertices,mesh.faces);mesh=trimesh.Trimesh(v,f,process=False)
        index=int(np.flatnonzero(abs(mesh.face_normals[:,0])>.99)[0])
        keep=np.ones(len(mesh.faces),bool);keep[index]=False;mesh.update_faces(keep)
        result,report=repair_mesh(mesh)
        self.assertEqual(report['status'],'ready');self.assertAlmostEqual(result.volume,40000,places=6)
        self.assertEqual(sum(op.get('added_triangles',0) for op in report['operations']),1)
        box=trimesh.creation.box();box.update_faces(box.face_normals[:,2]<.99)
        _,open_report=repair_mesh(box)
        self.assertEqual(open_report['status'],'unresolved');self.assertFalse(open_report['usable_mesh'])
        self.assertFalse(any(op['operation']=='fill_small_boundary_loop' for op in open_report['operations']))

    def test_design_through_hole_and_separate_closed_parts_preserved(self):
        ring=trimesh.creation.annulus(r_min=1,r_max=2,height=3,sections=32)
        result,report=repair_mesh(ring)
        self.assertEqual(report['status'],'ready');self.assertFalse(report['changed'])
        self.assertEqual(result.euler_number,0)
        box=trimesh.creation.box();other=box.copy();other.apply_translation([3,0,0])
        _,parts=repair_mesh(trimesh.util.concatenate([box,other]))
        self.assertEqual(parts['after']['components'],2);self.assertEqual(parts['status'],'ready');self.assertFalse(parts['parts_merged'])

    def test_nested_closed_cavity_orientation_is_preserved(self):
        outer=trimesh.creation.box(extents=(4,4,4));inner=trimesh.creation.box(extents=(2,2,2));inner.invert()
        result,report=repair_mesh(trimesh.util.concatenate([outer,inner]))
        self.assertEqual(report['status'],'ready');self.assertFalse(report['changed'])
        self.assertEqual(sorted(report['closed_shell_nesting_depths']),[0,1])
        self.assertAlmostEqual(result.volume,56)
        from recovery.validation import source_health
        health=source_health(result)
        self.assertEqual(health['connected_components'],2)
        self.assertEqual(health['closed_orientable_genus'],0)
        self.assertEqual(health['expected_material_solids'],1)

    def test_small_open_sheet_removed_only_with_closed_parts_retained(self):
        box=trimesh.creation.box();sheet=trimesh.Trimesh([[0,0,2],[.01,0,2],[0,.01,2]],[[0,1,2]],process=False)
        result,report=repair_mesh(trimesh.util.concatenate([box,sheet]))
        self.assertEqual(report['status'],'ready');self.assertEqual(len(result.faces),12)
        self.assertEqual(report['operations'][-1]['operation'],'remove_small_open_components')

    def test_point_touch_nonmanifold_is_reported_without_moving_parts(self):
        box=trimesh.creation.box();other=box.copy();other.apply_translation([1,1,1])
        _,report=repair_mesh(trimesh.util.concatenate([box,other]))
        self.assertFalse(report['usable_mesh']);self.assertEqual(report['after']['nonmanifold_vertices'],1)
        self.assertEqual(report['after']['components'],2);self.assertFalse(report['tolerance_welding_used'])

    def test_actual_export_rechecked_and_original_file_immutable(self):
        mesh=trimesh.creation.box()
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);source=root/'imported.stl';source.write_bytes(mesh.export(file_type='stl'));before=source.read_bytes()
            report=repair_mesh_file(source,root/'repaired.stl',root/'repair.json')
            self.assertEqual(source.read_bytes(),before);self.assertTrue(report['source_immutable'])
            self.assertTrue(report['after']['watertight']);self.assertEqual(report['status'],'ready')


class WorkerImportTests(unittest.TestCase):
    def test_prepare_normalizes_obj_and_retains_original_preview_and_blob(self):
        from recovery.browser_worker import prepare_project
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);data=trimesh.creation.box().export(file_type='obj').encode();(root/'original.obj').write_bytes(data)
            info=prepare_project(root)
            self.assertEqual((root/'original.obj').read_bytes(),data)
            self.assertTrue((root/'source.stl').is_file());self.assertTrue((root/'source.display.json').is_file())
            self.assertTrue((root/'repair-report.json').is_file());self.assertEqual(info['import_format'],'obj')
            self.assertEqual(info['repair']['status'],'ready');self.assertEqual(info['health']['triangles'],12)


class CompoundValidationTests(unittest.TestCase):
    def test_disjoint_solids_and_nested_void_are_not_confused(self):
        from OCP.BRep import BRep_Builder
        from OCP.TopoDS import TopoDS_Compound
        from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
        from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut
        from OCP.gp import gp_Pnt
        from mesh2cad.brep import write_step
        from recovery.validation import validate
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);builder=BRep_Builder();compound=TopoDS_Compound();builder.MakeCompound(compound)
            first=BRepPrimAPI_MakeBox(1,1,1).Shape();second=BRepPrimAPI_MakeBox(gp_Pnt(3,0,0),1,1,1).Shape()
            builder.Add(compound,first);builder.Add(compound,second)
            a=trimesh.creation.box(bounds=[[0,0,0],[1,1,1]]);b=a.copy();b.apply_translation([3,0,0])
            source=root/'parts.stl';source.write_bytes(trimesh.util.concatenate([a,b]).export(file_type='stl'))
            step=root/'parts.step';self.assertTrue(write_step(compound,str(step)))
            report=validate(source,step,samples=100)
            self.assertTrue(report['acceptance']['valid_complete_solid']);self.assertTrue(report['acceptance']['source_topology_preserved'])
            outer=BRepPrimAPI_MakeBox(gp_Pnt(-2,-2,-2),4,4,4).Shape();inner=BRepPrimAPI_MakeBox(gp_Pnt(-1,-1,-1),2,2,2).Shape()
            cavity=BRepAlgoAPI_Cut(outer,inner).Shape();wrong=TopoDS_Compound();builder.MakeCompound(wrong);builder.Add(wrong,outer);builder.Add(wrong,inner)
            m=trimesh.creation.box(extents=(4,4,4));inside=trimesh.creation.box(extents=(2,2,2));inside.invert()
            source.write_bytes(trimesh.util.concatenate([m,inside]).export(file_type='stl'))
            self.assertTrue(write_step(cavity,str(root/'cavity.step')));correct=validate(source,root/'cavity.step',samples=100)
            self.assertTrue(correct['acceptance']['source_topology_preserved'])
            self.assertTrue(write_step(wrong,str(root/'wrong.step')));incorrect=validate(source,root/'wrong.step',samples=100)
            self.assertFalse(incorrect['acceptance']['source_topology_preserved'])


if __name__=='__main__':unittest.main()
