# Independent review — P08 (Reinforcement learning)

| Field | Value |
|---|---|
| Reviewer | Codex, independent reviewer; authored none of the implementation |
| Step / checkpoint | P08 / CP08 |
| Branch | `p08-rl` |
| Reviewed HEAD | `62c53d97dd41175a7b0511f8b56ee8e6d0ed980d` |
| Implementation | `6865c3f`; evidence `535a797` / `62c53d9` |
| Base main | `207f17b` (P07 approved/merged; ADR-0009 Accepted) |
| Date | 2026-12-01 |

## Verdict

- [x] **PASS — no blocking findings in the reviewed P08 reference path**
- [ ] FAIL
- [ ] WAITING_INDEPENDENT_REVIEW (re-check)

The DQN reference path implements candidate-action Q-scoring, per-seat
transitions, terminal team reward, replay, target network updates, export
and contained baseline comparisons. The full suite, independent transition
and autograd probes, and complete three-seed/repeat reference run pass.
Three non-blocking notes concern training-role coverage, defensive ownership
of manually constructed replay items, and epsilon schedule documentation.

This PASS assesses implementation/CP08, not playing strength. No
implementation change, ADR acceptance, P08 approval or merge was performed.
ADR-0010 remains Proposed pending human sign-off.

## Independently repeated evidence

- [x] Read AGENTS.md, PRD §2/§3/P08 and CP08, accepted P07/runtime contracts,
  proposed ADR-0010, P08 step/report/reference artifacts, new modules/tests
  and the additive NumPy backprop/CLI changes.
- [x] Scope: 22 changed paths confined to lab, tests, P08 experiment/evidence,
  documentation and README. No dependency, engine, protocol, SDK, runtime or
  P09/P10 implementation change. Three exported models and their run logs
  are committed as original reference artifacts.
- [x] Same exact-pinned Linux Python 3.12.14 venv as P07, including optional
  torch 2.15.0+cpu for inherited tests and the independent gradient oracle.
  P08 implementation itself imports no torch and adds no dependency.
- [x] Full tests/math/reference run with
  `OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1`.

  | Command / check | Result |
  |---|---|
  | `.venv/bin/python -m pytest` | **869 passed, 4 skipped in 160.25s** |
  | `.venv/bin/python -m ruff check .` | All checks passed! |
  | `.venv/bin/python -m ruff format --check .` | 111 files already formatted |
  | `.venv/bin/python -m mypy` | Success: no issues found in 108 source files |
  | `.venv/bin/python -m pip check` | No broken requirements found |
  | `git diff --check origin/main...HEAD` | Clean |
  | Independent credential-pattern scan | **174 tracked files, no matches** |

  Four expected Linux platform skips are inherited strict-mode rejection
  cases for other platforms. P08's 71 tests and Linux strict paths execute.
  The implementer's disclosed, pre-existing 50 ms diagnostic comparison
  timing test passed in this independent full run; no unrelated test was
  changed or tolerance relaxed.
