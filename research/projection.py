#!/usr/bin/env python3
"""A three-dimensional test of a filtered, one-sided return.

No mesh, collision search or private data. The singular values come from
interior extrema of an odd Chebyshev polynomial. The projection is the
ordinary coordinate-wise positive part.
"""
import json
import math
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
from controls.scheduler import polynomial


def norm(a):
    return math.sqrt(dot(a,a))


def dot(x,y):
    return math.fsum(a*b for a,b in zip(x,y,strict=True))


def product(matrix,vector):
    return [dot(row,vector) for row in matrix]


def positive(value):
    return [max(x,0.) for x in value]


def subtract(a,b):
    return [x-y for x,y in zip(a,b,strict=True)]


def bound(degree):
    n=2*degree+1
    return 1/(n*math.cos(math.pi/(2*n)))


def witness():
    r=math.sqrt(.5)
    q=((r,-r,0.),(.5,.5,r),(-.5,-.5,r))
    # Singular directions 1 and 3 have the same negative residual sign.
    # Direction 2 is the positive anchor on the other two coordinates.
    d=[math.cos(j*math.pi/9)/math.cos(math.pi/18) for j in (1,3,2)]
    a=[[scale*t for scale,t in zip(d,row)] for row in q]
    at=list(zip(*a))
    u=[1.,1.2,3.]
    g=product(q,[-u[0],-u[1],u[2]])
    f=product(a,u)
    def h(x):
        return product(a,product(at,x))
    def residual(y):
        return subtract(f,h(y))
    def ratio(y):
        return norm(positive(residual(y)))/norm(u)
    y=polynomial(h,f,4)
    projected=positive(y)
    delivered=product(at,projected)
    energy=norm(subtract(u,delivered))**2 / dot(u,u)
    # Check the lower bound without relying on a norm of the residual.
    hg=h(g)
    lower=bound(4)+(-y[0])*(-hg[0])/dot(u,u)
    if not (min(f)>0 and min(g)>0 and y[0]<0 and min(y[1:])>0 and hg[0]<0
            and max(d)<1 and abs(norm(g)-norm(u))<1e-12
            and norm(subtract(residual(y),[x*bound(4) for x in g]))<1e-12
            and ratio(projected)>=lower-1e-12 and lower>bound(3)):
        raise ArithmeticError('counterexample check failed')
    return dict(singular_values=d, incident=u, observed=f, dual=g, unclipped=y,
                dual_after_operator=hg, proof_lower_bound=lower, energy_ratio=energy,
                rows=[dict(degree=m,unclipped_limit=bound(m),
                           projected_ratio=ratio(positive(polynomial(h,f,m)))) for m in range(1,5)])


def cubic():
    # Four coordinates. The first row observes a small positive approach
    # and receives a large negative unprojected impulse.
    q=[(.8,.36,.48,0.)]
    p=(-.6,.48,.64)
    b=(0.,-.8,.6)
    for s,t in [(math.sqrt(2/3),0.),(-math.sqrt(1/6),math.sqrt(.5)),(-math.sqrt(1/6),-math.sqrt(.5))]:
        q.append(tuple(s*p[i]+t*b[i] for i in range(3))+(math.sqrt(1/3),))
    d=[math.cos(j*math.pi/7)/math.cos(math.pi/14) for j in (1,2,3,1)]
    a=[[s*x for s,x in zip(row,d)] for row in q]
    at=list(zip(*a))
    u=(.8,-2.7,.38,5.)
    f=product(a,u)
    def h(x):
        return product(a,product(at,x))
    y=polynomial(h,f,3)
    rate=norm(positive(subtract(f,h(positive(y)))))/norm(u)
    if not (min(f)>0 and y[0]<0 and min(y[1:])>0 and rate>.155 and bound(3)<.147):
        raise ArithmeticError("cubic example lost its margin")
    return dict(singular_values=d,incident=u,observed=f,unclipped=y,projected_ratio=rate,
                unclipped_limit=bound(3))


if __name__=='__main__':
    print(json.dumps(dict(cubic=cubic(),quartic=witness()),indent=2))
