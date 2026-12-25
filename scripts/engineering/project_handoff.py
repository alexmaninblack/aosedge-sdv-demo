# SPDX-FileCopyrightText: 2026 EPAM Systems, Inc.
# SPDX-License-Identifier: MIT
"""Run one explicitly delegated offline change on the existing engineering host."""

import fcntl
import os
from pathlib import Path
import signal
import subprocess
import sys
import time
from uuid import UUID

if __name__ == "__main__":
    # The installed host keeps the pinned delivery and QA modules in its release.
    # An isolated subprocess does not inherit the parent's Python search path.
    here = Path(__file__).resolve().parent
    sys.path[:0] = [str(here / "release/scripts/engineering"), str(here)]

import project_change as change
import project_finish as finish
import project_scope
import project_stages as stages
import vision_workflow as workflow
from vision_execution import check, digest, read

PROCESSES = {}
ISSUES = "/api/issues/"


def stop_owned(process):
    """Reap only the direct child and the private session created by workflow.start."""
    if process.poll() is not None:
        return
    pid = process.pid
    try:
        if os.getsid(pid) == pid == os.getpgid(pid):
            # Keep the leader unreaped across both signals so its group ID
            # cannot be recycled even if the leader exits before a helper.
            os.killpg(pid, signal.SIGTERM)
            time.sleep(1)
            try:
                os.killpg(pid, signal.SIGKILL)
            except PermissionError:
                # Darwin can report EPERM for an already exited group.
                # Require the kernel to confirm that the child is gone.
                if process.poll() is None:
                    raise
        else:
            process.kill()
    except ProcessLookupError:
        pass
    process.wait(timeout=10)


def supervise(host, folder, process, *, soft=1800, grace=1800):
    """Keep the original driver responsible through one bounded extension."""
    try:
        try:
            code = process.wait(timeout=soft)
        except subprocess.TimeoutExpired:
            finish.save(host, folder / "native-wait.json", dict(pid=process.pid, when=host.now()))
            code = process.wait(timeout=grace)
    except subprocess.TimeoutExpired:
        stop_owned(process)
        finish.save(
            host,
            folder / "native-exit.json",
            dict(pid=process.pid, when=host.now(), outcome="expired", code=process.returncode),
        )
        raise ValueError("Native analysis exceeded its final deadline") from None
    except BaseException:
        # A failed receipt write or a cancelled driver must not orphan Codex.
        stop_owned(process)
        raise
    finish.save(
        host,
        folder / "native-exit.json",
        dict(
            pid=process.pid,
            when=host.now(),
            outcome="completed" if code == 0 else "failed",
            code=code,
        ),
    )
    check(code == 0, "Inspect native exit")


def wait(action, seconds=480):
    until = time.monotonic() + seconds
    while time.monotonic() < until:
        result = action()
        if result:
            return result
        time.sleep(4)
    raise TimeoutError(action.__name__)


def admission(text, request=None):
    """Recheck the registered route or the original explicit handoff on restart."""
    if request and change.intake.automated(request):
        check(request["text"] == text)
        profile = change.profiles.read_record()["profile"]
        change.actionable(text, profile["name"])
        change.intake.verified_addition(profile, request)
    else:
        change.actionable(text)
        check(project_scope.native_transfer(text))


def parked(scope, record):
    """Check all archived receipts against the active native intent."""
    events = stages.events(scope)
    state = scope / "aidlc-state.md"
    check(events[-1] == record["event"] and events[-1]["Event"] == "WORKFLOW_PARKED")
    check(events[-1]["Stage"] == workflow.STAGE and "Message Id" not in events[-1])
    check("- **Parked At Stage**: requirements-analysis" in state.read_text().splitlines())
    check(digest(state.read_bytes()) == record["state"])
    check(change.fingerprint(events) == record["history"])
    directory = scope / "inception" / workflow.STAGE
    if "clarification" in record:
        import project_questions as questions

        before = events[-2]
        check(
            before["Event"] == "DECISION_RECORDED"
            and before["Stage"] == workflow.STAGE
            and before["Question Type"] == "answer-mode"
        )
        check(
            record["clarification"]
            == dict(
                kind=questions.MODE, question=before["Question Id"], session=before["Question Chat"]
            )
        )
        check(
            questions.FILE in record["native"]
            and set(record["native"])
            == {p.relative_to(directory).as_posix() for p in directory.rglob("*") if p.is_file()}
        )
    else:
        check({"requirements.md", "traceability.json"} <= record["native"].keys())
    for name, pin in record["native"].items():
        file = directory / name
        check(file.resolve() == file and file.is_relative_to(directory))
        check(digest(file.read_bytes()) == pin)


