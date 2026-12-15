"""Raw-triangle neighborhood learning; predictions are inspectable hypotheses."""
from pathlib import Path
import hashlib,json
import numpy as np

FEATURE_NAMES=['angle_low','angle_mid','angle_high','angle_low_squared','angle_mid_squared','angle_high_squared',
               'neighbor_low','neighbor_mid','neighbor_high','aspect','log_relative_area']
CHECKPOINT=Path(__file__).with_name('models')/'mesh_patch_v1.json'


def mesh_features(mesh):
    if not len(mesh.faces) or not np.isfinite(mesh.vertices).all():raise ValueError('Finite nonempty mesh required')
    adjacent=mesh.face_adjacency;angles=mesh.face_adjacency_angles
    slots=np.zeros((len(mesh.faces),3));counts=np.zeros(len(mesh.faces),int)
    for pair,angle in zip(adjacent,angles):
        for face in pair:
            slot=counts[face]
            if slot<3:slots[face,slot]=angle
            counts[face]+=1
    slots.sort(axis=1)
    neighbor=np.zeros_like(slots);degree=np.zeros(len(slots))
    for a,b in adjacent:
        neighbor[a]+=slots[b];neighbor[b]+=slots[a];degree[a]+=1;degree[b]+=1
    neighbor/=np.maximum(degree,1)[:,None]
    edges=np.linalg.norm(mesh.triangles-np.roll(mesh.triangles,1,axis=1),axis=2)
    aspect=edges.max(axis=1)/np.maximum(edges.min(axis=1),1e-12)
    logarea=np.log(np.maximum(mesh.area_faces/max(mesh.area,1e-30),1e-15))
    return np.c_[slots,slots**2,neighbor,np.minimum(aspect,100),logarea]


def baseline_predict(features,threshold=.4):
    # Fixed geometric hypothesis: a small nonzero change across adjacent facets
    # supports a smooth curved patch; sharp changes alone do not.
    angles=features[:,:3]
    return np.any((angles>1e-5)&(angles<threshold),axis=1).astype(int)


def load_model(path=CHECKPOINT):
    from .learning_numpy import GeneralTrainedModel
    path=Path(path)
    if path.stat().st_size>1024*1024:raise ValueError('Mesh checkpoint exceeds 1MiB bound')
    payload=json.loads(path.read_text())
    if payload.get('schema_version')!=1:raise ValueError('Unsupported mesh checkpoint schema')
    if payload.get('feature_names')!=FEATURE_NAMES:raise ValueError('Incompatible mesh model features')
    model=GeneralTrainedModel(**{key:np.asarray(payload['parameters'][key],float) for key in ('mean','std','w1','b1','w2','b2')})
    hidden=model.w1.shape[1] if model.w1.ndim==2 else 0
    expected={'mean':(1,len(FEATURE_NAMES)),'std':(1,len(FEATURE_NAMES)),'w1':(len(FEATURE_NAMES),hidden),'b1':(1,hidden),'w2':(hidden,2),'b2':(1,2)}
    if not 1<=hidden<=64:raise ValueError('Invalid mesh checkpoint hidden width')
    for key,shape in expected.items():
        array=getattr(model,key)
        if array.shape!=shape or not np.isfinite(array).all():raise ValueError('Invalid mesh checkpoint tensor '+key)
    if np.any(model.std<=0):raise ValueError('Invalid mesh checkpoint scale')
    if not np.isfinite(payload.get('baseline_threshold',float('nan'))):raise ValueError('Invalid baseline threshold')
    return model,payload


def mesh_advice(mesh,checkpoint=CHECKPOINT):
    if not Path(checkpoint).is_file():return {'status':'not_trained','authority':'advisory only'}
    if len(mesh.faces)>100000:return {'status':'resource_abstention','reason':'Advisory capped at 100000 triangles','authority':'advisory only'}
    model,payload=load_model(checkpoint);features=mesh_features(mesh)
    batches=[model.predict_with_confidence(features[start:start+4096]) for start in range(0,len(features),4096)]
    prediction=np.concatenate([batch[0] for batch in batches]);confidence=np.concatenate([batch[1] for batch in batches])
    area=np.asarray(mesh.area_faces)
    return {'status':'experimental_mesh_patch_model','task':'plane_vs_curved_triangle_neighborhood',
        'model_id':payload['model_id'],'checkpoint_sha256':hashlib.sha256(Path(checkpoint).read_bytes()).hexdigest(),
        'promoted_to_geometry_policy':False,'authority':'advisory only; predictions never authorize construction or acceptance',
        'predicted_curved_triangle_fraction':float(np.mean(prediction==1)),
        'predicted_curved_area_fraction':float(area[prediction==1].sum()/max(mesh.area,1e-30)),
        'confidence_mean':float(confidence.mean()),'low_confidence_triangle_fraction':float(np.mean(confidence<.8)),
        'geometric_baseline_curved_triangle_fraction':float(baseline_predict(features,payload['baseline_threshold']).mean()),
        'held_out_metrics':payload['held_out_metrics'],'limitation':'Synthetic family transfer only; STL labels and intended smooth surfaces are hypotheses'}
