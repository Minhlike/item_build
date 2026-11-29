# Model Card — Thane Intelligence Engine Pilot ML (`pilot_v1`)

- **Patch**: `vn-2026-11-26` (`2026-11-27`)
- **Seed**: `42`
- **Dataset Provenance**: `Dataset_A_C_knowledge_and_surrogate_simulator` (synthetic surrogate labels only; **not** real match outcomes)
- **Split Design**: Grouped by enemy composition (`train`=120 groups, `val`=30, `test_unseen_lineups`=36, `test_heldout_heroes`=30, `test_partial_lineups`=24). Zero-shot held-out heroes (12) and all 8 golden regression cases are strictly excluded from train/val.
- **Trained Models**:
  - `LightGBMRanker` (`11.17 KB`) — Unseen NDCG@3: `0.902`, Held-out Hero NDCG@3: `0.9287`
  - `CatBoostRanker` (`65.48 KB`) — Unseen NDCG@3: `0.8894`, Held-out Hero NDCG@3: `0.8607`
  - `PyTorchPairwiseMLP` (`9409` params, exported NumPy JSON `202.37 KB`) — Unseen NDCG@3: `0.7097`, Held-out Hero NDCG@3: `0.7262`
- **Baseline & Reference**:
  - `RuleBasedBaseline` — Unseen NDCG@3: `0.5087`
  - `PureOptimizer` (reference oracle on Dataset C) — Unseen NDCG@3: `1.0`
- **Production Policy**: `PureOptimizer` remains the default production ranker until Dataset D/E (practice-verified & real match logs) are collected.
