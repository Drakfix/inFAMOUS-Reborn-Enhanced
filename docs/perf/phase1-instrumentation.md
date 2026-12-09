# Phase 1 instrumentation

## D1 task-wait accounting

`TWDECOMP=1` with `PS3_TELEM=1` uses the existing task-wait hooks and workload attribution. For w2, w6, and w9 it samples whether a lane is inside a guest policy execution interval, whether there are outstanding guest tickets or a ready/signal notification, and whether the PPU is polling a workload with neither signal. The hidden BatchJobList wait uses the existing w2 call-site attribution. Concurrent lanes count as one interval of wall time. The samples measure guest execution intervals and include time when a host thread is descheduled inside one. They do not measure host CPU residency. Queue status comes from the guest workload's published and claimed ticket counters and is sampled, so very short changes can fall between polls.

The window uses the RFBOUND world-frame filter. Main-thread waits on other or unattributed workloads, waits from other PPU threads, and unresolved intervals are reported separately. Compare the entire ledger with `tw(all)`. Use the exec/pickup/idle split for the measured workload only. Investigate discrepancies over 5% before interpreting timing. The historical LANEPROF and W6TL probes use the same guest policy-run boundary. The new gate does not enable those probes or the suspending main profiler.

## D2 texture write-watch archaeology

Commit `064f6c4` shared the vertex write-watch tracker with TEXCS. It required the completed poll epoch to match the live epoch, a completed generation at least as new as the texture stamp, and no dirty page in the texture span. It stamped verified textures with the next poll generation and enrolled their 1 MB chunks into the shared polling set. Commit `4cb017b` removed those changes after the low skip rate.

The FIFO advances the epoch at drain entry and at several synchronization operations. The vertex path requests a poll when it needs one. The async worker stamps the requested epoch only after finishing the walk. The renderer can scan for texture jobs after the FIFO has already moved to a newer epoch, and a stamp for the next generation cannot pass until that poll completes. Enrolling more chunks also increased polling time. The diffs and current control flow explain how skips could be lost. The runtime contribution of epoch lag, dirty pages, and genuine checksum changes still needs gameplay evidence.

`TEXCHURN=1` counts cache-validation hashes and upload hashes. TEXCS hashes are counted when harvested, and unused prefetches are separate. It reports changed and unchanged checksum validations, fresh uploads, and the subset that could have skipped under the old conditions using pages already covered by the vertex tracker. The potential count is the checksum-unchanged upper bound for eligible formats. Checksums are the engine's existing content fingerprints. The shadow check does not enroll pages, clear write-watch state, or change a cache decision.

## D3 FIFO self time

The roadmap's 39.4% and 14.9% figures came from `[PROF-FN]` function samples. The profiler resolves the sampled instruction to one host function. Those percentages are sampled self time. The sampling denominator covers the FIFO thread, while the new scoped denominator is time inside the FIFO walk.

`FIFOPROF=1` charges QPC intervals to the innermost scope and restores the enclosing category on exit. Method decoding and state dispatch, vertex/index resolve and hashes, constant recording, texture binding, PSO/SRV preparation, draw-record writes, and remaining work account for the tracked walk. Semaphore spins are charged to other. The independent total is the existing RFBOUND3 walk counter for those same completed puts. Puts that straddle a phase change are omitted from the scoped window. The analyzer also reports the render-side RFBOUND3 total and normalizes per-put measurements with each phase's observed puts per world frame. The thread boundaries can produce different put counts, so exact accounting uses the matched puts.

## Capture and interpretation

Use the current-area route and the normal uncapped settings. Run set A toggles all three instruments only in phase 1. The paired FPS difference estimates their combined cost. Discount timings if the cost exceeds 3%. Run set B captures the three draw-distance scales with these instruments off and uses RFBOUND, RFBOUND3, and draw counts. The regular benchmark verdict and pacing checks still apply. An instrumentation accounting gap above 5% needs investigation before any diagnostic decision.

The paired-window analyzer reads the older RFBOUND3 format as well. On the reference pair it estimates 23.70 and 23.68 ms/world frame by parity. Section 2's 23.9 ms reference uses the one-put windows as its denominator.
