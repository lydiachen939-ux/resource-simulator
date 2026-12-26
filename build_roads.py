"""Build the offline Waterloo road layer from Geofabrik Ontario, using osmium 4.4."""
import gzip
import json
import re


SPEED = dict(motorway=100,trunk=80,primary=60,secondary=50,tertiary=50,
             unclassified=50,residential=40,living_street=20)
SPEED.update({c+"_link":40 for c in list(SPEED)[:5]})


def extract():
    import osmium as osm
    import osmium.osm
    import osmium.filter
    src = osm.FileProcessor("ontario.osm.pbf",osm.osm.NODE | osm.osm.WAY)
    stamp=src.header.get("osmosis_replication_timestamp")
    roads=(src.with_locations("sparse_mem_array")
           .with_filter(osm.filter.EntityFilter(osm.osm.WAY))
           .with_filter(osm.filter.TagFilter(*[("highway",k) for k in SPEED])))
    with gzip.open("roads.jsonl.gz","wt",encoding="utf8",compresslevel=3) as out:
        print(json.dumps(dict(timestamp=stamp)),file=out)
        for w in roads:
            if not isinstance(w,osm.osm.Way) or not len(w.nodes):
                continue
            n=w.nodes[0]
            if not n.location.valid() or not (43.19<n.lat<43.71 and -80.91<n.lon<-80.11):
                continue
            tags=dict(w.tags)
            access=next((tags[k] for k in ("motorcar","motor_vehicle","vehicle","access") if k in tags),"yes")
            if access in ("no","private","agricultural","forestry","customers") or tags.get("area")=="yes":
                continue
            kind=tags["highway"]
            one=tags.get("oneway","yes" if tags.get("junction")=="roundabout" or kind=="motorway" else "no")
            speeds=[]
            for direction in ("forward","backward"):
                limit=tags.get("maxspeed:"+direction,tags.get("maxspeed",""))
                m=re.fullmatch(r"(\d+)(?: km/h| mph)?",limit)
                speed=int(m[1])*(1.609 if "mph" in limit else 1) if m else SPEED[kind]
                speeds.append(max(5,min(110,speed)))
            nodes=[(p.ref,round(p.lon,6),round(p.lat,6)) for p in w.nodes if p.location.valid()]
            print(json.dumps([w.id,tags.get("name",tags.get("ref",kind)),kind,one,speeds,nodes],
                             separators=(",",":")),file=out)


if __name__=="__main__":
    extract()