- [x] Exact-HEAD CI independently verified through GitHub API:
  [run 46623012222](https://github.com/pietropassantini/asso-ai/actions/runs/46623012222),
  SHA `62c53d97dd41175a7b0511f8b56ee8e6d0ed980d`, success. Quality Python
  3.12/3.14, Secret scan and Dependency inventory all succeeded; every
  inspected step succeeded. This is newer than the report's run on
  `535a797`. The local bounded scan checked private-key headers, common
  GitHub/AWS/OpenAI/Slack credential patterns and credential-bearing HTTP
  URLs; the gitleaks evidence is the separately verified CI job.
- [x] For all three committed `.asso`/`.rl.json` pairs: recomputed each log's
  numerical digest, decoded ONNX initializer weights and recomputed their
  weights digest, and checked each package's SHA-256 against the committed
  reference JSON. **All three match throughout.** Reference JSON SHA-256:
  `6bf1735582875db2866bb831ada436c12d53b3a074c4557ff416475940faa482`,
  matching the report's committed-LF identity.

## Independent transition and numerical checks

An independent eight-episode run (gamma 0.8, small network, frozen Classic,
separate evaluation seeds) captured engine hand records and replay inserts.
For every training action, the reviewer replayed the actual action log from
the deal, rebuilt the acting-seat observation and re-encoded the candidates.
All **160 stored transitions** matched the chosen action row, the same
seat's next observation at move +4, and the final hand-point difference.
Each episode stored exactly 20 learner transitions and two terminal rewards;
no opponent transition was stored. Terminal rewards matched for both
partners; non-terminal rewards were zero.

The TD target and Huber/SGD update were also compared independently with
PyTorch autograd on identical online/target weights, variable-size next-action
sets and a batch mixing live/terminal transitions. The oracle computes each
next-state maximum separately; target values are detached. Tests used gamma
0.8, Huber delta 0.6 and SGD learning rate 0.03:

| Activation | Loss absolute difference | Maximum updated-weight absolute difference |
|---|---:|---:|
| ReLU | 3.70e-08 | 2.98e-08 |
| Tanh | 1.83e-08 | 1.49e-08 |
| Sigmoid | 2.21e-08 | 7.45e-09 |
| Leaky ReLU | 4.77e-08 | 0 |

All weight/bias comparisons passed `atol=2e-6, rtol=2e-4`; loss differences
were below 2e-6. The submitted finite-difference, target sync, immutable
factory snapshot, seeded replay, exported-policy action-log parity and
contained-comparison tests also execute and pass.

## Complete independent CP08 reference run

The default reference script was copied outside the checkout, preserving
committed evidence and model bytes. It ran the full **600 episodes** for
training seeds **0,1,2**, then repeated seed 0. The sibling P07 package was
copied from the reviewer's previously regenerated and validated P07 artifact
for the optional trusted-own-package comparison. No supplied third-party
model was executed in-process.

All three runs completed 600 episodes, each with **12,000 transitions,
4,704 updates and 94 target synchronizations**, without early stop. Training
elapsed times were **43.03 s / 43.57 s / 37.51 s** for seeds 0/1/2; the
seed-0 repeat took **38.41 s** on this host. These timings are descriptive
and excluded from identity.

For **all three seeds**, the independent numerical run digest and weights
digest are **identical to the committed reference**. Repeating seed 0 again
produced identical run/weight digests:

- Run: `e64752cf1d17746edf6354a48acd34b88ac50e71cb2cac4267061c9225fa9521`.
- Weights: `475adb201f6d0d623029f9f21e5345f61c6cd8d1a6a642a10e9be17f3be0031e`.

Every exported package passed strict Linux runtime validation and legal-play
conformance (**4 hands / 160 decisions per model**). The archive files differ
from the Windows-generated reference at the ZIP compression-byte level;
the reviewer unpacked each pair and confirmed that **every member is byte-
identical** (`model.onnx`, manifest, model card and checksums). The differing
compressed sizes do not change the model/artifact contents; no cross-zlib
archive-byte identity is inferred.

The three-seed final in-training evaluation summary matches the submission:
mean **-0.708333**, sample standard deviation **0.206305**, range
**[-0.890625, -0.484375]** against Classic. The optional paired comparison
against the reproduced P07 supervised model also matches **23/3/38**, mean
difference **-1.609375**, using the explicitly trusted-own-package helper.

### Development results reproduced

Each comparison below uses 32 development deals / 64 paired hands, separate
from training deals and in-training evaluation seeds. On this Linux host
the public package comparisons execute in **strict isolated workers**.

| Training seed | Final in-training eval vs Classic | Random comparison mean difference | Greedy comparison mean difference | Classic comparison mean difference |
|---|---:|---:|---:|---:|
| 0 | -0.750000 | +4.625000 | -0.281250 | -1.171875 |
| 1 | -0.484375 | +4.718750 | -2.140625 | -0.406250 |
| 2 | -0.890625 | +4.968750 | -1.265625 | -1.109375 |

These match the submitted development curves/outcomes. They do not establish
superiority over Classic/Greedy or the supervised model, and are not the P10
protocol. Initial/final evaluations are descriptive; no model-strength or
statistical improvement certification is attached to this PASS.

## CP08 assessment

| Requirement | Assessment |
|---|---|
| Candidate-action DQN and runtime export | PASS; same canonical scoring/tie-break; export and policy parity exercised. |
| Same-agent turn transitions | PASS; 160 independent replay-derived transitions verified across 8 episodes. |
| Team reward | PASS; final point difference shared by partners, zero on live steps. |
| Replay, target network, Huber/SGD | PASS; source inspection, seeded tests and independent autograd update check. |
| Reproducible CPU training / at least 3 seeds | PASS; full three-seed reference and repeat completed. |
| Quality/timing reporting | PASS; logs/artifacts/digests checked and measurements independently repeated. |
| No unsupported improvement claim | PASS; development-only disclaimers present; P09/P10 scope remains deferred. |

## Findings

### Blocking findings

None identified in the reviewed reference training/export/comparison path.

### N1 — non-blocking: learner-team alternation is coupled to the lead position

`train_dqn` selects team A on odd episodes and team B on even episodes while
`deal_hand(..., hand_number=episode)` rotates the dealer on the same cycle.
The resulting learner team **always leads the hand**. The independent
eight-episode audit confirmed `learner_leads == [True] * 8`; absolute seats
rotate, but relative training roles remain first/third to act. The paired
evaluation covers both orientations, so it also tests an untrained relative
role. This is a training-distribution limitation, not illegal play or a
failure of the stated CP08 mechanics.

Record this limitation explicitly in ADR-0010/report and consider independent
counterbalancing of learner-team/dealer schedules as a learner experiment or
future revision. If the reference schedule changes, update its contract and
regenerate training artifacts; the existing results must not be reinterpreted
as balanced-role training. The human can accept the current limited
reference schedule without blocking P08's teaching objective.

### N2 — non-blocking: direct replay API does not enforce its readonly ownership claim

`seat_transitions` freezes arrays correctly in the actual trainer path.
However, public `Transition(...)` accepts caller-owned writable arrays, and
`ReplayBuffer.add` stores the same object without taking a snapshot. A
bounded independent probe added such a transition, mutated the original
`state_row[0]` and `next_rows[0,0]`, and sampled it again: the stored values
changed to **123/456**, with `writeable=True`. This contradicts the broad
"stored experience can never be mutated" documentation for manually created
transitions, but does not affect the verified reference path using
`seat_transitions`.

Prefer defensive detached readonly arrays at the transition/buffer boundary,
or explicitly restrict/document the raw API's ownership contract. Add a
caller-mutation regression if strengthening it; freezing a shared view alone
is not an ownership guarantee.

### N3 — non-blocking: epsilon end boundary differs from the docstring

`DqnConfig.epsilon` documents "end from decay on", but its progress is
`(episode - 1) / epsilon_decay_episodes`. For the default 400:
`epsilon(400) == 0.052375`, and the final `0.05` starts at episode **401**.
The current training curves accurately reflect this implementation.
Clarify whether the parameter counts decay intervals or the last decay
episode and pin that boundary in a test. Updating documentation can preserve
the current reference; changing the formula requires regenerating the
versioned evidence.

## Review / merge gate

- [x] Independent technical review PASS on submitted HEAD `62c53d9`.
- [x] CP08 full CPU / three-seed / repeat / artifact evidence independently reproduced.
- [ ] N1–N3 explicitly dispositioned (fix or accept as documented non-blocking limits).
- [ ] Human sign-off on ADR-0010 transition/reward/trainer/evaluation contracts.
- [ ] P08 APPROVED, followed by merge only after required gates.

No code, dependency, contract approval or merge change was made by the
reviewer. ADR-0010 remains Proposed; P08 remains WAITING_INDEPENDENT_REVIEW
pending the human gate. This PASS carries no strength claim.

## Reproducible independent audit/math/note probes

Save the following outside the repository and run from its root using the
dev+lab venv (`torch` is only the independent gradient oracle):

```bash
OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 PYTHONPATH=src \
  .venv/bin/python /absolute/path/reviewer_p08_probes.py
```

```python
import dataclasses,hashlib
from unittest.mock import patch
import numpy as np
import torch
from asso.engine import deal_hand,finish_hand,apply_action,team_of_position,state_digest
from asso.protocol import observe,PublicMove,parse_action_id
from asso.sdk import BaselineRandom,MultiAgentAdapter,encode_batch
from asso.lab import DqnConfig,train_dqn,NumPyMlp,MlpSpec,ReplayBuffer,Transition
from asso.lab import dqn as D
from asso.lab.torch_train import torch_mlp_from_layers

config=DqnConfig(episodes=8,hidden=(8,),buffer_capacity=128,warmup_transitions=16,batch_transitions=8,updates_per_episode=2,target_sync_updates=3,eval_every=4,eval_seeds=(800,801),deal_seed_base=12000,gamma=.8)
records=[];transitions=[];play=MultiAgentAdapter.play_hand;add=ReplayBuffer.add

def capture_play(self,state):
 r=play(self,state);records.append(r);return r

def capture_add(self,t):
 transitions.append(t);return add(self,t)

with patch.object(MultiAgentAdapter,'play_hand',capture_play),patch.object(ReplayBuffer,'add',capture_add):
 result=train_dqn(config)
role_teams=[]
for episode in result.episodes:
 initial=deal_hand(BaselineRandom(episode.deal_seed),hand_number=episode.episode)
 matching=[r for r in records if state_digest(r.initial_state)==state_digest(initial)]
 assert len(matching)==1
 record=matching[0];state=initial;history=[];expected={}
 for action_id in record.action_ids:
  seat=state.hand.turn;obs=observe(state,seat,history);encoded=encode_batch(obs)
  expected[(seat,obs.move_number)]=(np.array(encoded.rows,dtype=np.float32),encoded.action_ids.index(action_id))
  step=apply_action(state,parse_action_id(action_id));history.append(PublicMove.from_event(step.event));state=step.state
 points=finish_hand(state).score.hand_points;mine=0 if episode.learner_team=='team_a' else 1;reward=points[mine]-points[1-mine]
 batch=[t for t in transitions if t.episode==episode.episode]
 assert len(batch)==20 and len([t for t in batch if t.done])==2
 for t in batch:
  assert team_of_position(t.seat)==episode.learner_team
  rows,idx=expected[(t.seat,t.move_number)];assert np.array_equal(t.state_row,rows[idx])
  if t.done:assert t.reward==reward and t.next_rows is None
  else:assert t.reward==0 and np.array_equal(t.next_rows,expected[(t.seat,t.move_number+4)][0])
 role_teams.append(team_of_position(initial.hand.turn)==episode.learner_team)
print('INDEPENDENT_TRACE_AUDIT',len(result.episodes),len(transitions),'same-seat/reward/rows PASS','learner_leads',role_teams,flush=True)

rng=np.random.default_rng(42)
for activation in ['relu','tanh','sigmoid','leaky_relu']:
 spec=MlpSpec(hidden=(8,4),activation=activation);net=NumPyMlp.initialize(spec,seed=12);target=NumPyMlp.initialize(spec,seed=19)
 batch=[]
 for i in range(4):
  terminal=i>=2
  batch.append(Transition(episode=1,seat=1,move_number=37 if terminal else 1,state_row=rng.normal(size=257).astype(np.float32),reward=float(i-1) if terminal else 0.,next_rows=None if terminal else rng.normal(size=(i+2,257)).astype(np.float32),done=terminal))
 module=torch_mlp_from_layers(net.layers(),spec);tm=torch_mlp_from_layers(target.layers(),spec)
 ys=[]
 with torch.no_grad():
  for t in batch:ys.append(float(t.reward) if t.done else .8*float(tm(torch.from_numpy(t.next_rows)).max()))
 states=torch.from_numpy(np.stack([t.state_row for t in batch]));res=module(states)-torch.tensor(ys,dtype=torch.float32)
 delta=.6;absres=res.abs();loss=torch.where(absres<=delta,.5*res*res,delta*(absres-.5*delta)).mean();loss.backward()
 before=net.layers();got=D.dqn_update(net,target,batch,gamma=.8,learning_rate=.03,huber_delta=delta)
 worst=0.
 for (oldw,oldb),(w,b),layer in zip(before,net.layers(),module.layers_module):
  ew=oldw-.03*layer.weight.grad.numpy().T;eb=oldb-.03*layer.bias.grad.numpy()
  assert np.allclose(w,ew,atol=2e-6,rtol=2e-4);assert np.allclose(b,eb,atol=2e-6,rtol=2e-4)
  worst=max(worst,float(np.max(np.abs(w-ew))))
 assert abs(got-float(loss.detach()))<2e-6
 print('TD_HUBER_AUTOGRAD',activation,'loss_abs',abs(got-float(loss.detach())),'weight_abs',worst,flush=True)

row=np.zeros(257,dtype=np.float32);nextrows=np.ones((2,257),dtype=np.float32)
t=Transition(episode=1,seat=1,move_number=1,state_row=row,reward=0.,next_rows=nextrows,done=False)
buf=ReplayBuffer(4,257);buf.add(t);row[0]=123.;nextrows[0,0]=456.;stored=buf.sample(np.random.default_rng(0),1)[0]
print('DIRECT_REPLAY_INPUT_ALIASES',stored.state_row[0],stored.next_rows[0,0],stored.state_row.flags.writeable,flush=True)
print('EPSILON_DECAY_BOUNDARY',config.epsilon_decay_episodes,config.epsilon(config.epsilon_decay_episodes),config.epsilon(config.epsilon_decay_episodes+1),flush=True)
```
