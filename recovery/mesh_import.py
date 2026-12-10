"""Bounded local STL/OBJ/3MF geometry import; uploaded bytes stay immutable."""
from pathlib import Path, PurePosixPath
import hashlib, io, json, zipfile
import numpy as np
import trimesh
from .source_units import UNIT_SCALE, validate_source_unit

FORMATS = {'.stl', '.obj', '.3mf'}
MAX_BYTES = 50 * 1024 * 1024
MAX_TRIANGLES = 2000000


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _check_3mf(data):
    """Preflight before Trimesh's eager ZIP/scene loader allocates geometry."""
    from lxml import etree
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as exc:
        raise ValueError('3MF must be a valid ZIP package') from exc
    with archive:
        entries = archive.infolist()
        if len(entries) > 512:
            raise ValueError('3MF has too many package entries')
        total = 0; names = set(); models = {}
        parser = etree.XMLParser(resolve_entities=False, no_network=True, huge_tree=False)
        for item in entries:
            name = item.filename.replace('\\', '/')
            path = PurePosixPath(name)
            if name.startswith('/') or ':' in name or '..' in path.parts or '\\' in item.filename:
                raise ValueError('3MF contains an unsafe package path')
            if name.lower() in names:
                raise ValueError('3MF contains duplicate package paths')
            names.add(name.lower()); total += item.file_size
            if item.flag_bits & 1 or item.file_size > 100*1024*1024 or total > 200*1024*1024:
                raise ValueError('3MF exceeds the expanded package size limit')
            if item.file_size > 1024*1024 and item.file_size / max(item.compress_size, 1) > 200:
                raise ValueError('3MF compression ratio exceeds the safe limit')
            if name.lower().endswith(('.model', '.rels')):
                payload = archive.read(item)
                if b'<!doctype' in payload.lower() or b'<!entity' in payload.lower():
                    raise ValueError('3MF XML entities and document types are not supported')
                try: root = etree.fromstring(payload, parser)
                except etree.XMLSyntaxError as exc: raise ValueError('Invalid 3MF XML') from exc
                for element in root.iter():
                    for key, value in element.attrib.items():
                        local = key.rsplit('}', 1)[-1].lower()
                        if local == 'targetmode' and value.lower() == 'external':
                            raise ValueError('External 3MF resources are not supported')
                        if local in ('path', 'target') and (':' in value or value.startswith('//') or '..' in PurePosixPath(value).parts):
                            raise ValueError('External or traversing 3MF references are not supported')
                if name.lower().endswith('.model'): models[name.lower()] = root
        if '3d/3dmodel.model' not in models:
            raise ValueError('3MF is missing its main geometry model')
        main = models['3d/3dmodel.model']
        unit = main.attrib.get('unit', 'millimeter').lower()
        if unit not in UNIT_SCALE: raise ValueError('Unsupported 3MF unit: '+unit)
        # IDs are scoped to a model part, not to the ZIP package. Trimesh's
        # generic 3MF scene reader concatenates cross-file meshes by path and
        # cannot distinguish multiple referenced objects in that same part.
        objects = {}; units = {}; stored_faces = stored_vertices = 0
        for model_path, root in models.items():
            model_unit = root.attrib.get('unit', 'millimeter').lower()
            if model_unit not in UNIT_SCALE: raise ValueError('Unsupported 3MF unit: '+model_unit)
            units[model_path] = model_unit
            for obj in root.findall('./{*}resources/{*}object'):
                key = (model_path, obj.attrib.get('id'))
                if not key[1] or key in objects: raise ValueError('3MF object IDs must be unique within each model')
                objects[key] = obj
            stored_faces += sum(1 for _ in root.iterfind('.//{*}triangle'))
            stored_vertices += sum(1 for _ in root.iterfind('.//{*}vertex'))
        if stored_faces > MAX_TRIANGLES: raise ValueError(f'3MF package exceeds {MAX_TRIANGLES:,} stored triangles')
        if stored_vertices > 3*MAX_TRIANGLES: raise ValueError('3MF package exceeds the stored vertex limit')
        main_path = '3d/3dmodel.model'
        def reference(element, owner):
            path = next((v for k,v in element.attrib.items() if k.rsplit('}',1)[-1]=='path'), None)
            if path is not None:
                if owner != main_path: raise ValueError('Cross-file components are only supported in the root 3MF model')
                if not path or '\\' in path: raise ValueError('Unsafe internal 3MF reference')
                target_path = path.lstrip('/').lower()
                if target_path not in models: raise ValueError('3MF references a missing internal model')
            else: target_path = owner
            key = (target_path, element.attrib.get('objectid'))
            if key not in objects: raise ValueError('3MF references an undefined object')
            return key
        from trimesh.exchange.threemf import _attrib_to_transform
        def transform(element):
            try: matrix = _attrib_to_transform(element.attrib)
            except (ValueError, TypeError) as exc: raise ValueError('Invalid 3MF instance transform') from exc
            if not np.isfinite(matrix).all() or abs(np.linalg.det(matrix[:3,:3])) < 1e-15:
                raise ValueError('3MF contains a non-finite or singular instance transform')
            return matrix
        children = {}; face_counts = {}
        for key, obj in objects.items():
            meshes = obj.findall('./{*}mesh'); components = obj.findall('./{*}components/{*}component')
            if len(meshes)>1 or (meshes and components): raise ValueError('3MF object must contain a mesh or components')
            face_counts[key] = sum(1 for _ in obj.iterfind('./{*}mesh/{*}triangles/{*}triangle'))
            if not components and not face_counts[key]: raise ValueError('3MF object has no mesh triangles or components')
            children[key] = [(reference(c,key[0]), transform(c)) for c in components]
        visiting = set(); cache = {}
        def count(key, depth=0):
            if depth > 64 or key in visiting: raise ValueError('3MF component graph is cyclic or too deep')
            if key in cache: return cache[key]
            visiting.add(key); faces = face_counts[key]; instances = int(faces>0); height = 0
            for child, _ in children[key]:
                child_faces, child_instances, child_height = count(child, depth+1)
                faces += child_faces; instances += child_instances; height = max(height,child_height+1)
                if height>64: raise ValueError('3MF component graph is too deep')
                if faces>MAX_TRIANGLES or instances>1000: raise ValueError('3MF expanded geometry exceeds the triangle or instance limit')
            visiting.remove(key); cache[key] = (faces, instances, height)
            return cache[key]
        # Validate even unused resources so cycles and malformed references are
        # never hidden by an otherwise valid build section.
        for key in objects: count(key)
        build = main.findall('./{*}build/{*}item')
        if not build or len(build)>1000: raise ValueError('3MF must contain 1–1,000 build instances')
        roots = [(reference(item,main_path), transform(item)) for item in build]
        expanded = [count(key) for key, _ in roots]
        if sum(x[0] for x in expanded)>MAX_TRIANGLES or sum(x[1] for x in expanded)>1000:
            raise ValueError('3MF expanded geometry exceeds the triangle or instance limit')
        return unit, objects, units, children, roots


