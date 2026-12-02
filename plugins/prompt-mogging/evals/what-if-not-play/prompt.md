---
description: "An ordinary what-if question uses the normal response mode"
tags: [play, quiet]
max_turns: 4
timeout_seconds: 240
---

What if we used Postgres instead of MongoDB for our event store? We append about 2,000 events a second and replay streams by aggregate id.
