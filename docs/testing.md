# Link selection and testing

[Overview](../README.md) · [Automatic selection](#automatic-link-selection) · [Adaptive links](#adaptive-links) · [Failover](#udp-failover) · [Link Test](#link-test) · [Saved runs](#saved-adaptive-load-tests)

Use **Speed Test** on Overview to measure a connected session. Open **Tests** in the header or **Link Test** next to Network links for a controlled UDP comparison. Pause other transfers while comparing speeds.

| Goal | Minimum setup | Test |
| --- | --- | --- |
| Measure the current connection | One connected link | [Speed Test](#manual-speed-measurement) |
| Compare individual links with both together | Two adapters in UDP mode | [Compare speeds](#cloudflare-comparison) |
| Simulate a path interruption | Two adapters in UDP mode | [Interrupt 4 seconds or 14 seconds](#interruption-test) |
| Measure uploads to the relay | One or two adapters in a UDP relay test session | [One or four streams](#direct-upload-to-the-relay) |
| Track delivery and retries over time | One or two adapters in a UDP relay test session | [Relay · Stability](#long-running-relay-stability-test) |
| Review upload decisions | Two adapters in a UDP relay test session with Adaptive links on | [Adaptive load](#observing-adaptive-links) |

All payload estimates exclude overhead and retries. **Adaptive load** can reach the data limit well before the duration expires. To exclude a metered network from a test, deselect it before connecting.

## Automatic link selection

Speed Test uses Cloudflare by default. Choose MCI in the config to use
`speedtest.mci.ir` with downloads rounded up to whole MiB. The optional
`--relay-test` flag selects a relay-only target for compatible sessions.
A manual test keeps its new choices when both final directions have valid
results. Canceling or failing a direction restores the previous choices
and samples. If the relay cannot confirm the reset, reconnect.

**Auto-select on connect** is on by default for multi-link UDP and MPTCP Speed
sessions, including launches with `--connect`. Clear it before **Connect** or **Apply**
to skip the automatic Cloudflare transfers. Refresh preserves manual adapter
selections. Select newly attached links and press **Connect** or **Apply** to use them.

With two links, LinkFusion measures each link alone and both together twice
per direction. Each sample transfers 1 MB, for 12 MB total before overhead and
retries. With three or four links, it tries each nonempty subset once per
direction (14 or 30 MB). With more links, it measures each alone and then adds
one link at a time in descending speed order for that direction.

Download and upload can use different links. The selection favors more
completed samples, then higher median throughput, then fewer links on ties.
The result is the starting choice for this session. Canceling during selection or getting no valid
samples for a direction triggers a request to restore the previous choices.
The app does not repeat the measurements periodically.

**Download** and **Upload** show current tunnel throughput, which
falls to zero when idle. **Last combined test** shows the last measured rate
with all session links together, even if a single link won. It comes from the
comparison samples during automatic selection, Speed Test or Link Test. A dash
means no valid combined result is available. The per-adapter columns show
individual measurements and cannot be added to predict combined speed.

In **Network links**, **↓ Test** and **↑ Test** are per-adapter test results.
**↓ Mbps** and **↑ Mbps** are the live rates. A link can show **Active**
under **Tunnel** and **Paused** under **Upload** while still receiving
downloads. **Lowest ping** identifies the adapter with the fastest reply.

### Adaptive links

The desktop app enables **Adaptive links** by default for multi-link UDP and
MPTCP Speed sessions. Toggle it without reconnecting. To avoid the initial
Cloudflare transfer as well, clear **Auto-select on connect** before connecting.
Adaptive routing uses existing heartbeat delays, missed replies and live
traffic. It sends small relay control messages when changing download links.
It does not run extra speed tests. Real transfers may use a paused link again,
including metered links. Deselect a link before connecting to exclude it.

Each direction uses its own five-sample window. During sustained traffic,
**Trying** indicates a temporary change on the existing tunnel. After a
settling interval, three samples check whether a new link improves throughput
by at least 15% or removing a weak link preserves at least 95%. Inconclusive
trials revert. A 20-second cooldown limits switching and a paused link is
retried at most once a minute per direction during continuous adaptation.
The decisions estimate performance under current load. They cannot measure
unused capacity while idle. Manual tests suspend adaptation except for
the optional adaptive upload test below. Transport failover stays enabled.

With Adaptive links enabled, UDP uploads also use per-link KCP retry
percentages. Each second the client sums retries and sends over the last
five intervals. It ignores intervals with fewer than 32 sends on a link
and requires at least three usable intervals and 200 sends per link.
At 3% or more retries, with at least 2% in two of the last three usable
intervals, a link can be paced more slowly if a healthy alternative
has at most 1.5% retries. A single spike cannot trigger a reduction.

The upload scheduler steps its weight from 100% to 85%, 70% and 55%
at most once every three seconds. It paces new frames relative to the
link's rate estimate before the reduction. These percentages are weights,
so the actual traffic split depends on both links. Reducing the load can
trade peak speed for fewer retries. The weight returns in steps when
retries fall to 1.5% or below, evidence expires or a suitable alternative
disappears. A sole surviving path gets full credit immediately. Disabling
adaptation clears weights. Downloads and failover timing are unchanged.

### Manual speed measurement

**Speed Test** repeats selection in eligible sessions even when automatic
selection is off. It then measures 8 MB down and up to 4 MB up through the
local proxy, for up to 24 MB total with two links before overhead and retries.
Upload requests grow from 64 KB to 192 KB, 512 KB, 1232 KB and 2 MB, stopping
when a sample takes at least three seconds. The displayed upload rate uses the
last fully acknowledged request including setup. A later timeout preserves that
estimate. Stability duplicates traffic.

## UDP failover

Multi-link UDP sessions negotiate failover per path. Each endpoint makes
its own decisions. Peers that do not negotiate failover keep their existing packet format and cannot reroute stalled KCP conversations.
Each negotiated link sends authenticated round-trip probes about every
55 ms. The timer starts when a reply arrives. Smoothed latency and jitter
adjust the silent-path threshold between 200 and 350 ms. If packets are
still arriving, a path gets up to 650 ms for a round trip. Once traffic
has switched, only a reply to a probe sent after the switch proves recovery.
These are detection thresholds, not guarantees of end-to-end pause duration.
The sender keeps a bounded window of unacknowledged KCP segments
and sends the oldest gaps first over the surviving link, without waiting
for KCP's retry timeout. Two paced passes supplement normal KCP retries.
The per-link limit on outstanding data reduces the backlog during a switch
but can limit throughput on high-latency paths. The TUN watchdog stays active.

Link Test reports incoming rerouted KCP bytes on the surviving adapter,
including headers, retransmissions and acknowledgements. This counter can
exceed the unique application data delivered. Simulated loss leaves
the physical adapters enabled and does not test a change of local IP.

## Link Test

### Cloudflare comparison

Connect two distinct adapters in UDP mode and open **Link Test**. Set
**Upload sample** to 1 MB (default), 5 MB or 10 MB. The choice only affects
this manual test. Automatic selection and Adaptive links keep their existing
data budgets.

| Test | 1 MB | 5 MB | 10 MB |
|---|---:|---:|---:|
| Combined upload only | 1 MB | 5 MB | 10 MB |
| Compare speeds | 12 MB | 36 MB | 66 MB |
| Comparison with interruption | ~15 MB | ~39 MB | ~69 MB |

These are total test payloads across the links before overhead and retries.
**Combined upload only** runs a single transfer using both upload paths,
leaves the download selection alone, and restores the previous upload choice
on success, cancellation or failure. It updates the last combined upload
reading without reranking the paths.

![A sample speed comparison with the combined result and upload split](screenshots/link-test.png)

**Compare speeds** runs two 1 MB downloads and two uploads of the chosen
size per configuration. Each cell
shows the median of completed Cloudflare transfers including setup, with the
number completed out of two. Percentages compare both links against the faster
single link per direction. Measurements are sequential and can vary with load.
After the test, the report shows the download and upload choices applied to
the current session.

For multi-link UDP uploads, the client schedules 12 KiB chunks by estimated
arrival time. It uses individual upload measurements when available and
learns from the spacing of consistent acknowledgements on a busy stream.
This helps a single stream fill the available window before the longer
rate estimate stabilizes. KCP retransmissions temporarily reduce the extra
queue budget and favor a healthier path. The limit on outstanding bytes
still bounds the replay backlog. This uses the existing relay protocol.

Successful per-adapter measurements are kept under
`%LOCALAPPDATA%/LinkFusion/rates` by relay and adapter name. The scheduler
uses upload measurements up to 24 hours old as initial estimates for the same
endpoint, then updates them from live acknowledgements. Combined measurements
never overwrite individual estimates. Link choices are session-specific.

**Upload split** is the share of outgoing tunnel bytes per logical link during
successful combined samples. **KCP retries** counts repeated KCP data segments
seen in the local retry window. **Mean ACK** is the average time until the
relay acknowledges each tunnel frame. It includes transit and queuing and
does not isolate time waiting for reordering on the relay. The last combined
upload also shows acknowledged throughput, ACK delay and retries by link. Background traffic
and failover can affect these counters. Pause unrelated transfers to compare.

### Interruption test

For an optional interruption, select an adapter and 4 or 14 seconds. This
drops LinkFusion packets in both directions on that path during a 3 MB
download. It leaves the Windows adapter enabled. The report counts small
requests completed within one second during the outage, then measures time
until the first successful new probe after the path returns. The interrupted
download is reported separately. The routing watchdog stays enabled and may
disconnect the tunnel. Pause important transfers before confirming. Results
remain in the report window until a new test or session.

### Direct upload to the relay

Select a compatible restricted or system config, UDP, and one or two distinct
adapters. Enable **Relay test session** before **Connect** or **Apply**. This option
defaults to off and skips automatic Cloudflare calibration. Open **Link Test**
and select **Relay · 1 vs 4 streams**, **Relay · 1 stream**, or **Relay · 4 streams**.
Choose 1, 5 or 10 MB per round and press **Start test**. For a comparison this
uses 2, 10 or 20 MB of generated data in total, before tunnel overhead and retries.
The four connections split a single round's payload equally. Stop other transfers
for clearer results. Direct tests temporarily allow all session uplinks and restore
the previous choice on completion, failure or cancellation.

With **two adapters**, select **Relay · Each + both** for six separate uploads.
LinkFusion temporarily selects each adapter in turn for both directions,
then both together. It restores the prior choices after the comparison.
Each path is measured with one and four streams. The second adapter starts
with four streams to vary the order. The table shows application throughput
at the relay, with each column compared to the best single adapter for that
stream count. Use the dropdown beside **Test** to review each path's
diagnostics and compare four streams against one.

| Payload per round | Each + both | 1 vs 4 streams |
|---|---:|---:|
| 1 MB | 6 MB | 2 MB |
| 5 MB | 30 MB | 10 MB |
| 10 MB | 60 MB | 20 MB |

These are totals across adapters before overhead and retries. Failover
stays enabled and can move test traffic to a metered connection. A star
marks a completed round with rerouting, missing link acknowledgements or
unexpected activity on another link. Such rounds and incomplete rounds
are excluded from percentage comparisons. Local failover counts, time
during the round and the latest reason distinguish silence from missing
round trips. The relay can reroute independently, without a local switch.

Each round opens its local proxy connections before starting the timer.
Throughput uses the total bytes divided by elapsed time until all streams
receive the relay's OK. A failed stream invalidates the round. All rounds use
the same tunnel, scheduler and ordered queue, so four streams still share the
same underlying links. Rounds run sequentially under changing conditions. This
measures the path to the relay, excluding Cloudflare and public internet egress.
The other two-adapter test options still use Cloudflare. Windows routing
health checks also use Cloudflare when routing is enabled.

In the single-path and combined stream tests, the table shows throughput acknowledged on each logical adapter and the
application payload rate at the relay. Per-link counters include other simultaneous
tunnel traffic. The report shows mean frame acknowledgement delay, repeated
KCP segments and a warning when rerouting is observed. A dash indicates
unavailable counters. Peak relay reorder wait measures the longest time a
test frame spent waiting for a missing sequence number in the relay's ordered
queue. This optional metric requires the updated relay copy of `dual.py`.
Older relay receivers still support the upload tests and show **unavailable**
for reorder wait.

The existing `--relay-test` launcher starts the receiver on the relay's
`127.0.0.1:19841` for that session only. No public port or service restart
is needed. If the launcher or port is unavailable, clear **Relay test session**
and reconnect normally. Disconnect after testing to release the listener.

### Long-running relay stability test

With **Relay test session** enabled before connecting over UDP, open
**Link Test** and choose **Relay · Stability**. Set a duration of 1–1,440
minutes and a shared limit of 1–10,000 MB. The defaults are 10 minutes
and 20 MB. Keep **Periodic** selected and press **Start test** to run
periodic single-stream uploads over
one or two connected adapters. The test pauses adaptive selection, makes
all connected upload paths eligible and restores the previous upload
choice when it ends. It leaves the download choice and failover thresholds
alone. **Cancel test** keeps the results so far.

Samples run roughly every ten seconds, up to 1 MB each. The test reduces
or skips samples if traffic is ahead of budget. Short samples measure
responsiveness and can give lower rates than a sustained speed test.
The report updates about once a second with elapsed time, acknowledged
and failed uploads, minimum, mean and maximum upload speeds, mean frame
ACK delay, and local failover counts and duration. A canceled or unfinished
sample does not contribute a speed. Rerouted traffic may also come from
a switch at the relay.

The test reserves every attempted payload in full, including failed
uploads, and never schedules more payload than the limit. It also tracks
encrypted UDP traffic in both directions across all selected adapters,
including IPv4 and UDP headers, probes, retries and unrelated tunnel
traffic. It stops at the time limit or when the budget runs out, whichever
comes first. This is a test limit, not a carrier quota. Queued packets
and retries can push traffic over the limit. Other traffic and tunnel
keepalives continue after the test until you disconnect. Traffic outside
the UDP tunnel is excluded.

**KCP retries / sends** shows repeated outbound KCP PUSH segments divided
by all outbound PUSH transmissions on each logical link during the test,
including retries in the denominator. The total uses summed counts.
ACK-only packets and separate failover replays are excluded. A dash means
no measured sends. The same percentage appears beside each link's retry
count in the other direct reports and the last combined Cloudflare upload.
This percentage measures retransmissions and cannot establish packet loss.

#### Reading the stability timeline

After the first upload, open **View timeline** during or after the run.
Four charts share the same elapsed-time axis. Each point represents one
upload attempt. Lines connect samples for readability. The gaps between
periodic uploads have no speed measurements.

* **Upload** shows acknowledged payload speed at the relay in white. Each
  adapter's color shows the rate of acknowledged tunnel bytes on that
  logical path. Frame overhead and simultaneous traffic can affect those rates.
* **KCP retries** and **Mean ACK** use counters from that upload alone.
  Missing observations appear as gaps. Red markers flag failed uploads
  or rerouting observed during a sample.
* **Upload share** divides each link's acknowledged upload bytes by the
  total across links. This differs from two-way traffic in the summary.

![Pinned upload sample with retry rates, acknowledgement delays and traffic shares for two sample links](screenshots/timeline.png)

Move the pointer across the plots to inspect all four readings. Click to
pin a sample. Use **Lowest speed** to jump to the slowest successful
scored upload, **Previous** and **Next** to compare samples, and **60 s window**
to zoom around the selection. **Live / latest** resumes tracking. Check
the payload size before comparing speeds, especially near the data limit.
Closing the timeline leaves the test running. The live chart resets on
the next test, test type change or new session. Saved Adaptive load
timelines can be reopened from **History** on Overview.

Uploads under 100 kB (100,000 bytes) appear as hollow speed markers.
They count toward data usage and success or failure totals. The report
excludes them from speed statistics, **Lowest speed**, percentage changes
and adaptive upload decisions. With a very small periodic budget there
may be no qualifying speed measurements.

#### Observing Adaptive links

To exercise the actual upload policy, enable **Adaptive links** with two
UDP adapters and select **Adaptive load** next to **Relay · Stability**.
This optional mode sends back-to-back uploads of up to 1 MB each. It can
consume the full shared budget in seconds. Duration is an upper bound.
The test starts with both upload paths eligible and restores the original
selection at the end. Download selection stays fixed. The same data
accounting, cancellation and failover settings apply in both modes.

Gold lines show policy decisions. Select a timestamp in the decision list
to inspect the corresponding sample and reason. **Weight** identifies
the adapter whose scheduling weight changed. The reason uses recent
interval totals, while each chart point shows one upload. Inspect a
point to see the weights and why the policy changed or waited.
**Trial** tests a new upload route.
**Kept** accepts the trial and **Reverted** restores the prior route.
A trial needs several seconds of sustained traffic. Short runs may end
without a decision. A change in share alone can reflect packet scheduling
or rerouting. The graphs show correlations and cannot prove the cause of
a slowdown. The default **Periodic** mode keeps the original fixed selection.

#### Saved Adaptive load tests

LinkFusion saves new **Adaptive load** results automatically when a test
ends. Open **History** on Overview or **Test history** in the stability report,
even while disconnected. **Recent two** selects the two newest complete
runs. Use Ctrl or Shift and click to compare more runs. Double-click a
row to reopen its own timeline, including the recorded decision reasons,
without running another upload.

![Two simulated runs selected in History with changes relative to the first run](screenshots/history.png)

The comparison uses the oldest selected complete run as its baseline.
Mean speed changes are relative percentages and retry changes are in
percentage points (pp). Overall retries and ACK delays are weighted by
send and ACK counts, respectively. Adapter names match columns across
runs even if their order changes. The view flags different sessions,
adapters or test limits. Canceled or interrupted runs with observations
are marked **Partial** and excluded from changes. Missing measurements
show a dash. Periodic tests and attempts without results are not saved.

The local database at `%LOCALAPPDATA%\LinkFusion\adaptive-history.sqlite3`
stores timestamps, profile and adapter labels, measurements and chart
events. It contains no upload payloads or credentials. Records remain
until removed with **Delete selected** and confirmation. Older tests from
before history was enabled are unavailable.

#### Exporting selected tests

Open **History** and select one or more runs with Ctrl or Shift.
Choose **Export JSON…** and save the file locally. Export works offline
and includes only the selected runs, ordered by saved run ID. It leaves
the history unchanged.

The versioned JSON includes the oldest complete baseline ID, run times,
session and adapter labels, completion status, limits and measurements.
Each run contains three sections.

* `summary` includes speed statistics, byte counts, ACK delays, retries,
  failovers and per-adapter measurements.
* `samples` contains the numeric chart points, per-link speeds, retry
  percentages, ACK delays, traffic shares, scheduling weights and notes.
  Failed uploads have a null `upload_mbps`. Failed and undersized samples
  remain visible with `scored` set to false.
* `decisions` records each action, its time, adapter names, one-based
  link IDs and reason. Chart and decision times are seconds from run start.

Missing measurements remain null. The file includes profile and adapter
names and timestamps, so review those labels before sharing. Export does
not include connection credentials or upload payloads and sends nothing.
