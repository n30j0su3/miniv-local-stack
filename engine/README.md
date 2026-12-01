# MiniV engine — TurboQuant fork + MiniV patch series

The inference engine is [TheTom/llama-cpp-turboquant](https://github.com/TheTom/llama-cpp-turboquant) (llama.cpp
with TurboQuant KV-cache quantization: `--cache-type-k turbo4 --cache-type-v turbo3`, `--cache-reuse`,
multi-model presets via `--models-preset`, reasoning budget, MTP draft decoding) pinned at commit
`fca3093c9e6544476bbb2a139a25e17dd63627e1`, plus five patches that make it behave as a **production router**
for agent workloads. The installer clones, applies and builds them (`engine/build.sh` does the same standalone).

## Patch series (`engine/patches/`, applied in order with `git am`)

| # | Patch | Why it exists |
|---|-------|---------------|
| 1 | `0001-Add-parallel-decision-endpoint-to-TurboQuant-server.patch` | Adds `--decision-seqs N`: a parallel *decision* endpoint (JSON-schema-constrained outputs, schemas in `router/jev-schemas/`) so a caller can request several independent structured decisions in one pass. |
| 2 | `0002-Fix-decision-output-reservation-for-normal-slot.patch` | Decision requests must not reserve output space of a normal chat slot (context accounting). |
| 3 | `0003-server-never-LRU-evict-a-model-that-is-still-loading.patch` | With `--models-max 1`, a second request arriving during a model load used to evict the model that was *still loading* → `EngineDied`/dead starts. Loading models are now exempt from LRU eviction. |
| 4 | `0004-server-503-retryable-when-models_max-blocks-a-switch.patch` | When `models_max` blocks a model switch, the server answers **503 Retry-After** instead of queueing forever or 500. Clients (Pi/Hermes) retry cleanly. |
| 5 | `0005-server-protect-active-streams-from-LRU-eviction.patch` | A model with an **active stream** is never the LRU victim. Before this, a long agent session could lose its model (and its prompt cache) to a short external request. |

Keep them as a series on top of the pinned upstream commit (not a squashed fork) so each change can be
re-reviewed and rebased when upstream moves.

## Build flags (production, measured on the reference host)

```
-DCMAKE_BUILD_TYPE=Release -DGGML_VULKAN=ON -DGGML_AVX=OFF -DGGML_AVX2=OFF -DGGML_AVX512=OFF
-DGGML_NATIVE=ON -DLLAMA_CURL=OFF -DLLAMA_BUILD_UI=ON -DLLAMA_USE_PREBUILT_UI=ON
```

* Vulkan backend (RADV on AMD; works on any Vulkan 1.3+ driver). The AVX family is OFF on purpose: with Vulkan
  carrying the MoE kernels this measured better on the reference host than the AVX-tuned CPU kernels.
* `LLAMA_CURL=OFF`: no model downloads from the server; models are files you place yourself.
* `LLAMA_USE_PREBUILT_UI=ON`: the web UI is embedded in the binary (no `--path` needed).
* Output: `build-vulkan/bin/llama-server` + `libggml*.so` in the same directory — keep them together; the
  launcher `bin/llama-server-miniv` sets `LD_LIBRARY_PATH` accordingly.

Verify after building: `build-vulkan/bin/llama-server --version` and `llama-server --help | grep -E "decision-seqs|cache-ram|models-preset"`.

## TurboQuant cache settings used by the presets

* `--cache-type-k turbo4 --cache-type-v turbo3`: the fork's TurboQuant quantized KV-cache presets. This is what
  makes 128K context fit in unified memory; validate per model (perplexity + needle gates) as the recipes do.
* `--cache-reuse 256`: KV-cache reuse setting of the fork (prompt-cache reuse across turns).
* `--cache-ram 4096`: MiB of prompt-cache entries kept in RAM for reuse. Rule of thumb from the audit: a 105K-token
  prompt of a 35B model ≈ 519 MiB per entry, so 2048 MiB held only ~3 entries and external 1–15K requests evicted
  the long-session entry → `cacheRead=0` and multi-minute re-prefills. 4096 MiB removed that eviction class.
* `--models-max 1 --parallel 1`: one big model resident at a time (unified memory is the constraint).
* `--spec-type draft-mtp --spec-draft-n-max 2 --spec-draft-n-min 1`: MTP draft decoding for MoE models that ship MTP tensors.

## Upstream

Upstream project: `TheTom/llama-cpp-turboquant` (MIT, as llama.cpp). Check the upstream license before
redistributing builds; this repository only ships patches and build scripts.
