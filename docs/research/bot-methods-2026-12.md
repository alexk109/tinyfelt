# Poker bot research brief (NLHE, 6-max and heads-up)

Scope note: searches were run once per topic with limited follow-up, so this is a survey, not an exhaustive review. "Unverified" marks claims I did not confirm from a primary source.

## What's new since Pluribus (2019)

- **Multiway still has no open, validated solver.** Pluribus was never released; its developers withheld the code over cheating concerns ([Wikipedia](https://en.wikipedia.org/wiki/Pluribus_(poker_bot))). Searches found no 2023–2026 open multiway NLHE solver or peer-reviewed Pluribus follow-up. Community reimplementations exist on GitHub, but quality is unverified.
- **Commercial multiway is now product-level news.** GTO Wizard added 3-way postflop solving in Aug 2025 ([PokerNews](https://www.pokernews.com/news/2025/08/gto-wizard-becomes-even-more-powerful-3-way-postflop-spots-49408.htm)) and multiway preflop for up to nine players in early 2026 ([PokerNews](https://www.pokernews.com/news/2026/02/gto-wizard-launches-multiway-preflop-solver-50550.htm)). Cloud-based; the algorithm is not described. Unverified: whether the solver is CFR-based.
- **Yi & Yi (Sep 2025)**, [arXiv:2509.23747](https://arxiv.org/abs/2509.23747): CFR-based, converges to a GTO-like baseline, then adapts to opponents. Abstract claims that CFR is "strongest in most multi-way situations". I read only the abstract; no numbers, baselines or compute were checked.
- **Safe exploitation** has a 2022 NeurIPS real-time search method, Safe Exploitation Search ([NeurIPS 2022](https://proceedings.neurips.cc/paper_files/paper/2022/file/b12a1d1014e952e676f5d6931d03241a-Paper-Conference.pdf)), and continual depth-limited restricted Nash response ([arXiv:2112.12594](https://arxiv.org/abs/2112.12594)).

## Methods table

| Method | Year | Players | Compute reported | Open source? | Fit for us |
|---|---|---|---|---|---|
| Pluribus (blueprint MCCFR + depth-limited search) | 2019 | 6 | Not verified here | No | Reference design only |
| AlphaHoldem (end-to-end RL, pseudo-siamese net) | 2022 (AAAI) | HU | 3 days on one PC; ~2.9 ms/decision on one GPU ([AAAI](https://ojs.aaai.org/index.php/AAAI/article/view/20394)) | Released hand-history data; code unverified | Good fast HU fallback if reproducible |
| ReBeL | 2020 | HU | Large; not verified | Meta release, unverified | Too heavy for us |
| Student of Games | 2021 / Science Advances 2023 | HU, perfect-info games | Large; not verified | Not verified | Too heavy for us |
| DREAM / ESCHER (model-free regret RL) | 2020 / 2022 | Small games, dark chess | Not verified | Not verified | Research interest; a third-party paper ([arXiv:2305.17327](https://arxiv.org/pdf/2305.17327)) shows mixed results against each other |
| DeepStack value nets (solver-label distillation) | 2017 | HU | 1M solved flop spots, 1,000 clusters ([arXiv:1701.01724](https://arxiv.org/pdf/1701.01724)) | No | Closest precedent for our design |
| Solver-labelled distillation (MDT) | 2026 | HU postflop | 250M+ solver labels from a commercial solver ([arXiv:2608.06741](https://arxiv.org/pdf/2608.06741)) | Not verified | Shows the label-scale idea |
| PokerBench (LLM benchmark, 11k spots) | 2025 (AAAI) | HU | Fine-tuned LLMs | Dataset/code, unverified | LLM-as-coach only |
| Restricted Nash / safe exploitation | 2007 / 2022 / 2023 | HU | Low | Not verified | Good fit for opponent modelling |
| Husky Hold'em (LLM-written bots, 6-player) | 2025 (NeurIPS) | 6 | Not applicable | Not verified | Benchmark only |

Deep CFR, RLCard and OpenSpiel were not searched; I have not included compute or licence details for them.

## Datasets

- **PHH format + Zenodo dataset** ([arXiv:2312.11753](https://arxiv.org/html/2312.11753v3), [Zenodo](https://zenodo.org/doi/10.5281/zenodo.10796885)): open PHH spec (MIT, per the spec), reference parser on PokerKit. Zenodo sample: about 21.6M NLHE hands from July 2009 scraped logs, 20.3 GB. **Licence of the scraped hands is unverified.** Also check the newer Zenodo version the search mentioned.
- **AlphaHoldem data** (history for AlphaHoldem, Slumbot and pros): released on GitHub per the paper. Licence unverified.
- **Pluribus hands:** not released.
- **Solver-output datasets:** none found as open downloads. You would generate these with your own Rust solver.
- **Hand histories from solver-labelled work** (see MDT above): not public.

## Ranked recommendations

1. **Distil your own solver outputs into a small value/policy net for heads-up.** This is the DeepStack-style route, and it uses hardware you already have. Inference cost is the main win for the 1 s slow-machine budget.
2. **Use PHH + PokerKit data as opponent priors and a sanity check.** This is cheap and licence-clean if you use the spec and your own generated data.
3. **Add restricted-Nash / safe-exploitation response on top of your blueprint.** The method is cheap to compute, and it lets you exploit fish without becoming exploitable.
4. **For multiway, keep the range heuristic, then test a small MCCFR on abstracted 3-player trees.** No open validated multiway solver exists, so the realistic path is your own abstraction. This is my judgement, not a finding.
5. **LLMs as coaches/explainers only.** PokerBench shows fine-tuned LLMs help on spot decisions but remain well below solver play, and a 2026 follow-up reports frontier models far below its baseline ([arXiv:2603.23660](https://arxiv.org/html/2603.23660)).

## Sources
- Pluribus status: https://en.wikipedia.org/wiki/Pluribus_(poker_bot)
- AlphaHoldem: https://ojs.aaai.org/index.php/AAAI/article/view/20394
- PHH: https://arxiv.org/html/2312.11753v3 ; https://zenodo.org/doi/10.5281/zenodo.10796885
- PokerBench: https://arxiv.org/pdf/2501.08328 ; GTO Wizard benchmark: https://arxiv.org/html/2603.23660
- Yi & Yi: https://arxiv.org/abs/2509.23747
- DREAM/ESCHER: https://arxiv.org/abs/2206.04122 ; https://arxiv.org/pdf/2305.17327
- DeepStack: https://arxiv.org/pdf/1701.01724
- MDT distillation: https://arxiv.org/pdf/2608.06741
- Safe exploitation: https://proceedings.neurips.cc/paper_files/paper/2022/file/b12a1d1014e952e676f5d6931d03241a-Paper-Conference.pdf ; https://arxiv.org/abs/2112.12594
- GTO Wizard multiway: https://www.pokernews.com/news/2025/08/gto-wizard-becomes-even-more-powerful-3-way-postflop-spots-49408.htm ; https://www.pokernews.com/news/2026/02/gto-wizard-launches-multiway-preflop-solver-50550.htm