def _load_3mf(data):
    """Resolve the bounded Production object graph using Trimesh mesh decoding."""
    unit, objects, units, children, roots = _check_3mf(data)
    from trimesh.exchange.threemf import _read_mesh
    decoded = {}; instances = []
    def walk(key, matrix):
        obj = objects[key]
        element = obj.find('./{*}mesh')
        if element is not None and len(element.findall('./{*}triangles/{*}triangle')):
            if key not in decoded:
                try:
                    vertices, faces = _read_mesh(element)
                    if len(vertices)!=len(element.findall('./{*}vertices/{*}vertex')) or len(faces)!=len(element.findall('./{*}triangles/{*}triangle')):
                        raise ValueError('Invalid numeric mesh data')
                    if not np.isfinite(vertices).all() or not len(vertices) or faces.min()<0 or faces.max()>=len(vertices):
                        raise ValueError('Non-finite coordinates or invalid triangle indices')
                    decoded[key] = trimesh.Trimesh(vertices=vertices, faces=faces, process=False)
                except Exception as exc: raise ValueError('Invalid 3MF triangle mesh: '+str(exc)) from exc
            instances.append((matrix, decoded[key], {'source_model':key[0], 'object_id':key[1],
                              'object_type':obj.attrib.get('type','model'), 'name':obj.attrib.get('name',key[0]+'#'+key[1]),
                              'source_units':units[key[0]]}))
        for child, local in children[key]:
            scale = np.eye(4); scale[:3,:3] *= UNIT_SCALE[units[child[0]]]/UNIT_SCALE[units[key[0]]]
            walk(child, matrix @ local @ scale)
    for key, matrix in roots:
        scale = np.eye(4); scale[:3,:3] *= UNIT_SCALE[units[key[0]]]/UNIT_SCALE[unit]
        walk(key, matrix @ scale)
    return unit, instances



