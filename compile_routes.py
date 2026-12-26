"""Compile directional OSM paths for the shared-capacity planning network."""
from collections import defaultdict
from math import hypot
import gzip
import json

from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import dijkstra

# Approximate representative points (longitude, latitude), snapped below.
ANCHORS = {
    "Waterloo":(-80.522,43.464), "Kitchener":(-80.493,43.451),
    "Cambridge":(-80.313,43.36), "Woolwich":(-80.558,43.6),
    "Wellesley":(-80.766,43.478), "Wilmot":(-80.669,43.403),
    "North Dumfries":(-80.449,43.286), "Central depot":(-80.429,43.411),
    "North depot":(-80.547,43.504), "South depot":(-80.354,43.384),
}


def distance(a,b):
    return hypot(80.85*(a[0]-b[0]),111.12*(a[1]-b[1]))


def compile_routes():
    from waterloo import LINKS
    coords={}
    edges={}
    candidates=set()
    degree=defaultdict(int)
    with gzip.open("roads.jsonl.gz","rt",encoding="utf8") as src:
        meta=json.loads(next(src))
        for wid,name,kind,one,speeds,nodes in map(json.loads,src):
            for n,x,y in nodes:
                coords[n]=(x,y)
                if kind in ("secondary","tertiary","primary","residential","unclassified") and one in ("no","0","false"):
                    candidates.add(n)
            for a,b in zip(nodes,nodes[1:]):
                u,v=a[0],b[0]
                km=distance(coords[u],coords[v])
                if not km or u==v:
                    continue
                degree[u]+=1
                degree[v]+=1
                for i,(start,end) in enumerate(((u,v),(v,u))):
                    if (i==0 and one=="-1") or (i==1 and one in ("yes","1","true")):
                        continue
                    speed=speeds[i]
                    seconds=3600*km/(speed*(.91 if speed>=80 else .79))
                    if (start,end) not in edges or seconds<edges[start,end][0]:
                        edges[start,end]=(seconds,km,name,kind,wid)
    idx={n:i for i,n in enumerate(coords)}
    ids=list(coords)
    sites={s:min(candidates,key=lambda n:distance(coords[n],p)) for s,p in ANCHORS.items()}
    points={s:coords[n] for s,n in sites.items()}
    for s,p in points.items():
        print(s,p,round(distance(p,ANCHORS[s]),2))
        assert distance(p,ANCHORS[s])<1
    meta.update(nodes=len(coords),arcs=len(edges))
    print(meta,flush=True)
    for peak in (False,True):
        costs={}
        for key,(sec,km,name,kind,wid) in edges.items():
            urban=kind not in ("motorway","trunk") and km/sec*3600<65
            delay=6 if urban and degree[key[1]]>=3 else 0
            costs[key]=(sec+delay)*((1.32 if urban else 1.12) if peak else 1)
        rows,cols=zip(*((idx[u],idx[v]) for u,v in edges))
        mat=csr_matrix((list(costs.values()),(rows,cols)),shape=(len(ids),)*2)
        times,prev=dijkstra(mat,indices=[idx[n] for n in sites.values()],return_predecessors=True)
        routes={}
        for a,b in LINKS:
            for start,end in ((a,b),(b,a)):
                row=list(sites).index(start)
                j=idx[sites[end]]
                path=[ids[j]]
                while j!=idx[sites[start]]:
                    j=prev[row,j]
                    if j<0:
                        raise ValueError((start,end))
                    path.append(ids[j])
                path.reverse()
                steps=[]
                points_timed=[(*coords[path[0]],0)]
                total=seconds=0
                for u,v in zip(path,path[1:]):
                    _,km,name,kind,wid=edges[u,v]
                    seconds+=costs[u,v]
                    total+=km
                    points_timed.append((*coords[v],round(seconds,4)))
                    if not steps or steps[-1][0]!=name:
                        steps.append([name,0,0])
                    steps[-1][1]+=km
                    steps[-1][2]+=costs[u,v]
                routes.setdefault(start,{})[end]=dict(km=round(total,3),seconds=round(seconds,3),
                    points=points_timed,steps=[[n,round(k,3),round(t,1)] for n,k,t in steps])
        with gzip.open("peak.json.gz" if peak else "normal.json.gz","wt",encoding="utf8") as out:
            json.dump(dict(meta=meta,sites=points,routes=routes),out,separators=(",",":"))


if __name__=="__main__":
    compile_routes()
