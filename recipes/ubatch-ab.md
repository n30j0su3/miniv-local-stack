# `ubatch-ab` — A/B de `-ub 512` vs `1024` (lane de chat, `llama-bench`)

Pregunta: con `batch 2048`, ¿conviene `ubatch 1024` (receta del MoE por defecto) o `ubatch 512` en la lane de chat
dense? Se midió con `llama-bench` en la propia lane (dos ramas, misma sesión, `-fa on`).

## Resultado (`cmp_summary-ubbench-inkling.json`, 2026-11-30T04:45:21Z)

| Test | `-ub 512` (tok/s ± sd) | `-ub 1024` (tok/s ± sd) | Δ |
|---|---|---|---|
| pp4096 (prefill) | **309.44 ± 0.95** | 291.74 ± 0.75 | **+6.1 %** |
| pp8192 (prefill) | **280.29 ± 0.02** | 267.27 ± 0.02 | **+4.9 %** |

Decisión: **`-ub 512` para la lane de chat**. El MoE por defecto conserva `ub=1024` (no se midió el A/B en ese modelo;
no extrapolar).

## Por qué se guarda este recibo
La ventana de benchmark terminó `rc=1` aunque el bench se ejecutó bien (`ExecMainStatus=0`): `cmp_window.sh` deriva el
resultado **solo** de `cmp_summary-<tag>.json`, y la fase custom no lo escribía. El summary se generó *post-hoc* desde
el output (`finalized_post_hoc` con la causa) y el harness ahora lo escribe siempre. Regla: una fase custom debe
producir su propio `cmp_summary`; `finished=ok` solo si ambas ramas tienen filas.

## Cómo reproducirlo
```bash
# en la lane (o cualquier llama-server parado), con el runtime del engine:
E=__MINIV_STACK_HOME__/engine/src/build-vulkan/bin
for ub in 512 1024; do
  $E/llama-bench -m <gguf> -ngl 99 -b 2048 -ub $ub -fa 1 -ctk turbo4 -ctv turbo3 -p 4096,8192 -n 0 -r 3 2>/dev/null | grep -E "^(\| pp|pp)"
done
```
