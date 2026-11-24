"""Refine contact trajectories jointly in time on the output sampling grid."""
import numpy as np
from scipy import sparse
from scipy.sparse.linalg import lsmr
from scipy.optimize import lsq_linear


def collision_rows(skin, pose, keyboard, keys, angles, scale):
    # Re-sample the deformed surface each iteration. Linearize the deepest point per key.
    points=skin.vertices(pose)[::4]
    near=np.flatnonzero(points[:,1]<.02)
    if not len(near):
        return [], []
    inside=points[near]
    nearby=keyboard.near(inside[:,0].min()-.01,inside[:,0].max()+.01)
    frames=keyboard.frames(nearby,np.array([angles[keys[k]] if k in keys else 0. for k in nearby]))
    distances=keyboard.signed_distance(inside,np.zeros(len(inside)),nearby,None,frames=frames)
    worst=distances.argmin(axis=0)
    depth=-distances[worst,np.arange(len(nearby))]
    active=np.flatnonzero(depth>.0007)
    if not len(active):
        return [], []
    ids=near[worst[active]]*4
    world=points[ids//4]
    rotations,origins=frames
    normal=keyboard.sd_grad(world,nearby[active],rotations[active],origins[active])
    transforms=skin.hand.bone_world(pose)
    # Use all skin weights for the positional derivative; freeze the small corrective morph delta.
    bind=skin.pos[ids].copy()
    for w,t in zip(skin.weights(pose),skin.targets):
        bind+=w*t[4][ids]
    local=np.einsum('kij,pj->pki',skin.ibm,np.c_[bind,np.ones(len(bind))])
    local*=skin.W[ids,:,None]
    row=np.empty((len(ids),len(pose)))
    for j in range(len(pose)):
        offset=pose.copy()
        offset[j]+=.0001
        derivative=(skin.hand.bone_world(offset)-transforms)[:,:3,:]/.0001
        row[:,j]=np.einsum('pi,kij,pkj->p',normal,derivative,local)*scale[j]
    return row/.001,(depth[active]-.0007)/.001


def refine(hs, motion, targets, dt, collision=None, bounded=False, ease=False, guided=False):
    count, width = motion.shape
    scale = np.r_[np.full(3, .008), np.full(width-3, .12)]
    limit=np.ones(width)
    if guided:
        limit[:3]=.0012/scale[:3]
    eye = sparse.eye(count, format='csr')
    first = (eye[1:] - eye[:-1])/(120*dt)
    second = (first[1:] - first[:-1])/(120*dt)
    regularizer = sparse.kron(sparse.vstack((.34*eye, .85*first, 2.0*second)),
                              sparse.eye(width), format='csr')
    if ease:
        acceleration=sparse.kron(2.8*second,sparse.eye(width),format='csr')
    entries=[[] for _ in range(count)]
    for (i,f),(weight,target,vertex,_) in targets.items():
        if weight>0:
            entries[i].append((f,hs.tips[f][vertex],target,weight))
    if collision:
        from metrics import Skin
        skin=Skin(hs.h)
        keyboard,columns,angles=collision
        keys={int(key[3:])-21:i for key,i in columns.items()}
    original=motion.copy()
    for _ in range(3):
        blocks=[]
        residual=[]
        for i,contacts in enumerate(entries):
            rows,clearance=(collision_rows(skin,motion[i],keyboard,keys,angles[i],scale)
                            if collision and i%2==0 else ([],[]))
            if not contacts:
                blocks.append(sparse.csr_matrix(rows) if len(rows) else sparse.csr_matrix((0,width)))
                residual.extend(clearance)
                continue
            def points(pose):
                fk=hs.h.fk(pose)
                return np.array([fk['p'][f,2]+fk['R'][f,2]@pad for f,pad,_,_ in contacts])
            pose=motion[i]
            baseline=points(pose)
            weights=np.array([c[3] for c in contacts])[:,None]/.002
            residual.extend(((np.array([c[2] for c in contacts])-baseline)*weights).ravel())
            jac=np.zeros((baseline.size,width))
            jac[:,:3]=np.tile(np.eye(3),(len(contacts),1))*weights.repeat(3,axis=0)*scale[:3]
            active=set(range(3,8))
            for f,_,_,_ in contacts:
                active.update([8+f,*range(13+3*f,16+3*f)])
                if f==0: active.add(28)
            for j in active:
                trial=pose.copy()
                trial[j]+=.0001
                jac[:,j]=((points(trial)-baseline)*weights*scale[j]/.0001).ravel()
            blocks.append(sparse.csr_matrix(np.vstack((jac,rows)) if len(rows) else jac))
            residual.extend(clearance)
        correction=((motion-original)/scale).ravel()
        system=sparse.vstack((sparse.block_diag(blocks,format='csr'),regularizer),format='csr')
        rhs=np.r_[residual,-regularizer@correction]
        if ease:
            # Penalize acceleration of the final hand, including jitter already in the P2 path.
            rhs=np.r_[rhs,-acceleration@(motion/scale).ravel()]
            system=sparse.vstack((system,acceleration),format='csr')
        if bounded:
            lower=np.maximum(-limit-correction.reshape(count,width),(hs.lo-motion)/scale)
            upper=np.minimum(limit-correction.reshape(count,width),(hs.hi-motion)/scale)
            step=lsq_linear(system,rhs,bounds=(lower.ravel()-1e-10,upper.ravel()+1e-10),
                            max_iter=12,lsmr_maxiter=80,tol=1e-4).x
        else:
            step=lsmr(system,rhs,maxiter=80,atol=1e-5,btol=1e-5)[0]
        offset=np.clip(correction.reshape(count,width)+step.reshape(count,width),-limit,limit)
        motion=np.clip(original+scale*offset,hs.lo,hs.hi)
    assert np.isfinite(motion).all()
    return motion