def released(home, board, cfg, active):
    """Release a parked workspace only after the previous verified draft was returned."""
    if "- **Status**: Completed" in (active / "aidlc-state.md").read_text().splitlines():
        return True
    (file,) = [
        f
        for pattern in ("*/intent.json", "*/native-history/*/intent.json")
        for f in home.glob(pattern)
        if read(f)["intent"] == active.name
    ]
    folder = home / file.relative_to(home).parts[0]
    (proof,) = folder.glob("native-history/*/transfer.json")
    transfer = read(proof)
    parked(active, transfer["park"])
    bound = read(folder / "delegated.json")
    check(transfer["registration"] == change.fingerprint(bound) and bound["parent"] == folder.name)
    old = board.call(ISSUES + folder.name)
    check(old["identifier"] == read(file)["task"] and old["projectId"] == cfg["project"])
    check(old["status"] == "done" and not (folder / "hold.json").exists())
    receipt = read(folder / "completion.json")
    returned = read(folder / "returned.json")
    import project_feedback

    draft = read(project_feedback.current(folder) / "signed/published.json")
    check(receipt["head"] == draft["headRefOid"] and draft["isDraft"])
    check(receipt["links"] == returned["links"] and draft["url"] == returned["links"]["pr"])
    reply = board.call(ISSUES + cfg["chat"] + "/comments/" + returned["comment"])
    check(reply["authorAgentId"] == cfg["agent"] and not reply.get("deletedAt"))
    check(all(link in reply["body"] for link in returned["links"].values()))
    return True