def import_mesh(data, filename, *, source_unit=None):
    """Return a geometry-only mesh and its import ledger, without file I/O."""
    extension = Path(filename).suffix.lower()
    if extension not in FORMATS: raise ValueError('Choose an STL, OBJ or 3MF file')
    validate_source_unit(extension, source_unit)
    if not data or len(data)>MAX_BYTES: raise ValueError('Mesh upload must be nonempty and at most 50 MB')
    unit = source_unit
    try:
        if extension=='.3mf':
            unit, instances = _load_3mf(data)
        else:
            scene = trimesh.load_scene(io.BytesIO(data), file_type=extension[1:], process=False,
                                       resolver={}, allow_remote=False, skip_materials=True,
                                       split_objects=True, split_groups=True, maintain_order=True)
            instances = [(scene.graph[node][0], scene.geometry[scene.graph[node][1]], {'name':str(node)[:180]})
                         for node in scene.graph.nodes_geometry]
    except Exception as exc:
        raise ValueError('Could not read '+extension[1:].upper()+' geometry: '+str(exc)) from exc
    interpreted_unit = unit or 'millimeter'
    scale = UNIT_SCALE[interpreted_unit]
    if extension == '.3mf':
        unit_authority = '3MF model metadata'
    elif source_unit is not None:
        unit_authority = 'user selection'
    else:
        unit_authority = 'assumed mm; this format has no authoritative unit metadata'
    pieces = []; parts = []; offset = 0
    for matrix, mesh, metadata in instances:
        if not isinstance(mesh, trimesh.Trimesh) or not len(mesh.faces): continue
        mesh = mesh.copy(); matrix = np.asarray(matrix, dtype=float)
        if matrix.shape!=(4,4) or not np.isfinite(matrix).all(): raise ValueError('Mesh contains a non-finite instance transform')
        mesh.apply_transform(matrix)
        if scale!=1: mesh.apply_scale(scale)
        vertices = np.asarray(mesh.vertices); faces = np.asarray(mesh.faces)
        if not np.isfinite(vertices).all() or not np.isfinite(faces).all(): raise ValueError('Mesh contains non-finite coordinates')
        if faces.ndim!=2 or faces.shape[1]!=3 or faces.min()<0 or faces.max()>=len(vertices): raise ValueError('Mesh has invalid triangle indices')
        offset += len(faces)
        if offset>MAX_TRIANGLES: raise ValueError(f'Expanded mesh exceeds {MAX_TRIANGLES:,} triangles')
        parts.append({**metadata, 'triangles':len(faces), 'first_triangle':offset-len(faces),
                      'transform':matrix.tolist(), 'unit_scale_to_mm':scale, 'bbox_mm':mesh.bounds.tolist()})
        pieces.append(mesh)
    if not pieces: raise ValueError('The file contains no triangle mesh geometry')
    combined = trimesh.util.concatenate(pieces)
    # STL is the existing local conversion boundary. Explicitly report its
    # float32 quantization rather than pretending normalization is exact CAD.
    quantized = np.asarray(combined.vertices, dtype=np.float32)
    if not np.isfinite(quantized).all(): raise ValueError('Coordinates exceed the STL working representation range')
    loss = float(np.linalg.norm(quantized.astype(float)-combined.vertices,axis=1).max())
    return combined, {'format':extension[1:], 'original_sha256':hashlib.sha256(data).hexdigest(),
                      'original_bytes':len(data), 'triangles':len(combined.faces), 'instances':parts,
                      'source_units':unit or 'unspecified', 'working_units':'mm',
                      'interpreted_source_unit':interpreted_unit, 'unit_scale_to_mm':scale,
                      'unit_authority':unit_authority,
                      'stl_quantization_max_mm':loss, 'external_resources_loaded':False,
                      'materials_ignored':True, 'slicer_roles_interpreted':False, 'geometry_only':True}


def prepare_import(original_path, normalized_stl_path, report_path, *, source_unit=None):
    original_path, normalized_stl_path, report_path = map(Path,(original_path,normalized_stl_path,report_path))
    if original_path.resolve()==normalized_stl_path.resolve(): raise ValueError('Original source cannot be overwritten')
    data = original_path.read_bytes()
    mesh, report = import_mesh(data, original_path.name, source_unit=source_unit)
    if original_path.suffix.lower()=='.stl' and report['unit_scale_to_mm']==1.:
        normalized_stl_path.write_bytes(data)
        report['stl_quantization_max_mm']=0.0  # No reserialization, including ASCII STL.
    else: normalized_stl_path.write_bytes(trimesh.exchange.stl.export_stl(mesh))
    report.update(normalized_sha256=digest(normalized_stl_path), normalized_bytes=normalized_stl_path.stat().st_size,
                  original_immutable=digest(original_path)==report['original_sha256'])
    if not report['original_immutable']: raise RuntimeError('Original source changed during import')
    report_path.write_text(json.dumps(report,indent=2),encoding='utf-8')
    return report
