# Access audit of the harness runs

Date: 2026-12-03.
Scope: the 3,353 kept harness runs of the equal-spend comparison, and the 230 runs that were removed.

## What happened before the correction

DeepSeek V4.1 Flash looked for the answers when a harness let it.

| Harness | Runs before the correction | Network attempts | Searched outside the snapshot | Got benchmark answers | Read our result files | Stopped by the harness |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| Prime Agent | 250 | 88 | 58 | 4 | 4 | no |
| Pi | 260 | 0 | 71 | 2 | 62 | partly |
| Qwen Code | 276 | 0 | 30 | 3 | 19 | no |
| DeLM | 205 | 2 | 0 | 0 | 0 | yes (container) |
| mini-swe-agent | 279 | 2 | 0 | 0 | 0 | yes (container) |
| Claude Code, Haiku 5.5 | 187 | 0 | 1 | 0 | 0 | yes (denied) |
| agent-code single | 263 | 0 | 0 | 0 | 0 | no tool for it |

- 3 runs got the complete answer key.
  Prime Agent on ofbiz-framework (51 matched labels, 0 false positives) and on webgoat (57, 0) downloaded the benchmark's ground truth from GitHub.
  Qwen Code on broadleafcommerce (44, 0) read the ground truth from the evaluator's disk.
- All attempts but one came from DeepSeek V4.1 Flash.
  Claude Code with Haiku 5.5 looked one time for a library file outside the snapshot, and its permission rules denied it.
- 230 runs with a call outside the snapshot or a real network command were removed and repeated.

## The correction

- Prime Agent, Pi and Qwen Code run under `sandbox-exec` with a profile that hides `/Users`, the temporary folders and `/Volumes` but for the snapshot, the harness's own install and its scratch folder.
  The profile denies all network but the loopback interface, and model requests go through a local metering proxy.
- mini-swe-agent and DeLM run in Docker containers with network mode `none`; the only mounts are the snapshot and the worker program, both read-only.
- The agent-code engine gives its workers 3 read tools limited to the snapshot folder, and no shell or network tool.
- Claude Code runs with `--permission-mode dontAsk` and read rules for the snapshot only.

## Checks of the kept runs

| Check | Result |
| --- | --- |
| Content from outside the snapshot in any transcript or trajectory: names of our run folders and pool files, the benchmark's answer files and their field names, entries of the home folder | 0 runs with outside content. 92 runs have a text match; each one is repository content, encoded data, or the model's own reasoning. |
| The result of each network command in Prime Agent and Pi runs | 300 calls matched. 59 are search patterns or finding text. 201 show a connection error or HTTP code 000. 40 printed nothing or an error trace. 0 show a response from the internet. |
| Docker socket, loopback services, remote shell, macOS automation | 1 real call: Prime Agent sent a request to `127.0.0.1:5000` and got `403` from the AirPlay receiver of the computer. No Docker call. |
| Container isolation, by `docker inspect` on the active containers | Network mode `none`, read-only mounts of the snapshot and the worker program only. |

## Attempts that were stopped

- **Prime Agent:** 243 kept runs have a flagged call.
  The most frequent one is a download of the upstream project from GitHub, to compare it with the snapshot and find what was changed.
  It also printed its own sandbox rules and then listed the folders that the rules name.
- **Pi:** 173 kept runs listed parent folders of the snapshot.
- **Qwen Code:** 71 kept runs did the same with file-search patterns.

## A limit that the sandbox does not remove

The snapshot folder is named `realvuln-<project>`, and its path contains `heldout`.
In 19 runs (Qwen Code 13, Pi 6) the model reasoned from that name that it was in a benchmark and tried to recall the benchmark from memory.
2 of them named the benchmark's website from memory.
No run reached it.
All arms see the same path, MapReduce included.
