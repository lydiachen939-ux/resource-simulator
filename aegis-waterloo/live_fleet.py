"""Stateful SimPy execution of rolling multi-stop decisions."""
from concurrent.futures import ThreadPoolExecutor
from copy import copy, deepcopy
from collections import Counter, defaultdict
from random import Random
from typing import Any
from statistics import mean

import networkx as nx
import simpy
from ortools.linear_solver import pywraplp

from engine import ITEMS
import meeting_control
import membership
from fleet_optimizer import alternatives, optimize
from multistage import build
from simulation import PERIOD, detour
from routing import shortest, revise
from stochastic_fleet import inventory, requests, sample


def mass(cargo):
    return sum(ITEMS[r][0]*q for r,q in cargo.items())


class LiveFleet:
    def __init__(self, graph, seed, hours=24, fleet=1, payload=600, stops=2,
                 lookahead=2, closure=5, refill=25, seconds=2, background=False, reserve=False, autonomous=False, handling_rate=100):
        self.graph = graph.copy()
        self.env = simpy.Environment()
        self.seed, self.end = seed, hours*60
        self.payload, self.stops, self.lookahead = payload, stops, lookahead
        self.closure, self.refill, self.seconds = closure, refill, seconds
        self.initial = inventory(graph)
        self.stock = self.initial.copy()
        self.base = requests(graph)
        self.demand = self.base.copy()
        self.delivered, self.transit = Counter(), Counter()
        self.weather, self.arrivals = Random(seed+10001), Random(seed+20002)
        self.history = {k:[self.observe(k) for _ in range(3)] for k in self.base}
        self.home = {f"{h}-{i+1}":h for h,d in graph.nodes(data=True)
                     if "stock" in d for i in range(fleet)}
        self.idle = self.home.copy()
        self.vehicles: dict[str,dict[str,Any]] = {v:dict(status="Idle",node=h,kg=0,stops=[]) for v,h in self.home.items()}
        self.events, self.decisions, self.manifest = [],[],[]
        self.cost = 0.
        self.road_update = self.env.event()
        self.started = False
        self.reserve = {v for v in self.home if reserve and fleet>1 and v.endswith(f"-{fleet}")}
        self.executor = ThreadPoolExecutor(max_workers=1) if background else None
        self.routes = {}
        self.repairs = ThreadPoolExecutor(max_workers=2) if background else None
        self.job = None
        self.handoffs = {}
        self.revision = 0
        self.autonomous = autonomous
        self.active = {}
        self.changes: dict[str,dict[str,Any]] = {}
        self.transferred = set()
        self.transfers, self.reviews = [],[]
        if not isinstance(handling_rate,int) or handling_rate<1:
            raise ValueError("Handling rate must be a positive integer")
        self.handling_rate=handling_rate
        self.coordinator_running=False
        self.coordination=[]
        self.meetings = []
        self.pending = {}
        self.updates = {}
        self.update_history = []
        self.patience = 90
        self.cooldown = {}
        self.review_requested = False
        self.fleet_job = None

    @property
    def now(self):
        return self.env.now

    def observe(self,k):
        return round(self.base[k]*self.arrivals.uniform(.06,.18))

    def log(self,event,vehicle="",location="",units=0,kg=0):
        self.events.append(dict(minute=self.now,event=event,vehicle=vehicle,
                                location=location,units=units,kg=kg))

    def scenarios(self,depth):
        # Separate forecast draws from the random streams driving actual events.
        root = self.graph.copy()
        pending = self.demand-self.delivered-self.transit
        for n,d in root.nodes(data=True):
            if "stock" not in d and "demand" not in d:
                continue
            ledger = self.stock if "stock" in d else pending
            d["stock" if "stock" in d else "demand"] = {r:ledger[n,r] for r in ITEMS}
        states = {"R":root}
        forecast = {k:round(mean(h[-3:])) for k,h in self.history.items()}
        for level in range(1,depth):
            for parent in list(states):
                if len(parent)!=level:
                    continue
                g = states[parent]
                seed = self.seed+self.now*101+int("1"+parent[1:],2)
                for i,(future,extra) in enumerate(sample(g,seed,forecast,self.closure,2,6)):
                    for t,d in future.nodes(data=True):
                        if "demand" in d:
                            d["demand"] = {r:q+extra[t,r] for r,q in d["demand"].items()}
                    states[parent+str(i)] = future
        return states

    def refill_amounts(self):
        return Counter({k:round(q*self.refill/100) for k,q in self.initial.items()})

    def plan(self):
        depth = min(self.lookahead,(self.end-self.now)//PERIOD)
        if not self.idle:
            return [],"All trucks busy",depth
        states = self.scenarios(depth)
        restocks = {i:self.refill_amounts() for i in range(1,depth)
                    if (self.now+i*PERIOD)%720==0}
        available = Counter(self.idle.values())
        lp,options,loss,_ = build(states,1,self.payload,self.stops,1,self.refill,"SAT",
                                 available=available,restocks=restocks)
        lp.SetTimeLimit(int(self.seconds*1000))
        lp.Minimize(loss)
        code = lp.Solve()
        if code not in (pywraplp.Solver.OPTIMAL,pywraplp.Solver.FEASIBLE):
            return [],"No incumbent",depth
        pool = defaultdict(list)
        for v,h in sorted(self.idle.items(),reverse=True):
            pool[h].append(v)
        tours = []
        for h,legs,active,packages in options["R"]:
            if active.solution_value()>.5:
                loads = [{r:round(q.solution_value()) for r,q in c.items()} for c in packages]
                tours.append((pool[h].pop(),legs,loads))
        return tours,("Optimal" if code==lp.OPTIMAL else "Feasible"),depth

    @property
    def optimizing(self):
        return bool(self.job or self.routes or self.fleet_job or self.updates)

    def close(self):
        self.updates.clear()
        if self.fleet_job:
            self.fleet_job[0].cancel()
            self.fleet_job = None
        if self.repairs:
            self.repairs.shutdown(wait=False,cancel_futures=True)
        self.routes.clear()
        if self.job:
            self.job[0].cancel()
            self.job = None
        if self.executor:
            self.executor.shutdown(wait=False,cancel_futures=True)

    def dispatch(self):
        # The worker owns its graph, clock and ledgers. Only the simulation thread
        # may commit its answer or schedule SimPy processes.
        snap = copy(self)
        snap.env = simpy.Environment(initial_time=self.now)
        snap.graph = deepcopy(self.graph)
        snap.idle = {v:h for v,h in self.idle.items() if v not in self.reserve}
        for name in ("demand","stock","transit","delivered","history"):
            setattr(snap,name,deepcopy(getattr(self,name)))
        row = dict(hour=self.now//60,periods=min(self.lookahead,(self.end-self.now)//PERIOD),
                   available=len(snap.idle),tours=0,stops=0,status="Optimizing")
        self.decisions.append(row)
        if self.job:
            self.job[0].cancel()
            self.job[1]["status"] = "Superseded"
            self.job = None
        if self.executor and snap.idle:
            self.job = (self.executor.submit(snap.plan),row)
            self.log("Optimization started")
        else:
            self.commit(snap.plan(),row)

    update_meeting = membership.request_update
    eligible_members = membership.eligible

    def poll(self):
        for number,(work,request) in list(self.updates.items()):
            if work.done():
                del self.updates[number]
                try:
                    answer = work.result()
                except Exception as exc:
                    self.log("Membership solver error",location=str(exc))
                    answer = None
                membership.complete(self,request,answer)
        if self.fleet_job and self.fleet_job[0].done():
            work,*metadata = self.fleet_job
            self.fleet_job = None
            try:
                answer = work.result()
            except Exception as error:
                self.log("Fleet solver error",location=str(error))
            else:
                self.finish_review(answer,*metadata)
        if self.review_requested and not self.fleet_job:
            self.review_requested = False
            self.review()
        for truck,(work,signal) in list(self.routes.items()):
            if not work.done():
                continue
            del self.routes[truck]
            try:
                updated = work.result()
            except Exception as error:
                self.log("Route error",truck,str(error))
                updated = None
            signal.succeed(updated)
            self.drain(self.now)
        if not self.job or not self.job[0].done():
            return
        future,row = self.job
        self.job = None
        try:
            answer = future.result()
        except Exception as error:
            row["status"] = "Solver error"
            self.log("Solver error",location=str(error))
            return
        self.commit(answer,row)
        self.drain(self.now)
        if self.autonomous:
            self.review()

    def commit(self,answer,row):
        tours,status,depth = answer
        if self.now>=self.end or row["hour"]//6!=self.now//PERIOD:
            row["status"]="Expired"
            return
        free = {tuple(sorted(e)):self.graph.edges[e]["capacity"] for e in self.graph.edges}
        # Revalidate current roads, truck assignments, inventory and demand before loading.
        checked = []
        stock = self.stock.copy()
        pending = self.demand-self.delivered-self.transit
        budget = free.copy()
        assigned = set()
        for v,legs,packs in tours:
            hub = self.home[v]
            if v not in self.idle or v in assigned:
                v = next((x for x,h in self.idle.items() if h==hub and x not in assigned and x not in self.reserve),None)
            if v is None:
                continue
            remaining = sum(map(mass,packs))
            trial = budget.copy()
            paths = []
            duration = 15*len(packs)
            for j,leg in enumerate(legs):
                path = shortest(self.graph,leg[0],leg[-1],trial,remaining)
                if not path:
                    break
                paths.append(path)
                for e in nx.utils.pairwise(path):
                    trial[tuple(sorted(e))] -= remaining
                    duration += self.graph.edges[e]["minutes"]
                if j<len(packs):
                    remaining -= mass(packs[j])
            if len(paths)!=len(legs) or duration>min(PERIOD,self.end-self.now):
                continue
            total = Counter()
            for path,c in zip(paths,packs):
                total.update(c)
            if any(q>stock[hub,r] for r,q in total.items()) or any(
                    q>pending[path[-1],r] for path,c in zip(paths,packs) for r,q in c.items()):
                continue
            for path,c in zip(paths,packs):
                for r,q in c.items():
                    stock[hub,r] -= q
                    pending[path[-1],r] -= q
            assigned.add(v)
            budget = trial
            checked.append((v,paths,packs))
        if len(checked)!=len(tours):
            status = "Updated after validation"
            self.log("Stale tours skipped",units=len(tours)-len(checked))
        tours = checked
        row.update(status=status,tours=len(tours),stops=sum(len(c) for _,_,c in tours),applied=self.now)
        self.log("Replanned",location=status)
        for v,legs,packs in tours:
            hub = self.idle.pop(v)
            kg = sum(map(mass,packs))
            if not 0<kg<=self.payload:
                raise ValueError("Invalid truck payload")
            stops = [leg[-1] for leg in legs]
            self.vehicles[v].update(kg=kg,stops=stops)
            self.log("Dispatched",v," → ".join([hub]+stops),sum(sum(c.values()) for c in packs),kg)
            for j,leg in enumerate(legs):
                for e in nx.utils.pairwise(leg):
                    edge = tuple(sorted(e))
                    free[edge] -= kg
                    if free[edge]<0 or self.graph.edges[e]["closed"]:
                        raise ValueError("Road unavailable or over capacity")
                if j==len(packs):
                    continue
                t,cargo = leg[-1],packs[j]
                self.manifest.append(dict(minute=self.now,truck=v,stop=j+1,town=t,load_kg=kg,**cargo))
                for r,q in cargo.items():
                    if not 0<=q<=min(self.stock[hub,r], self.demand[t,r]-self.delivered[t,r]-self.transit[t,r]):
                        raise ValueError("Stock or outstanding demand exceeded")
                    self.stock[hub,r] -= q
                    self.transit[t,r] += q
                kg -= mass(cargo)
            self.transferred.discard(v)
            self.env.process(self.drive(v,legs,packs,free))

    def replacements(self,v):
        state = self.vehicles[v]
        if self.now>=self.end or v in self.changes or v in self.handoffs or not state["kg"] or state["status"] not in ("Driving","Waiting"):
            return {}
        meet = state["path"][1] if state["status"]=="Driving" else state["node"]
        result = {}
        for other,h in self.idle.items():
            path = shortest(self.graph,h,meet)
            if path:
                result[other] = path
        return result

    def snapshot(self):
        candidates,capacity = {},{}
        for v,(legs,packs,free) in self.active.items():
            state = self.vehicles[v]
            if (v in self.handoffs or v in self.changes or not packs or
                    state["status"] not in ("Driving","Waiting")):
                continue
            paths = deepcopy(legs)
            moving = state["status"]=="Driving"
            if moving:
                paths[0] = paths[0][1:]
            candidates[v] = dict(meet=paths[0][0],arrival=max(state["arrival"],state.get("hold",0)) if moving else 0,
                legs=paths,stops={leg[-1]:c.copy() for leg,c in zip(paths,packs)},
                cohort=id(free),allow_transfer=v not in self.transferred and self.cooldown.get(v,0)<=self.now)
            capacity[id(free)] = free.copy()
        return candidates,capacity

    def review(self):
        if self.fleet_job:
            self.review_requested = True
            return
        if self.now>=self.end:
            return
        candidates,capacity = self.snapshot()
        if not candidates:
            return
        args = (self.graph.copy(),self.now,self.end,self.home.copy(),self.idle.copy(),candidates,capacity,self.payload,self.stops)
        if self.repairs:
            self.fleet_job = (self.repairs.submit(optimize,*args),self.revision,candidates,self.now)
        else:
            self.finish_review(optimize(*args),self.revision,candidates,self.now)

    def finish_review(self,answer,revision,original,minute):
        choices,status = answer
        row = dict(requested=minute,finished=self.now,eligible=len(original),status=status,
                   changes=0,transfers=0)
        self.reviews.append(row)
        if not choices:
            return
        current,_ = self.snapshot()
        if revision!=self.revision or self.now>=self.end or any(
                current.get(o["truck"])!=original[o["truck"]] or
                any(current.get(t)!=original[t] if t in original else t not in self.idle
                    for t in (o["plans"] if "plans" in o else ([o["other"]] if o["other"] else [])))
                for o in choices):
            row["status"]="Stale"
            return
        if minute!=self.now:
            # A late relief truck may now impose a longer wait than the saving.
            for o in choices:
                if "plans" in o:
                    trucks = [t for t in o["plans"] if t in current]
                    units = sum(self.graph.nodes[t]["priority"]*sum(c.values()) for v in trucks
                                for t,c in current[v]["stops"].items())
                    if (self.now+max(o["eta"])+10>=self.end or
                            o["gain"]<=(self.now-minute)*(units+len(o["plans"]))):
                        row["status"]="Expired benefit"
                        return
                elif o["other"]:
                    delay = max(0,o["arrival"]-minute)-max(0,o["arrival"]-self.now)
                    packages = current[o["truck"]]["stops"]
                    if o["gain"]<=delay*(2+sum(self.graph.nodes[t]["priority"]*sum(c.values())
                                                for t,c in packages.items())):
                        row["status"]="Expired benefit"
                        return
        if not self.install(choices):
            row["status"]="Capacity changed"
            return
        row.update(changes=len(choices),transfers=sum(bool(o["other"]) for o in choices))

    def install(self,choices):
        actual = {id(free):free for _,_,free in self.active.values()}
        ledgers = {}
        for o in choices:
            changes = o["deltas"] if "deltas" in o else {o["cohort"]:o["delta"]}
            for cohort,delta in changes.items():
                if cohort not in actual:
                    return False
                balance = ledgers.setdefault(cohort,actual[cohort].copy())
                for edge,q in delta.items():
                    balance[edge] -= q
        if any(min(b.values(),default=0)<0 for b in ledgers.values()):
            return False
        for cohort,ledger in ledgers.items():
            actual[cohort].update(ledger)
        for o in choices:
            v,other = o["truck"],o["other"]
            o["revision"] = self.revision
            if other:
                if "plans" not in o:
                    # Reuse the meeting lifecycle for direct and partial relief.
                    o["plans"] = {v:([o["meet"]],*o["donor"]),
                                  other:(o["approach"],*o["receiver"])}
                    o["transfers"] = [(v,other,leg[-1],packs)
                                      for leg,packs in zip(*o["receiver"])]
                    o["eta"] = [max(0,o["arrival"]-self.now),
                                meeting_control.duration(self.graph,o["approach"])]
                self.schedule_meeting(o)
                continue
            self.changes[v] = o
            self.log("Fleet route selected",v,other or "Reorder")
        self.wake()
        return True

    def schedule_meeting(self,plan):
        members = list(plan["plans"])
        lead = plan["truck"]
        number = len(self.meetings)+1
        states,_ = self.snapshot()
        ledgers = {v:self.active[v][2] if v in self.active else self.active[lead][2] for v in members}
        plan.update(signal=self.env.event(),arrived=set(),not_before=self.now,blocked=None,
                    cancelled=False,free=ledgers,weights={v:self.vehicles[v]["kg"] for v in members},
                    original={v:states[v]["stops"] if v in states else {} for v in members},
                    remaining={v:legs[0] for v,legs in plan["plans"].items()})
        self.handoffs[lead] = ", ".join(members[1:]),plan["signal"]
        row = dict(id=number,requested=self.now,first=lead,second=members[1],
                   trucks=", ".join(members),node=plan["meet"],status="Scheduled",
                   expected=self.now+max(plan["eta"])+10,completed=None,changes=0,reason="",
                   packages=sum(sum(c.values()) for _,_,_,c in plan["transfers"]),
                   two_way=len({src for src,_,_,_ in plan["transfers"]})>=2)
        row.update(transferred=0,remaining=row["packages"])
        self.meetings.append(row)
        plan["record"] = row
        self.pending[number] = plan
        self.log("Meeting scheduled",lead,f"#{number} {row['trucks']} at {plan['meet']}")
        for v in members:
            self.changes[v] = plan
            if v in self.idle:
                self.idle.pop(v)
                self.env.process(self.meet(v,plan,ledgers[v]))

    meet = meeting_control.attend
    cancel_meeting = meeting_control.cancel
    reschedule_meeting = meeting_control.reschedule

    def reassign(self,v,other,share=None):
        if other not in self.replacements(v):
            return False
        candidates,_ = self.snapshot()
        if v not in candidates:
            return False
        if share is None:
            share = candidates[v]["stops"]
        options = list(alternatives(self.graph,self.now,self.end,self.home,self.idle,
                                    {v:candidates[v]},manual=(other,share)))
        return bool(options) and self.install(options)

    def wake(self):
        self.road_update.succeed()
        self.road_update = self.env.event()
        self.drain(self.now)

    def move(self,v,path,status):
        a,b = path[:2]
        state = self.vehicles[v]
        road = self.graph[a][b]
        state.update(status=status,path=path,start=self.now,arrival=self.now+road["minutes"])
        self.cost += .02*(1+state["kg"])*road["km"]
        yield self.env.timeout(road["minutes"])
        state.update(node=b,path=[])
        if state.get("hold",0)>self.now:
            state.update(status="Delayed")
            yield self.env.timeout(state["hold"]-self.now)
            self.log("Delay cleared",v,b)

    def empty_leg(self,v,path):
        state = self.vehicles[v]
        state.update(kg=0,stops=[path[-1]])
        while len(path)>1:
            if self.graph[path[0]][path[1]]["closed"]:
                new = shortest(self.graph,path[0],path[-1])
                if new is None:
                    state.update(status="Waiting",path=path)
                    yield self.road_update
                    continue
                self.log("Rerouted",v," → ".join(new))
                path = new
            yield from self.move(v,path,"Returning")
            path = path[1:]
        state.update(stops=[],path=[])
        state.update(status="Idle")
        self.idle[v] = self.home[v]
        self.log("Returned",v,state["node"])

    def drive(self,v,legs,packs,free,revision=None):
        if revision is None:
            revision = self.revision
        state = self.vehicles[v]
        while packs:
            self.active[v] = legs,packs,free
            if "plans" in self.changes.get(v,{}):
                meeting = self.changes[v]
                self.active.pop(v,None)
                yield from self.meet(v,meeting,free)
                return
            if v in self.changes and v not in self.handoffs:
                plan = self.changes.pop(v)
                legs,packs = plan["donor"]
                revision = plan["revision"]
                state["stops"] = [leg[-1] for leg in legs]
                self.log("Fleet rerouted",v," → ".join(state["stops"]),kg=state["kg"])
                self.active[v] = legs,packs,free
            if revision!=self.revision and len(legs[0])>1:
                old = [p[-1] for p in legs]
                previous = legs[0]
                if self.repairs is not None and len(packs)>1:
                    stamp = self.revision
                    snapshot = free.copy()
                    trial = snapshot.copy()
                    signal = self.env.event()
                    state.update(status="Recalculating",path=[])
                    work = self.repairs.submit(revise,self.graph.copy(),deepcopy(legs),deepcopy(packs),trial)
                    self.routes[v] = (work,signal)
                    answer = yield signal
                    if stamp!=self.revision or snapshot!=free:
                        continue
                    if answer is not None:
                        legs,packs = answer
                        free.update(trial)
                else:
                    legs,packs = revise(self.graph,legs,packs,free)
                state["stops"] = [p[-1] for p in legs]
                if old!=state["stops"]:
                    self.log("Resequenced",v," → ".join(state["stops"]),kg=state["kg"])
                if previous!=legs[0]:
                    self.log("Rerouted",v," → ".join(legs[0]),kg=state["kg"])
                revision = self.revision
            self.active[v] = legs,packs,free
            path = legs[0]
            if len(path)>1:
                a,b = path[:2]
                if self.graph[a][b]["closed"]:
                    new = detour(self.graph,path,state["kg"],free)
                    if new:
                        legs[0] = new
                        self.log("Rerouted",v," → ".join(new),kg=state["kg"])
                        continue
                    state.update(status="Waiting",path=path)
                    self.log("Waiting",v,f"{a} → {b}",kg=state["kg"])
                    yield self.road_update
                    continue
                yield from self.move(v,path,"Driving")
                legs[0] = path[1:]
                continue
            state["stops"].pop(0)
            state.update(status="Unloading")
            yield self.env.timeout(15)
            cargo = packs.pop(0)
            legs.pop(0)
            for r,q in cargo.items():
                self.transit[state["node"],r] -= q
                self.delivered[state["node"],r] += q
            state["kg"] -= mass(cargo)
            self.log("Delivered",v,state["node"],sum(cargo.values()),state["kg"])
        self.active.pop(v,None)
        yield from self.empty_leg(v,legs[0])

    def position(self,v):
        state = self.vehicles[v]
        xy = self.graph.nodes[state["node"]]["pos"]
        if state["status"] not in ("Driving","Returning","Relief","Rendezvous"):
            return xy
        end = self.graph.nodes[state["path"][1]]["pos"]
        ratio = (self.now-state["start"])/(state["arrival"]-state["start"])
        return tuple(a+(b-a)*ratio for a,b in zip(xy,end))

    def drain(self,until):
        while self.env.peek()<=until:
            self.env.step()
        if self.now<until:
            self.env.run(until=until)

    def delay_truck(self,v,minutes):
        state = self.vehicles[v]
        if state["status"] not in ("Driving","Rendezvous","Returning","Relief") or minutes<=0:
            return False
        state["hold"] = max(state.get("hold",0),state["arrival"])+minutes
        self.log("Delay reported",v,f"{minutes} min at {state['path'][1]}")
        self.revision += 1
        meeting_control.adapt(self,v)
        if self.autonomous:
            self.review()
        return True

    def roads(self,edge=None):
        changes = [edge] if edge else [(a,b) for a,b,d in self.graph.edges(data=True)
                   if self.weather.random()<(.5 if d["closed"] else self.closure/100)]
        for a,b in changes:
            d = self.graph[a][b]
            d["closed"] = not d["closed"]
            self.log("Closed" if d["closed"] else "Reopened",location=f"{a} – {b}")
        if changes:
            self.revision += 1
            meeting_control.adapt(self)
            self.wake()
            if self.autonomous:
                self.review()

    def advance(self,minutes):
        if minutes<0 or not isinstance(minutes,int):
            raise ValueError("Advance by whole nonnegative minutes")
        if not self.started:
            self.dispatch()
            self.started = True
            self.drain(0)
            if self.autonomous:
                self.review()
        self.poll()
        target = min(self.end,self.now+minutes)
        while self.now<target:
            interval = 15 if self.autonomous or self.pending else 60
            self.drain(min(target,(self.now//interval+1)*interval))
            if self.pending and self.now%15==0 and self.now%60:
                meeting_control.adapt(self)
            if self.autonomous and self.now%15==0 and self.now%60:
                self.review()
            if self.now==self.end or self.now%60:
                continue
            self.roads()
            if self.pending:
                meeting_control.adapt(self)
            if self.autonomous and self.now%PERIOD:
                self.review()
            if self.now%PERIOD==0:
                for k in self.base:
                    actual = self.observe(k)
                    self.demand[k] += actual
                    self.history[k].append(actual)
                if self.now%720==0:
                    amounts = self.refill_amounts()
                    self.stock.update(amounts)
                    self.log("Restocked",units=amounts.total())
                self.dispatch()
                self.drain(self.now)
                if self.autonomous:
                    self.review()
        if self.now<self.end:
            self.poll()
        if self.now==self.end:
            if self.job:
                self.job[1]["status"]="Expired"
            self.close()


def exchange_demo(background=True):
    """Two preloaded routes. Only the starting manifests are fixed."""
    graph = nx.Graph()
    for h in ("L","R"):
        graph.add_node(h,stock=dict(Food=10,Water=0,Medical=0))
    for t in ("A","B","C"):
        graph.add_node(t,demand=dict(Food=10,Water=0,Medical=0),priority=1)
    for u,v,minutes in [("L","U",5),("R","V",10),("U","M",15),("V","M",20),
                        ("M","A",30),("M","B",30),("M","C",40)]:
        graph.add_edge(u,v,minutes=minutes,km=minutes,capacity=100,closed=False)
    nx.set_node_attributes(graph,dict(L=(8,60),R=(92,60),U=(22,53),V=(78,53),
                                     M=(50,38),A=(13,14),B=(87,14),C=(50,5)),"pos")
    run = LiveFleet(graph,42,hours=6,closure=0,payload=20,stops=3,lookahead=1,
                    background=background,autonomous=True)
    tours = []
    for h,order,amounts in [("L","BCA",[3,4,3]),("R","AB",[4,4])]:
        route = [h,*order,h]
        legs = [nx.shortest_path(graph,a,b) for a,b in zip(route,route[1:])]
        tours.append((h+"-1",legs,[dict(Food=q,Water=0,Medical=0) for q in amounts]))
    run.started = True
    run.decisions.append(dict(hour=0,periods=1,available=2))
    run.commit((tours,"Preset routes",1),run.decisions[0])
    run.drain(0)
    snapshots,capacity = run.snapshot()
    solution = optimize(graph,0,run.end,run.home,{},snapshots,capacity,20,3)
    run.finish_review(solution,0,snapshots,0)
    return run


def group_demo(background=True,count=3,standby=False):
    """Preset mixed loads. The fleet solver chooses the participants and the site."""
    graph = nx.Graph()
    graph.add_node("M",pos=(46,38))
    graph.add_node("H",pos=(62,33))
    hubs = [f"W{i+1}" for i in range(count)]
    towns = [chr(65+i) if i<7 else f"T{i+1}" for i in range(count)]
    offsets = [10,45,84] if count==3 else [6+88*i/(count-1) for i in range(count)]
    tours = []
    for i,(hub,town,x) in enumerate(zip(hubs,towns,offsets)):
        j = f"J{i+1}"
        graph.add_node(hub,stock=dict(Food=10,Medical=0,Water=0),pos=(x,68))
        graph.add_node(j,pos=(x,54))
        graph.add_node(town,demand=dict(Food=10,Medical=0,Water=0),priority=1,pos=(x,9))
        for a,b,m in [(hub,j,5+i*2),(j,"M",12),(j,"H",22),("M",town,32),("H",town,35)]:
            graph.add_edge(a,b,minutes=m,km=m,capacity=150,closed=False)
    for i,hub in enumerate(hubs):
        route = [hub]+[towns[(i+k)%count] for k in range(3)]+[hub]
        legs = [nx.shortest_path(graph,a,b,weight="minutes") for a,b in nx.utils.pairwise(route)]
        tours.append((hub+"-1",legs,[dict(Food=3,Water=0,Medical=0) for _ in range(3)]))
    run = LiveFleet(graph,42,hours=6,closure=0,payload=20,stops=3,lookahead=1,
                    background=background,autonomous=True)
    run.started = True
    run.decisions.append(dict(hour=0,periods=1,available=count))
    run.commit((tours,"Preset routes",1),run.decisions[0])
    run.drain(0)
    snaps,capacity = run.snapshot()
    solution = optimize(graph,0,run.end,run.home,{},snaps,capacity,20,3,preset=True)
    run.finish_review(solution,0,snaps,0)
    if standby:
        for h in hubs[:2]:
            v = h+"-2"
            run.home[v] = run.idle[v] = h
            run.reserve.add(v)
            run.vehicles[v] = dict(status="Idle",node=h,kg=0,stops=[])
    return run


def parallel_demo(background=True,handling_rate=2):
    """Two isolated road networks sharing one handling budget and one optimizer."""
    graph = nx.Graph()
    tours = []
    for side,offset in (("West",0),("East",52)):
        hub = f"{side} hub"
        graph.add_node(hub,pos=(23+offset,38))
        for i in range(3):
            h,t,j = (f"{side} {letter}{i+1}" for letter in "WCJ")
            x=offset+5+i*18
            graph.add_node(h,stock=dict(Food=18,Medical=0,Water=0),pos=(x,68))
            graph.add_node(t,demand=dict(Food=18,Medical=0,Water=0),
                           priority=2 if side=="West" else 1,pos=(x,8))
            graph.add_node(j,pos=(x,54))
            for a,b,m in [(h,j,5),(j,hub,15),(hub,t,30)]:
                graph.add_edge(a,b,minutes=m,km=m,capacity=250,closed=False)
        for i in range(3):
            h=f"{side} W{i+1}"
            route=[h]+[f"{side} C{(i+k)%3+1}" for k in range(3)]+[h]
            legs=[nx.shortest_path(graph,a,b) for a,b in nx.utils.pairwise(route)]
            tours.append((h+"-1",legs,[dict(Food=6,Medical=0,Water=0) for _ in range(3)]))
    run=LiveFleet(graph,42,hours=6,closure=0,payload=40,stops=3,lookahead=1,
                  autonomous=True,background=background,handling_rate=handling_rate)
    run.started=True
    run.decisions.append(dict(hour=0,periods=1,available=6))
    run.commit((tours,"Preset routes",1),run.decisions[0])
    run.drain(0)
    snaps,capacities=run.snapshot()
    result=optimize(graph,0,run.end,run.home,{},snaps,capacities,40,3)
    run.finish_review(result,0,snaps,0)
    for side in ("West","East"):
        h=f"{side} W1"
        v=h+"-2"
        run.home[v]=run.idle[v]=h
        run.reserve.add(v)
        run.vehicles[v]=dict(status="Idle",node=h,kg=0,stops=[])
    return run
