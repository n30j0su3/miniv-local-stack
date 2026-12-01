#!/usr/bin/env bash
# miniv-router-guard-verify.sh v2 — verifica el parche anti-desalojo de modelos en carga
# (commits ac044e33a + guard LRU + 503 retryable) en el router JEVOFOLK.
# DESTRUCTIVO PARA SESIONES alojadas en flash-next: suelta custodia y devuelve el control al router 9161.
# Ejecutar desde terminal externo. Veredito basado en el modelo que respondió, no en textos mágicos.
set -euo pipefail
if grep -q '__MINIV_STACK_HOME__' "$0" 2>/dev/null; then echo "refusing: this is the repo copy (unrendered tokens). Run the INSTALLED copy: <prefix>/lanes/tests/$(basename "$0") — it restarts miniv-router.service and runs real inference." >&2; exit 2; fi
BIN="$HOME/__MINIV_STACK_HOME__/lanes/bin"
EV="$HOME/__MINIV_STACK_HOME__/state/evidence/miniv-router-guard-verify-$(date -u +%Y%m%dT%H%M%SZ)"
mkdir -p "$EV"
exec > >(tee -a "$EV/run.log") 2> >(tee -a "$EV/run.err" >&2)
say(){ printf '%s %s\n' "$(date -u +%H:%M:%SZ)" "$*"; }
FLASH_SVC="miniv-flash-next@qwen38-flash-next-96k.service"

if [ "${1:-}" = "--check" ]; then
  say "modo CHECK (solo lectura, no toca custodia)"
  echo "router $(systemctl --user is-active miniv-router.service 2>&1) | flash $(systemctl --user is-active "$FLASH_SVC" 2>&1)"
  curl -fsS -m 3 http://127.0.0.1:9161/health 2>&1 || echo "(router sin responder)"
  "$BIN/miniv-lane-status" 2>&1 | head -3
  "$HOME/__MINIV_STACK_HOME__/engine/src/build-vulkan/bin/llama-server" --version | head -1
  echo "firma del bug en journal ultimo dia: $(journalctl --user -u miniv-router.service --since '-1 day' --no-pager 2>/dev/null | grep -c 'is still loading, force-killing')"
  exit 0
fi

# firma exacta del bug original: matar un modelo QUE AÚN CARGA.
# "force-killing ... after N seconds timeout" es cierre normal de un modelo ya cargado: no cuenta.
bug_signature(){ grep -E "is still loading, force-killing" "$1" || true; }

# exito = el JSON es una completion del modelo pedido (content O reasoning_content)
model_answered(){ python3 -c '
import json,sys
d=json.load(open(sys.argv[1]))
ok = d.get("model")==sys.argv[2] and d.get("choices") and not d.get("error")
msg=d["choices"][0].get("message",{})
ok = ok and bool((msg.get("content") or "") or (msg.get("reasoning_content") or ""))
sys.exit(0 if ok else 1)' "$1" "$2"; }

attempt(){ # attempt <file> <model> <max_tokens> — reintenta ante 503 como haría un cliente maduro
  local f=$1 m=$2 t=$3
  for i in 1 2 3 4 5; do
    curl -sS -m 600 http://127.0.0.1:9161/v1/chat/completions \
      -d "{\"model\":\"$m\",\"messages\":[{\"role\":\"user\",\"content\":\"Responde exactamente: LISTO\"}],\"max_tokens\":$t}" > "$f" 2>>"$f.err" || true
    model_answered "$f" "$m" && return 0
    grep -q "retry shortly" "$f" && { say "  503 retryable ($i/5) para $m, reintentando en 20 s"; sleep 20; continue; }
    return 1
  done
  return 1
}

FLASH_WAS_ACTIVE=0
systemctl --user is-active "$FLASH_SVC" >/dev/null 2>&1 && FLASH_WAS_ACTIVE=1

say "1/6 soltando custodia flash-next y devolviendo el stack al router (flash_activo_antes=$FLASH_WAS_ACTIVE)"
timeout 180 "$BIN/miniv-flash-custody" release 2>&1 | tee "$EV/custody-release.log" || true
systemctl --user restart miniv-router.service
for i in $(seq 1 60); do curl -fsS -m 2 http://127.0.0.1:9161/health >/dev/null 2>&1 && break; sleep 2; done
curl -fsS -m 5 http://127.0.0.1:9161/health | tee "$EV/health.json"; echo

say "2/6 cargando architect-35b-q6 (residente base)"
attempt "$EV/architect-load.json" architect-35b-q6 64 && say "  architect OK" || { say "  architect FALLA — abortar: sin residente base no hay prueba de carrera"; exit 1; }

race_and_wait(){ # <tag> <modelo_objetivo>
  local tag=$1 m=$2
  ( attempt "$EV/$m-load.json" "$m" 64 > "$EV/$m-attempt.log" 2>&1 ) &
  local LOAD_PID=$!
  sleep 20   # el hijo debe estar LOADING aquí
  local http
  http=$(curl -sS -o "$EV/$tag-race.json" -w '%{http_code}' -m 300 \
    http://127.0.0.1:9161/v1/chat/completions \
    -d '{"model":"architect-35b-q6","messages":[{"role":"user","content":"Responde exactamente: OK"}],"max_tokens":64}')
  say "  architect durante carga de $m -> HTTP $http"
  echo "$http" > "$EV/$tag-race-code.txt"
  wait $LOAD_PID || true
}

say "3/6 carrera: carga de qwen38-27b-q4 con request concurrente de architect"
race_and_wait race1 qwen38-27b-q4

say "4/6 verificación parcial"
journalctl --user -u miniv-router.service --since "-6 min" --no-pager > "$EV/journal1.log" 2>/dev/null || true
model_answered "$EV/qwen38-27b-q4-load.json" qwen38-27b-q4 && Q4=PASS || Q4=FAIL
[ -n "$(bug_signature "$EV/journal1.log")" ] && G1=FAIL || G1=PASS

say "5/6 carrera: carga de qwen38-27b-unleashed-q3 con request concurrente de architect"
race_and_wait race2 qwen38-27b-unleashed-q3
journalctl --user -u miniv-router.service --since "-6 min" --no-pager > "$EV/journal2.log" 2>/dev/null || true
model_answered "$EV/qwen38-27b-unleashed-q3-load.json" qwen38-27b-unleashed-q3 && Q3=PASS || Q3=FAIL
[ -n "$(bug_signature "$EV/journal2.log")" ] && G2=FAIL || G2=PASS

say "6/6 restaurando residente architect"
attempt "$EV/architect-final.json" architect-35b-q6 64 >/dev/null || true

if [ "$FLASH_WAS_ACTIVE" = "1" ]; then
  say "devolviendo la custodia a flash-next (contrato de custodia: miniv-start-lane para el router limpiamente)"
  timeout 900 "$BIN/miniv-start-lane" qwen38-flash-next-96k 2>&1 | tee "$EV/flash-restore.log" | tail -3 || true
fi

echo "q4_load=$Q4 q3_load=$Q3 guard_run1=$G1 guard_run2=$G2 races=$(cat "$EV/race1-race-code.txt" 2>/dev/null)/$(cat "$EV/race2-race-code.txt" 2>/dev/null)" | tee "$EV/verdict.txt"
say "evidencia en $EV"
[ "$Q4$Q3$G1$G2" = "PASSPASSPASSPASS" ] && { say "OVERALL: PASS"; exit 0; } || { say "OVERALL: FAIL — revisar $EV"; exit 1; }
