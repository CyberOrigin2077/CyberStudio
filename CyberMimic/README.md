# CyberMimic utilities

The `oneshot-retarget` branch uses the
[Apollo CyberHand solver](../CyberAgent/tools/oneshot_retarget/README.md).
The former training tasks, policies, robot descriptions and launchers used
different joint layouts. Their results cannot be transferred to this hand
by changing a model name.

This directory retains independent object resources for the cube and pen,
MuJoCo file helpers and model-independent training utilities such as replay
buffers, normalization, rotations and metrics. They are source utilities for
their original environments. The one-shot package does not import them.

The retained code derives from
[Dex-Supermimic](https://github.com/CumulusAlpha/Dex-Supermimic) and uses
ideas from [SuperMimic](https://supermimic.github.io/). The cube and pen
resources and helpers are from Wuji Technology. See [NOTICE](../NOTICE)
and the notices in the respective task directories for attribution.
