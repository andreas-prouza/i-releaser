# The command of a hanging job keeps running

- **Status:** finished (2026-12-28, tested with `tests/test_processing_service.py`, checked on IBM i 7.5)
- **Type:** bug
- **Priority:** P1
- **Found:** 2026-12-27, in a test of the processing service on IBM i 7.5, reproduced


## Current situation (before)

The processing service ends the process of a job which gives no sign of life ([details](job-abort-leaves-process-running.md)) and sets the stage to `failed`.
The command which the job was running (e.g. a restore) kept running. The stage could be started again, so the same command could run twice at the same time.

The service ended the process group of the job. But each command runs in its own session, and so in its own process group, to be able to end it at a [timeout](../features/command-timeout.md).


## Solution

```mermaid
sequenceDiagram
    participant S as Service
    participant J as Job process
    participant C as Commands
    S->>J: stop (SIGSTOP), so it can't start the next command
    S->>S: find all processes started by the job (ps)
    S->>C: end their process groups (SIGKILL, like at a timeout)
    S->>J: SIGTERM and continue, after 10 seconds SIGKILL
    S->>S: set job and stage to failed
```

* All descendants of the job are found, also those which a command has started in one more session.
* If `ps` fails, the job is still ended, and the log says that its commands may still be running.


## Acceptance criteria

- [x] Test: the command and the process it has started are ended, another process isn't, and the job doesn't go on with its next step (`test_commands_of_the_job_are_ended`).
- [x] Test: the job is ended if its commands can't be found (`test_job_is_ended_if_its_commands_cannot_be_found`).
- [x] Check on IBM i 7.5: a shell command with two processes and the CL command `DLYJOB`, both jobs stopped. After the heartbeat timeout both jobs were `failed`, and no process was left.


## Limits

* **A job process which has ended by itself** (e.g. `kill -9`): its running command isn't ended. It doesn't belong to the job anymore, so `ps` can't tell where it came from. Check for it before you start the stage again.
* **Remote commands** (`execute_remote`): the `ssh` on this system is ended. The command on the target system may go on.
