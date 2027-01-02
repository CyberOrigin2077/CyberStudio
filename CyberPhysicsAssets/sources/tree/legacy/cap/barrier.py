from solve import *
prev=np.load('track.npz')
X.data.copy_(tt(np.stack([prev['C'],prev['P']],axis=1)))
origin=X.detach().clone()
all_v=tt(verts.reshape(N,-1,3));opt=t.optim.LBFGS([X],max_iter=55,history_size=10,line_search_fn='strong_wolfe')
def weighted():
 c=X[:,0];a=nn(X[:,1]-c);v=X[:,1]-c
 r,y=dist(all_v,c,a)
 penetration=clamp(-t.maximum(t.maximum(r-rad(y),-9.7-y),y-184.))
 barrier=clamp(penetration-4.5)
 return .07*sq(penetration).sum()+.40*sq(barrier).sum()+.018*sq(sq(barrier)).sum()+1.50*sq(X-origin).sum()
def closure():
 opt.zero_grad();v=loss(0)+weighted();v.backward();return v
print(weighted().item());opt.step(closure)
print(weighted().item(),np.percentile(np.linalg.norm((X-origin).detach().numpy(),axis=-1),[50,95,100]))
save()

