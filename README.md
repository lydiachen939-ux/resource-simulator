# AEGIS · Waterloo Region, Ontario

This standalone Phase 14 copy opens on Waterloo Region. The original project stays separate.

## Regional model

The [Region of Waterloo](https://www.regionofwaterloo.ca/government-and-council/council/) includes Cambridge, Kitchener, Waterloo, North Dumfries, Wellesley, Wilmot and Woolwich. The model represents each by one pickup area. The [2021 population column in the BMA municipal study, page 31](https://www.stratford.ca/media/5lcduc3v/2026-01-01_bma-study-2025.pdf#page=31) provides the baseline of 587,165 residents. These historical counts are fixed across trials.

The default incident affects 15 residents per thousand in every municipality. Each resource request is 0.08 to 0.16 units per affected resident, rounded to whole packages with a minimum of one. Priorities, stock distribution and closures vary with the seed. Change the affected rate to adjust scale. The coverage table aggregates packages across resource types.

## Phase 14 · Street network

Pan and zoom the allocation map. Hover over a corridor for its load, capacity and planning time. Expand **Street directions and GIS export** to highlight one direction, inspect named street segments and download both directions of all active network links as WGS84 GeoJSON, including their simulated closure flags. The online basemap uses CARTO tiles. Turn off **Online street basemap** to show locally stored paths and markers on a plain background. Live fleet uses the same street geometry for trucks and meetings. Vehicle positions interpolate by cumulative modeled street time scaled to the simulated leg duration.

The offline database uses [© OpenStreetMap contributors](https://www.openstreetmap.org/copyright) via [Geofabrik Ontario](https://download.geofabrik.de/north-america/canada/ontario/), snapshot 2026-12-25 21:21 UTC. The derived street data and route databases are provided under the [Open Database License 1.0](https://opendatacommons.org/licenses/odbl/1-0/). Preserve attribution when sharing them.

The regional extract covers a buffer around Waterloo Region, filtering road ways by first node between 43.19–43.71 N and 80.91–80.11 W. It retains 154,198 nodes and 301,672 directed segments after filtering. Ten representative pickup and fictional depot locations snap to road nodes. The compiler finds fastest street paths in both directions for each of the 21 planning corridors using Dijkstra. OSM one-way designations, roundabouts, selected vehicle access tags and directional speed limits are included. Turn restrictions, construction, precise truck clearances, signal phases and live traffic are outside the model. Use for research and education only.

Segment distances use a local planar approximation. Speeds use numeric limits or class defaults in build_roads.py. Normal driving uses 91% of speeds at or above 80 km/h and 79% below, with six seconds per qualifying urban junction. Peak traffic adds 32% on slower urban links and 12% elsewhere before recomputing paths. These are uncalibrated assumptions. Planning uses the mean of directional distances and the rounded mean of directional minutes so shared capacity constraints remain symmetric. Simulated closures apply to a whole planning corridor. A street appearing in two corridors has no shared physical capacity constraint across those corridors.

### Rebuilding the GIS files

The application needs only normal.json.gz and peak.json.gz at runtime. Recompute from the included roads.jsonl.gz with the project Python and compile_routes.py. To refresh the input, download ontario-latest.osm.pbf from Geofabrik as ontario.osm.pbf, install osmium==4.4.0 in a build environment and run build_roads.py before compiling. The included snapshot used the published MD5 83674b98070cc7b9a2458e512235c302.

Choose **Start new run** under Live fleet to dispatch on this network. The preset exchange demos retain the original fictional networks for reproducible tests. Turn off **Waterloo Region** for the original random generator. Monte Carlo trials retain the selected geography mode. Edit waterloo.py to change the regional baseline and links.

## Launch

Double-click Start-AEGIS.cmd on this computer. Keep its window open while using the dashboard. Stop with Ctrl+C.

For a fresh setup on Windows with Python 3.12, run these commands in this directory.

    py -3.12 -m venv .venv
    .venv\Scripts\python.exe -m pip install -r requirements.txt
    .venv\Scripts\python.exe -m unittest -v
    .\Start-AEGIS.cmd

## Static allocation (Phase 1)

In random mode, adjust the seed to change the fictional region. Supply, road capacity and closure probability can be varied while keeping locations and demand fixed. Export the generated graph from Inventory & demand or the selected plan from Shipments.

In random mode the network connects a minimum spanning tree and three nearest neighbors per node before closures. NetworkX Dijkstra chooses one fastest route per pair. A saturated route cannot divert to a slower path in this version. Shared road limits apply in both directions combined.

SciPy HiGHS maximizes avoided priority-weighted shortage penalties minus transportation cost. This is equivalent to minimizing the displayed objective because the initial shortage penalty is constant. Greedy uses a static ranking. Both allocate continuous units for one period. Coverage pools units across categories, so compare individual resource bars too.

All weights, costs, demands and priorities are illustrative. No real-world emergency decisions or delivery simulation.


## Fleet simulation (Phase 2)

Enable Fleet simulation in the sidebar and select Run simulation. The initial scenario supplies starting inventory and outstanding requests. Each six-hour round uses OR-Tools SCIP to assign idle trucks to at most one destination each. Package counts are integers. The objective rewards priority-weighted fulfillment with a forecast boost of up to 25%, less cargo transport and round-trip distance costs. Check solver status for time-limited results.

SimPy tracks outbound travel, 15 minutes of unloading, and the return to base. Cargo leaves stock at dispatch and counts as delivered after unloading. Road kg capacity is reserved per dispatch round for outbound loads. Trucks finish any road already entered, then seek a feasible detour at a blocked link or wait for road updates. New dispatches use updated shortest paths. Every six hours open links can close and closed links have a 50% chance to reopen. Every twelve hours before the horizon each warehouse receives a configurable fraction of initial stock.

New requests arrive at each round end, including the final timestamp, so final coverage includes requests awaiting the next dispatch. Each series draws 6–18% of initial demand per round. Forecasts use the last observation or the mean of the last three, initialized with synthetic history. Forecast errors measure new demand only. These independent draws are a demonstration, not a validated prediction model.


## Experiments (Phase 3)

Enable Experiments in the sidebar. Start with Static allocation, 10 trials and Stock %. Run experiments and compare the baseline, then inspect Sensitivity and Trial data. The coverage target recalculates shortfall risk without another simulation. CSV columns stock_pct, closure_pct and road_kg describe the baseline. Override the selected factor with level to reconstruct each trial.

The seed increments once per trial, resampling the region, priorities, demand, inventory split and roads. Within a seed all algorithms and levels use the same random draws. Stock varies by 20 percentage points, initial closure probability by 15 points or road capacity by 500 kg. Bounds clip levels and duplicates are removed. Change is the paired mean coverage difference in percentage points. The 95% t intervals estimate uncertainty of the mean across regions. They are not prediction intervals. Increase the trial count for more stable estimates.

- Static trials compare Greedy, LP and Fair LP. Fair LP maximizes the lowest fraction of total units assigned among towns with an open route, then minimizes the original objective at that floor. Isolated towns still count in reported metrics.
- Fleet trials compare a greedy truck loader, MILP and Fair MILP. Greedy packs by shortage penalty per kg and ranks destinations by priority-weighted load benefit divided by one plus travel minutes. Fair MILP adds 100,000 times the additional fraction served up to each of three thresholds (25%, 50%, 75%) per town. This soft incentive does not guarantee equal service. En route units count toward scheduling only.
- Fleet runs use moving-average forecasts, 10% dynamic closures, 25% replenishment and 500 ms per solve for both integer policies. Wall-time limits can change solutions between repeats. Large fleet sweeps may take hours. Start small. Transport cost charges outbound cargo and planned round-trip vehicle distance on dispatch. The common evaluation objective excludes forecasting and fairness bonuses.
- Worst town and Gini use equally weighted communities and pooled units. Read inequality alongside overall coverage. Zero delivery everywhere yields zero Gini. Compare policies within each benchmark only.


## Phase 4 · Stochastic planning and rerouting

Enable Stochastic planning and choose Build frontier. Each future has equal probability. The scenario seed fixes independent streams for demand growth and additional road closures. Growth is uniform from zero to the chosen maximum for each community and item. Existing closures persist. Settings are synthetic assumptions.

The GLOP linear program chooses one immediate shipment vector shared across futures. After uncertainty resolves, each future gets a separate second shipment vector. The two vectors together cannot exceed starting warehouse inventory or cumulative requests in that future. Each period has fresh shared road capacity and its own fastest open paths. Waiting incurs 20% of the existing shortage penalty on each initially unserved unit. Final shortages incur the full penalty. Transport uses the Phase 1 unit cost.

The horizontal objective maximizes expected minimum community coverage, computed separately in each future before averaging. The vertical objective minimizes expected transport plus both shortage penalties. The epsilon-constraint method sweeps minimum equity bounds between the loss-minimizing solution and maximum feasible equity. The plotted frontier samples that trade-off. A disconnected town can force the minimum to zero. Choose a point to inspect its immediate plan, future outcomes and conditional shipments. Future 0 in CSV is shared. Never add mutually exclusive futures together.

The continuous frontier uses fractional units. The fleet option below links planning to vehicle simulation. In Fleet simulation, rerouting is on by default. Hourly road updates are optional. A truck finishes its current edge and, if the next edge is blocked, searches for the fastest open path from that junction. It credits unused reservations and checks detour payload against remaining capacity for its original dispatch round. Empty returns do not consume cargo capacity. If no path fits, the vehicle waits for a road update. Detours update committed transport costs and appear as Rerouted in the event log. Disable rerouting to compare waiting on the same seeded disruptions.


## Phase 5 · Stochastic mixed-integer fleet planning

Two workflows use the same OR-Tools SCIP model in stochastic_fleet.py.

1. In Stochastic planning, enable Use trucks and whole packages. Select Optimize and simulate. A single solve covers two six-hour periods. The scenario generator from Phase 4 supplies equally probable demand increases and disruptions at hour six. SimPy executes the common first dispatch and then each conditional dispatch in an independent replay. No new demand arrives after that second decision in replay mode. Manifest future 0 is the common dispatch. Combine it with exactly one conditional future. Outcomes and events are separate CSV exports.
2. In Fleet simulation, enable Stochastic MILP. Every six hours the simulator samples prospective requests uniformly between 50% and 150% of the current forecast, independently of the realized demand and weather streams. It samples the next road state using the configured closure and reopening process. The solver anticipates scheduled replenishment, commits only the immediate dispatch and replans when actual changes arrive. The last decision has no lookahead. The final snapshot still includes requests arriving at the end of the simulation.

### Formulation and assumptions

For each truck and possible destination the model uses a binary trip variable and integer quantities per resource. First-stage variables occur once in the model. Each future has its own second-stage variables. Per future, total shipments across both stages cannot exceed cumulative demand or warehouse stock plus scheduled additions. Initial shipments separately respect current demand and stock. Packages share truck payload and per-period road weight limits. Each vehicle has a fixed home, carries one load to one destination per round and follows the fastest open path. Delivery including 15 minutes of unloading must fit within six hours. A truck whose round trip exceeds six hours cannot depart in both stages.

Expected loss includes committed round-trip vehicle distance, outbound cargo cost, final priority-weighted shortages, a 20% interim shortage penalty and an optional penalty times the largest town shortfall fraction in each future. The continuous Pareto view remains available. Its solutions do not enforce truck integrality.

The rolling model treats cargo already dispatched as committed and excludes trucks currently away from both lookahead periods until the next replan. Hourly closures and detours can change realized availability. The model plans against boundary road states and SimPy enforces actual vehicle availability at execution. Only completed unloads count in reported delivery coverage.

SCIP may return a feasible incumbent with a positive relative gap, computed as (loss minus lower bound) divided by absolute loss. Replay time limits are configurable. Rolling mode allows three seconds per decision and records status, loss and bound. When no solution is returned the replay view offers a retry and the rolling simulator skips that dispatch. Solver results may vary under wall-clock limits.


## Phase 6 · Multi-stop fleet frontier

Enable Stochastic planning, then Multi-stop fleet frontier. Start with three periods, one truck per warehouse and two delivery stops. Build fleet frontier, select a plan and inspect a scenario history. Export the frontier, the selected plan's complete tour tree, its replay events and terminal outcomes.

### Decisions and uncertainty

Each period lasts six hours. The root R contains the current state. Each successive digit selects one of two equally likely child states, so two to four periods produce two to eight terminal histories. A decision is stored once per node. For R01, execute R, R0 and R01 in order. Rows from sibling nodes are alternatives. Each node inherits parent stock, prior deliveries and road conditions. New requests are sampled independently from zero to the configured percentage of original requests. Closed roads reopen with probability 50% at each boundary. Open roads use the selected closure risk. At hour 12 each warehouse receives the selected percentage of original stock if planning continues.

### Routing and simulation

For each warehouse the model considers every reachable first town and up to three distinct unloading stops. Nearest and Nearest two restrict subsequent stops by shortest open travel time. All orders enumerates every stop permutation up to the chosen length, using one fastest open path per leg. The interactive view limits the estimated number of tour choices across the tree to 14,000 for memory usage. A truck completes one round trip within its period, including 15 minutes per stop. Early return does not allow another departure in that period. Decisions use identical trucks per warehouse, with explicit vehicle IDs assigned to selected tours for replay.

Each leg consumes the weight of packages still onboard against the shared road limit, including repeated traversals. Empty returns incur distance cost. A road's state stays fixed during the period. The existing rolling fleet mode remains separate for hourly changes and dynamic rerouting. SimPy replays every terminal history for each retained plan, checking payload, warehouse stock, outstanding demand, route continuity, travel time and road usage.

### Reading the frontier

Expected loss includes 0.02 per vehicle-km plus 0.02 per kg-km, 20% of weighted outstanding shortage penalties after each nonterminal round and the full penalty at the end. Equity is the mean across leaves of the lowest terminal town fill rate. The sweep solves the loss and equity endpoints and then minimizes loss at intermediate equity thresholds. Only nondominated sampled plans remain. Frontier points are discrete. A line between two points would not guarantee a feasible plan.

SCIP uses binary tours, integer packages and continuous equity. CP-SAT uses integer equity in basis points for faster exploration. Its threshold is relaxed by up to about one basis point to account for rounding. Displayed rates use actual delivered units. Solver bounds refer to the current solve goal. A time-limited feasible incumbent, restricted stop search or finite threshold grid cannot certify the entire unrestricted frontier. Short time limits can yield different plans on repeat runs. An isolated town may pin the equity score to zero.


## Phase 7 · Live fleet

Enable Live fleet, choose run settings and select Start new run. The first dispatch is planned immediately and the clock starts paused. Play advances a persistent SimPy environment. Real time advances one simulated minute per elapsed minute, with faster options up to 60 simulated minutes per second. The dashboard refreshes once per second and interpolates positions at whole simulated minutes. Live fleet now runs the optimizer in the background (Phase 8). Use Step 15 min and Next dispatch when paused. Leaving Live fleet pauses the run. State lasts for the Streamlit session. Starting a new run replaces it. Export events and manifests before restarting.

### Rolling decisions

Every six hours the Phase 6 CP-SAT model optimizes one to three periods, capped by the remaining horizon. The observed state includes open roads, unassigned requests, idle vehicles, available warehouse stock and known replenishments. Cargo in transit is already assigned. Only trucks currently at home are considered throughout the lookahead. Future nodes sample two possible continuations per period from three-observation moving averages and six hourly road transitions, independently from actual events. The model minimizes expected travel and priority-weighted shortages. Only the root tours are dispatched.

Each truck can visit one to three towns. Candidate routes use every reachable first town and the nearest unvisited town for each subsequent stop. Planned tours include 15 minutes of unloading per town and must return within six hours. Disruptions can extend execution beyond the round. Delayed trucks stay unavailable until home. Phase 8 extends this mode with en-route handoffs and stop resequencing. An incumbent is a valid plan that may be suboptimal. A round with no incumbent leaves idle trucks at home and active trucks continue.

### Execution and interventions

Hourly risk applies to open roads and closed roads have a 50% chance of reopening. Use the road selector to close or reopen an edge immediately. A truck finishes any edge already entered. At the next blocked segment, it seeks the fastest open alternative to the next scheduled stop using its actual remaining load. Unused reservations for that leg are credited before checking alternatives. Capacity is accounted per original dispatch cohort. Empty returns still require an open route. With no feasible detour, the truck waits for a road change.

Travel cost accrues on entering each edge. Inventory leaves stock when loaded and counts as delivered only after unloading. Demand grows at each six-hour boundary before the end, and stock is replenished every twelve hours before the end. The run stops at the chosen horizon, so the ledger can show unfinished deliveries and trucks still away. All data is synthetic.

## Phase 8 · Adaptive live dispatch

Start Live fleet with two trucks per warehouse and Keep one truck per warehouse available for relief checked. Start new run queues the first optimization and leaves the clock paused. Play can start while the optimizer works. When a loaded truck is on the road, expand Reassign remaining deliveries, choose the loaded truck and a reachable idle replacement, and press Send relief. Use Events to follow the transfer and subsequent deliveries.

### Stop order and vehicle changes

At a junction after road changes the system checks permutations of up to three remaining stops. It prefers routes that can serve more stops before a blockage, then shorter travel time. It keeps each town's original package bundle, releases unused reservations only when adopting an alternative, and checks each leg against the remaining shared road capacity. Trucks finish any edge already entered. A disconnected delivery stays onboard until a feasible path opens. This is a local routing heuristic with shortest feasible legs.

An operator can reassign a whole remaining tour while a loaded truck is moving or waiting. A replacement drives empty to the next junction or the waiting truck's position. The donor waits for the replacement if necessary. After ten simulated minutes together, the load and pending stops pass to the replacement. The donor returns empty to its home. The replacement completes the deliveries and returns to its own warehouse. A later road closure can delay the rendezvous. Relief trucks are excluded from ordinary dispatches when reserved. With only one truck per warehouse there is no reserved vehicle.

### Concurrent calculation

The dispatch solver uses a separate worker and an isolated snapshot. Stop-order searches use a separate worker pool. Only the simulator applies results. A truck calculating its new order waits at a junction while other trucks, demand and road events continue. If roads or reservations change during calculation, the order is recalculated. A late dispatch is checked against current idle trucks, paths, remaining time, stock and unassigned requests. Superseded or expired plans cannot dispatch. The original manifest remains a departure record. The Events export records actual handoffs, reroutes, sequence changes and deliveries.

Workers are local to the live run. Single-step controls advance virtual time immediately and can skip past an unfinished solve. For normal playback choose a speed that allows a solve to finish within six simulated hours. Pausing freezes time while completed jobs can still be applied at the paused minute. Starting another run discards the previous run's pending results. Direct LiveFleet calls default to synchronous solving for reproducible step-based tests. Use background=True and call poll() or advance() to consume background results, then close() when discarding an unfinished run.


## Phase 9 · Autonomous fleet coordination

In Live fleet, enable Autonomous fleet optimization and start a new run. Keeping a relief truck available increases the opportunity to split work. Optimize fleet now triggers an immediate review even with automation disabled. Automatic reviews run after dispatch, at 15-minute simulation boundaries and when roads change. At most one fleet review is active. Only eligible loaded trucks moving or waiting at a junction are evaluated. Paused playback can still accept completed work.

Each review projects a truck to its next junction or current waiting node. It evaluates remaining delivery orders and potential splits with reachable idle trucks. Phase 10 also considers integer splits within each destination bundle. The score tracks priority-weighted package arrival minutes, extra penalties for late or blocked deliveries and truck return times. It includes the replacement's approach, waiting and 10-minute transfer. CP-SAT has 0.75 to 5 seconds depending on fleet size to choose a joint set of improving changes among generated candidates. Each vehicle can participate only once in a review. Net road load changes must fit residual capacity in the original dispatch cohort. A truck that has participated in a transfer cannot automatically transfer that same load again.

The model uses shortest open legs and bounded stop permutations. It does not search every possible path. Phase 10 adds exchanges between loaded trucks. Stale recommendations are discarded if a participant has moved past the meeting point, road conditions changed, or reservations are no longer feasible. The six-hour stochastic dispatch solver continues to assign new orders separately.

### Splitting a town's delivery

Pause after dispatch, expand Reassign remaining deliveries, choose a loaded truck and a reachable idle replacement, then enable Transfer selected packages. Pick a town and enter whole quantities no greater than the packages onboard. Send relief starts the rendezvous. Both trucks must meet before the first batch changes ownership. The donor keeps any remaining packages and completes its remaining route. The receiver serves its assigned quantities. Uncheck the partial option for a whole-load transfer. The transfer itself does not count as a delivery.

Fleet decisions and cargo transfers shows optimization status and an exportable ledger with donor, receiver, meeting point, destination and quantities. The original manifest describes departures. Events records subsequent route changes and completed unloads.

## Phase 10 · Package exchanges and fleet rendezvous

Open Live fleet, expand Run settings and choose Start exchange demo. This replaces the current run. Two trucks begin with preset manifests totaling 18 food packages. The solver chooses the meeting node, truck pairing, package quantities and onward routes. With the original demo roads, trucks reach M at minutes 20 and 30 and finish the exchange at minute 40. Step 15 min three times to see both directions in Fleet decisions and cargo transfers. An exchange does not increase delivery coverage.

For regular runs enable Autonomous fleet optimization. To use every truck for initial deliveries, turn off the relief reserve. Loaded vehicles can exchange packages without an idle truck. Optimize fleet now also works when automatic reviews are off. The original manual relief controls still use idle replacements.

### Planning and execution

Each review considers eligible loaded pairs and loaded-to-idle pairings alongside the earlier stop-order and relief alternatives. The route search starts at the trucks' next junctions, or their current positions if waiting. Candidate meeting sites include those start nodes and up to four additional nodes ranked by travel times and proximity to outstanding destinations. For each site the search considers assignments with a stop served by either truck or by both. It keeps up to four promising exclusive and four shared route patterns per site using estimated delivery and return times. Routes use fastest open paths and the selected maximum stops per truck.

The joint CP-SAT model assigns integer quantities for each town and item. It conserves the total packages assigned to each destination, checks both truck payloads, and enforces shared cargo limits for the approach and onward legs against the original dispatch cohorts. Each truck can participate in at most one selected change per review. Automatic repeat transfers of the same load are disabled. Solver status refers to the generated alternatives. The limited candidate set and time budget do not guarantee a globally optimal route across every possible meeting site.

Both trucks finish their current edges and travel to the selected meeting. The first arrival waits. An exchange lasting at least ten minutes starts when both are present. Each batch respects both payload limits. Approaching trucks can detour around closures or wait when no feasible route exists. Phase 11 adds automatic disruption handling and operator controls for pending meetings. A run can end with a meeting unfinished. In that case each truck keeps the cargo it holds at the cutoff.

### Reading the exports

The meeting table and CSV list truck IDs, selected node, expected and actual completion minutes, package count and whether cargo moves both ways. Expected completion includes the transfer. A blank actual time means the meeting has not completed. The transfers CSV records the net item quantities moved in each direction by destination after the exchange. Events records arrivals, detours and deliveries. The original manifest describes the departure loads only.

## Phase 11 · Multi-vehicle coordination and disruption response

Open Live fleet and expand Run settings. Start three-truck demo replaces the current run. The demo starts with three preset routes carrying 27 food packages and uses the fleet optimizer to choose the meeting. Close M – J1 before pressing Play to see the group move from M to H. The expected completion changes from minute 31 to minute 41. Three 15-minute steps show the completed handoff. The deliveries happen later.

### Group selection and capacity

The fleet solver compares existing routes, direct relief, pairs and groups of three or four trucks in one decision. It considers nearby participants, with at most one idle truck per group. It shortlists three potential meeting sites for each group and tests destination bundles and shared stops for heavy loads. CP-SAT allocates whole packages and keeps each truck in at most one selected change. Participant routes share the original dispatch cohorts' remaining road capacities. Candidate generation is heuristic and time-limited. The result is not a proof of optimality across every possible pairing, site or route order.

The simulator waits for all participants, then starts a minimum ten-minute exchange. Before committing, it checks total quantities by destination and item and each truck's payload. Each batch updates onboard cargo immediately. The meeting ledger reports participants, current location, expected completion, actual completion, revision count, status and reason. Events provides the change history.

### Intervene during a run

- Select a pending meeting ID, pick Best available or a particular node, choose an earliest start relative to the current minute and select Reschedule meeting. This replaces the remaining approaches and delivery routes together only if feasible. A truck already on a road finishes that road. Rescheduling ends when transfer begins.
- Cancel meeting works until the exchange finishes. Unused reservations are released. Loaded trucks deliver their current cargo from the next junction and empty relief trucks head home. Trucks with disconnected delivery routes wait for a road change. Operator cancellation excludes the current loads from further automatic exchanges.
- Report a vehicle delay applies a hold at the next junction. An open meeting can change time or location. Excessive delays can cancel it. Adjustable delay tolerance defaults to 90 simulated minutes in regular runs.
- Close or reopen a road to test disruption response. Affected meetings are reassessed against open paths and current capacity. If no alternative works, they wait for connectivity and are checked at 15-minute boundaries. Automatic cancellations allow new meeting proposals after a 15-minute cooldown.

Fleet reviews after disruptions reconsider eligible vehicles together. Pending groups keep their membership and package allocation when their site or time changes. Phase 12 also supports revising the participants before an exchange starts. While an exchange is already transferring, subsequent road changes affect travel after the exchange. No planning mode uses real-world emergency data.

## Phase 12 · Dynamic groups and package allocation

In Live fleet, expand Run settings, choose 6, 8, 10 or 12 loaded demo trucks and select Start large fleet demo. This replaces the active run. The scenario adds two idle standby trucks. Keep the clock paused for a first experiment.

1. In Participants and packages, add W1-2. Removing a participant also works. Keep at least two trucks.
2. Optionally select Set an exact package quantity. Assign W1-2 three Food units for A. This fixes the final allocation for that truck, town and item for this revision. All other quantities are optimized.
3. Select Apply and rebalance. Review the outcome in Membership and allocation history and inspect the revised post-transfer loads. Use Export revisions to keep the change history.
4. Advance through the meeting. The original departure manifest, transfer ledger and actual deliveries describe separate events. To try automatic replacement, start another large fleet demo and report a 180-minute delay before advancing.

### In-flight revisions

The meeting retains its ID and location. Eligible additions include idle vehicles and available loaded trucks outside other handoffs. A loaded entrant brings its outstanding cargo. A departing member keeps its own packages and resumes deliveries from its next junction. Idle departures return home. Entering a road commits that segment even when membership changes. Participants can change during an exchange. Completed handoffs remain in the ledger.

The background CP-SAT calculation considers all direct destinations, nearest-stop extensions and original routes. Every participant must receive at least one whole package. It enforces payload and shared capacity, minimizes priority-weighted delivery time and return time, and conserves demand by item and destination. Each revision has a two-second solve budget. Current roads, participant commitments, reservations and meeting version are checked before applying changes. Failed or obsolete manual revisions leave the active plan intact. At high playback speeds a queued revision may expire as trucks move. Pause playback before retrying.

When autonomous optimization is enabled, a delay over tolerance triggers a replacement attempt using a reachable idle truck. Without a feasible replacement the meeting can be cancelled. When no alternative site works for a disconnected group, the reachable members can continue if at least two trucks remain and their loads are feasible. Isolated trucks retain their orders until a route opens.

### Scaling

The optimizer still enumerates bundle assignments for groups of at most four. Larger groups use nearby truck clusters, linear assignment and a small number of rotations. For large fleets it samples group sizes and shortlists neighbors. These limits avoid factorial route assignments. Fleet selection uses a 0.75–5 second solver budget, separate from candidate generation. A single large meeting is not guaranteed for an arbitrary scenario. Several smaller groups can be preferred. Larger groups and dynamic revisions use the same SimPy execution and inventory ledgers as earlier phases.

## Phase 13 · Simultaneous exchanges

In Live fleet, choose **Start simultaneous meetings demo** and step to minute 30. West and East share two package handling slots per minute. Each has moved ten packages. Use **Step 1 min** to inspect individual batches. Select meeting 1 and add West W1-2 to the participants, then apply the revision. Compare the onboard and planned loads and export the coordination history.

Each simulated minute a single CP-SAT model allocates work across eligible sites with a 150 ms solve budget. It rewards completed moves, priority, service across sites and time waiting. Each site can process up to a cumulative tenth of its plan per minute for the first ten minutes. Shared capacity can extend completion beyond the earliest estimate. Meetings share handling resources only. Cargo moves between trucks at the same site.

Handled counts crew work. Transferred counts actual package handoffs. When full trucks need a simultaneous swap, staged work carries forward until both loads fit. Only committed batches change custody. A package moved twice counts twice. Delivery still requires unloading at the destination.

While a membership revision is pending, only that meeting pauses. A successful revision starts a new service window after the revised group assembles, discarding unused staging credit. A failed review resumes the existing plan. Cancellation preserves completed transfers. Site rescheduling remains unavailable during active exchanges.
