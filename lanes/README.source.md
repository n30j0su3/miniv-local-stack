# MiniV Lanes v1

Operational lanes for MiniV llama.cpp Vulkan/RADV.

## Commands

```bash
__MINIV_STACK_HOME__/lanes/bin/miniv-lane-status
__MINIV_STACK_HOME__/lanes/bin/miniv-start-lane fast-code-q4
__MINIV_STACK_HOME__/lanes/bin/miniv-smoke-lane fast-code-q4
```

## Systemd

Template installed but no lane is enabled automatically:

```bash
systemctl --user daemon-reload
systemctl --user start miniv-lane@fast-code-q4.service
systemctl --user status miniv-lane@fast-code-q4.service
systemctl --user stop miniv-lane@fast-code-q4.service
```

Default lane: `fast-code-q4`.
Q8 lanes are on-demand only.
