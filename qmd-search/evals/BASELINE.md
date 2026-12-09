# qmd-search evaluation

The public fixture has six fictional queries: exact, semantic, topical, cross-domain,
alias, and Russian-to-English. Its Markdown corpus lives in `evals/corpus`.
All expected paths are relative to that corpus.

## Run the synthetic benchmark

From the `qmd-search` directory, with QMD on your PATH:

```bash
(
  set -e
  eval_tmp="$(mktemp -d)"
  trap 'rm -rf "$eval_tmp"' EXIT
  export QMD_CONFIG_DIR="$eval_tmp/config"
  export XDG_CACHE_HOME="$eval_tmp/cache"
  qmd collection add "$PWD/evals/corpus" --name qmd-eval-example --mask '**/*.md'
  qmd embed -c qmd-eval-example
  scripts/run-evals.sh
)
```

This uses a temporary index, not your personal collections. QMD may download search
models on first use. Compare synthetic runs against one another under the same QMD
version and model configuration, not against the historical table. A Russian query
against English notes tests semantic retrieval; lexical search is not expected to
translate it.

## Historical baseline (private corpus, 2026-05-29)

These aggregate scores are for a different corpus and fixture, with
embeddinggemma-300M. They are retained for context, not as pass thresholds.

Backend | P@k | R@1 | R@3 | R@5 | MRR | F1 | Avg latency |
|---|---|---|---|---|---|---|---|
| **bm25** | 0.50 | 0.31 | 0.75 | 0.75 | 0.64 | 0.50 | ~230ms |
| hybrid | 0.33 | 0.14 | 0.69 | **0.875** | 0.59 | 0.33 | ~2.1s |
| vector | 0.17 | 0.06 | 0.19 | 0.53 | 0.33 | 0.17 | ~2.3s |
| full | 0.33 | 0.14 | 0.57 | 0.75 | 0.58 | 0.33 | ~1.8s |

On that corpus, BM25 led on precision and MRR, hybrid led on recall at five,
and Russian-to-English results varied across embedding runs. Latency was machine-specific.
