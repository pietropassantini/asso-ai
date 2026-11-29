# ADR-0002 — License selection

Status: Accepted
Date: 2026-11-29 (human sign-off)

## Context

P00 creates the LICENSE file. The PRD (§7) lists license compliance of
card/image/dataset assets as a risk to resolve, but does not specify a code
license. The repository is a professional course (open teaching materials +
code), and no asset is licensed yet.

## Decision

- Code (everything added to this repository): MIT — permissive, industry
  standard for open education and tooling; simple to redistribute inside the
  course and compatible with permissive deps.
- Non-code course materials (Academy lesson.md, dispense, notebook, quiz,
  etc.): default stance is CC BY 4.0 — the PRD teaching texts are meant to be
  re-usable and re-attributable, which suits educational material better than
  a code license. This must be restated explicitly in each script/asset once
  they are added, never inherited silently.
- Assets (card images, diagrams, datasets, third-party content): not yet
  added; the current rule is "original or verified-licensed; attribute
  correctly" (PRD §7). CC BY 4.0 covers our original text, never our sourced
  assets, which retain their upstream licenses.

## Alternatives considered

- Apache-2.0: more formal patent grant; heavier for a small educational repo,
  and not needed by the course's audience. Not chosen.
- GPL-family: incompatible with typical course-tooling expectations here.
  Rejected.
- Single CC BY 4.0 for everything: CC BY 4.0 is not a software license and
  has no well-defined code semantics; rejected for code.

## Consequences

- License of each file is traceable from the repo root; no blanket-license
  ambiguity.
- A change to the license requires an ADR + human approval (scope/threshold).

## Notes

- **Human sign-off (2026-11-29):** the owner confirmed ADR-0002 — MIT for code
  and CC BY 4.0 for original educational materials. Decision accepted,
  status Accepted.
- License of each repository file follows this ADR: code → MIT (`LICENSE`);
  Academy course materials (lesson.md, dispense, notebook, quiz, etc.) →
  CC BY 4.0, restated explicitly in each asset once added.
- Any future change requires a new ADR + human approval.