class Run:
    def __init__(self, host, directory):
        self.host = host
        host.installed()
        self.board = host.vd.Board(host.ROOT / "credentials/first-owner.json")
        self.cfg = read(host.HERE / "execution.json")
        self.chat = ISSUES + self.cfg["chat"]
        self.route = read(host.HERE / "decision-route.json")
        self.ws = Path(self.route["scope"]).parents[4]
        self.home = host.ROOT / "evidence/coordinator/changes"
        self.run = directory
        self.draft = read(host.ROOT / "paperclip/agent-tools/sdv-coordinator/evidence.json")[
            "draft"
        ]
        self.project = self.board.call("/api/projects/" + self.cfg["project"])
        check(self.board.user == self.cfg["owner"] == self.project["decisionOwnerUserId"])
        self.incoming = directory / "incoming.json"
        self.text = (
            read(self.incoming)["text"]
            if self.incoming.exists()
            else (directory / "request.txt").read_text().strip()
        )
        admission(self.text, read(self.incoming) if self.incoming.exists() else None)

    def save(self, path, value):
        return finish.save(self.host, path, value)

    def launch(self):
        chat = self.board.call(self.chat)
        check(
            chat["conversationAgentId"] == self.cfg["agent"]
            and chat["conversationUserId"] == self.board.user
        )
        if self.incoming.exists():
            incoming = read(self.incoming)
            msg = self.board.call(self.chat + "/comments/" + str(UUID(incoming["message"])))
            check(msg["authorUserId"] == self.board.user and msg["body"] == self.text)
            self.original = msg
            return self.follow(msg)
        # Reconcile a previously submitted split intake on an older local host.
        # This path only reads existing messages. It cannot post on the user's behalf.
        first = read(self.run / "submission.json")
        second = read(self.run / "analysis-request.json")
        messages = self.board.call(self.chat + "/comments")

        def existing(record):
            (item,) = [
                row for row in messages if row.get("clientRequestId") == record["clientRequestId"]
            ]
            check(item["body"] == record["body"] and item["authorUserId"] == self.board.user)
            check(not item.get("deletedAt") and item["createdAt"] == item["updatedAt"])
            return item

        self.original = existing(first)
        check(self.original["body"] == self.text)
        self.follow(existing(second))

    def follow(self, msg):
        self.message = msg
        self.host.audit("coordinator", msg["id"])

        def assigned():
            found = change.matches(lambda path: self.board.call("/api/" + path), self.cfg, msg)
            return found[0] if found else None

        task = wait(assigned)
        self.folder = self.home / task["id"]
        self.ipath = ISSUES + task["id"]
        self.native = self.folder / "native-history" / msg["id"]
        self.save(
            self.run / "parent.json",
            dict(id=task["id"], identifier=task["identifier"], message=msg["id"]),
        )
        self.host.audit(task["identifier"], "Coordinator assignment verified")
        if self.incoming.exists():
            check(self.run == self.folder / "native-intake")
        reservation = self.native / "reservation.json"
        flag = self.folder / "hold.json"
        if flag.exists() and reservation.is_file() and flag.samefile(reservation):
            from project_transfer import prepare, verified_documents

            self.request = read(self.folder / "request.json")
            self.pins = read(self.folder / "pins.json")
            self.scope = workflow.current(self.ws)
            check(self.scope.name == read(self.native / "intent.json")["intent"])
            check(read(reservation)["message"] == msg["id"])
            record, bound = read(self.native / "transfer.json"), read(self.native / "binding.json")
            check(
                change.fingerprint(bound) == record["registration"] and bound["source"] == msg["id"]
            )
            check(bound["inputs"] == change.fingerprint(self.pins))
            check(
                workflow.sources(
                    self.host, self.cfg, self.draft, self.project, bound["scope"]["component"]
                )[0]
                == self.pins
            )
            verified_documents(self, record)
            from project_transfer import authority

            selected = authority(self, legacy="readOnlySources" not in record)
            check(record.get("readOnlySources") == bound["scope"].get("readOnlySources"))
            check(selected == {k: bound["scope"][k] for k in selected})
            return prepare(self, record, bound)
        check(not any(self.run.glob("continuation*/start.json")), "Lost reserved handoff")
        if (self.folder / "delegated.json").exists():
            bound = read(self.folder / "delegated.json")
            check(
                bound["source"] == msg["id"]
                and read(self.native / "transfer.json")["registration"] == change.fingerprint(bound)
            )
            return
        self.native.mkdir(mode=0o700, parents=True, exist_ok=True)
        check(self.native.resolve() == self.native)
        recovery = self.run / "recovery"
        if (self.run / "refinement/verified.json").is_file():
            recovery = self.run / "refinement"
        if (recovery / "verified.json").exists():
            import project_questions

            pin = read(recovery / "verified.json")
            check(pin["message"] == msg["id"] and pin["parent"] == self.folder.name)
            check(workflow.current(self.ws).name == pin["intent"]["intent"])
            check(read(self.native / "intent.json") == pin["intent"])
            if (
                "engineeringDecision" in pin
                or "designReturn" in pin
                or "clarificationReturn" in pin
            ):
                proof = read(self.native / "parked.json")
                parked(workflow.current(self.ws), proof)
                if "engineeringDecision" in pin:
                    check(read(recovery / "previous-hold.json") == pin["previous"])
                    self.engineering_pin = pin
                self.design_return = pin.get("designReturn")
                self.clarification_return = pin.get("clarificationReturn")
                self.refinement = pin.get("refinement")
            else:
                proof = project_questions.capture(workflow.current(self.ws))
            check(change.fingerprint(proof) == pin["stop"])
            wait(lambda: (recovery / "process.json").exists() and not flag.exists(), 40)
            check(read(recovery / "process.json")["pid"] == os.getpid())
        wait(self.reviewed)
        self.analyze()
        from project_transfer import deliver

        deliver(self)

    def reviewed(self):
        check(
            not any(
                (self.folder / x).exists() for x in ("checkpoint.json", "hold.json", "intent.json")
            )
        )
        if not (self.folder / "lead.json").exists():
            return False
        self.request = read(self.folder / "request.json")
        self.pins = read(self.folder / "pins.json")
        self.lead = read(self.folder / "lead.json")
        check(
            self.request["message"] == self.message["id"]
            and self.request["text"] == self.message["body"]
        )
        check("target" not in self.request["brief"] and "base" not in self.request["brief"])
        check(
            self.lead["decision"] == "pass"
            and self.lead["agent"] == self.cfg["lead"]
            and self.lead["role"] == "lead"
        )
        progress = self.folder / "progress.json"
        return progress.exists() and read(progress)["state"] in (
            "waiting_for_workspace",
            "native_transfer",
            "native_delayed",
        )

    def refresh(self):
        self.host.installed()
        task = self.board.call(self.ipath)
        check(
            not (self.folder / "hold.json").exists()
            and not (self.folder / "checkpoint.json").exists()
        )
        check(
            not any(
                item["status"] == "pending"
                for item in self.board.call(self.ipath + "/interactions")
            )
        )
        if task["status"] == "in_review":
            task = workflow.monitored_parent(self.host, self.board, task, self.folder)
        check(
            workflow.verified(self.board, self.cfg, self.draft, self.project, task, observing=True)
            == self.request
        )
        pins, self.files = workflow.sources(
            self.host, self.cfg, self.draft, self.project, self.request["related"]["component"]
        )
        check(
            pins == self.pins
            and workflow.brief(task, self.draft, self.request, pins, self.files)
            == read(self.folder / "briefing.json")
        )
        return task

    def analyze(self):
        task = self.refresh()
        file = self.native / "intent.json"
        if not file.exists():
            check(task["status"] == "backlog" and not (self.native / "open-intent.json").exists())
            check(released(self.home, self.board, self.cfg, workflow.current(self.ws)))
            state = workflow.start(
                self.host,
                task,
                self.native,
                self.route,
                self.request,
                self.pins,
                self.files,
                self.lead,
                self.draft,
                release=lambda old: released(self.home, self.board, self.cfg, old),
            )
            check(state == "requirements_analysis")
        self.scope = workflow.current(self.ws)
        check(self.scope.name == read(file)["intent"] and read(file)["task"] == task["identifier"])
        self.host.audit(task["identifier"], self.scope.name)
        process = workflow.PROCESSES.get(self.scope.name)
        if process:
            try:
                supervise(self.host, self.native, process)
            finally:
                workflow.PROCESSES.pop(self.scope.name, None)
        else:
            pid = read(self.native / "process.json")["pid"]
            exit_file = self.native / "native-exit.json"
            if exit_file.exists():
                receipt = read(exit_file)
                check(
                    receipt["pid"] == pid
                    and receipt["outcome"] == "completed"
                    and receipt["code"] == 0
                )
            try:
                os.kill(pid, 0)
            except ProcessLookupError:
                pass
            else:
                raise RuntimeError("Observe the original native process")
        check((self.native / "native.md").read_text().strip())
        self.refresh()


