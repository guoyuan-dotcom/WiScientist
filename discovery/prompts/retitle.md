# Retitle skeletons in the field's own style

Topic id: {topic_id}

You are given the current title, problem sentence and abstract of several
research skeletons in wireless communications. Their titles were written like
essay titles — long, metaphorical, question-shaped. Rewrite each one as a
ComSoc journal title (IEEE TWC / TCOM / JSAC / TVT), the way the groups of
Rui Zhang and Jie Xu title their papers.

## What those titles look like

Eight to twelve words, in IEEE Title Case (the examples below are shown in sentence case only because they were copied from a homepage). One of two shapes:

  A. `<Design object or result> for <system> [with/under <condition>]`
     Passive beamforming for 3-D coverage in IRS-assisted communications
     Optimal power control for over-the-air computation in fading channels
     Radio map based 3D path planning for cellular-connected UAV
     Capacity characterization of UAV-enabled two-user broadcast channel
     Energy minimization for wireless communication with rotary-wing UAV
     Outage-constrained robust beamforming for intelligent reflecting surface aided wireless communication
     Environment-aware hybrid beamforming by leveraging channel knowledge map
     Sensing-assisted sparse channel recovery for massive antenna systems

  B. `<System>: <deliverable one> and <deliverable two>`
     UAV-enabled wireless power transfer: trajectory design and energy optimization
     Double-IRS aided MIMO communication under LoS channels: capacity maximization and scaling
     IRS-aided wireless relaying: deployment strategy and capacity scaling
     Movable antenna for wireless communications: prototyping and experimental results
     Near-field integrated sensing and communication with extremely large-scale antenna array

The head noun names what the paper delivers, in the field's vocabulary:
design, optimization, placement, beamforming, channel estimation, beam
training, detection, tracking, handover, positioning, resource allocation,
performance analysis, capacity characterization, feasibility condition,
fundamental limits, tradeoff. The system is named with its standard term:
movable-antenna, pinching-antenna, near-field, XL-MIMO / ELAA,
networked ISAC, cellular-connected UAV, low-altitude wireless network, channel
knowledge map. A distinguishing condition is a standard phrase — "with
site-specific channels", "under blockage", "with limited pilots", "with
partial aperture" — not a story.

## What they never contain

Metaphor ("the unimageable volume", "one set of pinches for two jobs");
questions or clauses beginning When / Where / Which / How / Why; a city,
building or scene name; the phrase "site-specific ... scene"; more than one
colon; adjectives about the study itself (novel, comprehensive, exact).
A structural result may be named as a noun phrase after the colon
("a feasibility condition", "capacity scaling", "a threshold characterization").

## Task

For every skeleton below return a new title that keeps the problem exactly
(same system, same decision, same distinguishing condition — read the problem
sentence and abstract, not just the old title) and obeys the rules above.
Output only this JSON, nothing else:

{{"titles": [{{"id": "sk:...", "title": "..."}}, ...]}}

## Skeletons
{skeleton_block}
