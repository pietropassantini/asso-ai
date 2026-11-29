# Backlog — ASSO AI Championship

Source of truth: `docs/PRD.md` §4. Statuses: `TODO → IN_PROGRESS →
WAITING_INDEPENDENT_REVIEW → APPROVED → DONE`; `BLOCKED` on impediment.
Each step ships `reports/<step>.md`; only APPROVED steps are merged.

| Step | Title | Checkpoint | Depends on | Status |
|------|-------|-----------|------------|--------|
| P00 | Bootstrap e sanificazione | CP00 | — | APPROVED |
| P01 | Regolamento e specifiche | CP01 | 00 | WAITING_INDEPENDENT_REVIEW |
| P02 | Engine | CP02 | 01 | TODO |
| P03 | Protocol e SDK | CP03 | 02 | TODO |
| P04 | Baseline | CP04 | 03 | TODO |
| P05 | Runtime e formato | CP05 | 03 | TODO |
| P06 | CLI e server | CP06 | 04, 05 | TODO |
| P07 | Dataset e training supervisato | CP07 | 04, 05 | TODO |
| P08 | Reinforcement learning | CP08 | 07 | TODO |
| P09 | Self-play e cooperazione | CP09 | 08 | TODO |
| P10 | Bench ufficiale | CP10 | 04, 05, 09 | TODO |
| P11 | Arena backend | CP11 | 10 | TODO |
| P12 | Arena UI | CP12 | 11 | TODO |
| P13 | Infrastruttura e laboratori | CP13 | 07, 11 | TODO |
| P14 | Academy: giornate 1–5 | CP14 | 07, 13 | TODO |
| P15 | Academy: giornate 6–10 | CP15 | 09, 10, 13, 14 | TODO |
| P16 | Validazione integrata | CP16 | 12, 15 | TODO |
| P17 | Pilot didattico | CP17 | 16 | TODO |
| P18 | Release Course Ready | CP18 | 17 | TODO |

Note P01 (2026-11-29): la review indipendente `docs/review/P01-rules.md` ha
giudicato FAIL (rilievi B1–B6); la rilavorazione dello step ha corretto tutti
i rilievi. **Gate esperto attraversato il 2026-11-29 (ADR-0003):** fixture
APPROVATE e `rules_version` congelata a `scopone-0.1.0`. Lo stato resta
`WAITING_INDEPENDENT_REVIEW` in attesa del re-check del revisore (PASS)
prima di APPROVED e merge. Nessun merge su `main`.