def observe_launch(task, folder, request):
    """Observe the original driver without creating work or repeating Git discovery."""
    directory = folder / "native-intake"
    check(task["id"] == folder.name and directory.resolve() == directory)
    check(read(directory / "incoming.json") == request)
    check((directory / "process.json").is_file(), "Reconcile interrupted adapter launch")
    for step in ("refinement", "recovery"):
        if (directory / step / "verified.json").is_file():
            directory = directory / step
            check(read(directory / "verified.json")["request"] == change.fingerprint(request))
            break
    saved = read(directory / "process.json")
    check(saved["message"] == request["message"] and saved["pid"] > 0)
    process = PROCESSES.get(task["id"])
    if process:
        check(process.pid == saved["pid"])
        if process.poll() is not None:
            del PROCESSES[task["id"]]
            check(
                process.returncode == 0 and (folder / "delegated.json").is_file(),
                "Inspect interrupted native transfer before resuming",
            )
    else:
        try:
            os.kill(saved["pid"], 0)
        except ProcessLookupError as exc:
            raise ValueError("Inspect interrupted native transfer before resuming") from exc
    base = folder / "native-history" / request["message"]
    if (
        directory == folder / "native-intake"
        and (base / "native-wait.json").is_file()
        and not (base / "native-exit.json").exists()
    ):
        return "native_delayed"
    return "native_transfer"


def enqueue(host, board, cfg, task, folder, request, pins):
    """Start an isolated adapter once from a verified Paperclip event. Never post another message."""
    from project_transfer import proposal

    check(task["id"] == folder.name and task["status"] == "backlog")
    check(request == read(folder / "request.json") and pins == read(folder / "pins.json"))
    lead = read(folder / "lead.json")
    check(
        lead["agent"] == cfg["lead"] and lead["decision"] == "pass" and cfg["owner"] == board.user
    )
    proposal(pins, request["text"], request)
    directory = folder / "native-intake"
    directory.mkdir(exist_ok=True, mode=0o700)
    check(directory.resolve() == directory)
    finish.save(host, directory / "incoming.json", request)
    if (directory / "start.json").exists():
        return observe_launch(task, folder, request)
    host.vd.journal(directory, "start", "started")
    with (directory / "driver.log").open("xb") as log:
        proc = subprocess.Popen(
            [sys.executable, "-IB", "-u", str(Path(__file__).resolve()), host.HERE, directory],
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
    PROCESSES[task["id"]] = proc
    finish.save(host, directory / "process.json", dict(pid=proc.pid, message=request["message"]))
    return "native_transfer"


def main(runtime, directory):
    os.umask(0o077)
    sys.path.insert(0, str(runtime))
    import host
    import project_profile

    host.installed()
    project_profile.REGISTRATION = host.HERE / "project-registration.json"

    sys.path.insert(0, str(Path(__file__).resolve().parent))
    lock = host.ROOT / "evidence/coordinator/native-transfer.lock"
    with lock.open("a") as stream:
        fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        run = Run(host, directory)
        try:
            run.launch()
        except Exception:
            if hasattr(run, "native") and (run.native / "reservation.json").exists():
                import project_recovery

                flag = run.folder / "hold.json"
                if flag.exists() and flag.samefile(run.native / "reservation.json"):
                    project_recovery.queue(
                        host,
                        run.folder,
                        "reserved-" + change.fingerprint(read(flag))[:16],
                        "The offline handoff stopped while reserved. The reviewed scope is preserved. "
                        "Inspect the delivery worker before resuming. No owner decision was recorded.",
                    )
            raise


if __name__ == "__main__":
    sys.modules["project_handoff"] = sys.modules[__name__]
    main(*(Path(arg).resolve(strict=True) for arg in sys.argv[1:]))
