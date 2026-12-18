# SPDX-FileCopyrightText: 2026 EPAM Systems, Inc.
# SPDX-License-Identifier: MIT
"""Diagnose completed non-passing performance runs without reopening Build and Test."""

import json
import statistics
from uuid import UUID

import project_candidate as candidate
import project_finish as finish
import project_method as method
import project_rework as rework
import project_workflow as wf
import vision_dispatch as dispatch
import vision_execution as ec
from vision_execution import check, digest, read

ROLES = ("engineer", "qa", "reviewer", "lead")
LABELS = ("Engineering", "QA", "Independent review", "Project decision")
NONPASS = ("inconclusive", "regression")
RETIRED = (
    "The signed-off revision and completed comparison already exist under separate local "
    "operator authorization. The duplicate request is withdrawn. No Board response was made."
)
DONE = "performance_diagnosed"


def home_for(folder):
    home = folder / "signed/performance-review"
    check(home.resolve() == home)
    return home


def active(folder, saved):
    return (
        saved.get("kind") == "workflow"
        and saved.get("action") == "sign"
        and (home_for(folder) / "request.json").is_file()
    )


def audit(samples, row):
    """Check one original run. The measurement harness already checked wall time live."""
    times = samples["latenciesNs"]
    size = len(times)
    check(
        size == row["count"]
        and size >= 1000
        and samples["clock"] == row["clock"] == "monotonic_ns"
        and samples["resolutionNs"] == row["resolutionNs"]
        and 0 < row["resolutionNs"] <= 1e9
        and samples["warmupNs"] / 1e9 == row["warmup"] >= 30
        and samples["elapsedNs"] / 1e9 == row["seconds"] >= 120
        and all(type(t) is int and t >= 0 for t in times)
        and sum(times) <= samples["elapsedNs"]
        and row["throughput"] == size * 1e9 / samples["elapsedNs"]
        and row["p95Ns"] == sorted(times)[(95 * size - 1) // 100]
        and all(row[k] == samples[k] for k in ("parity", "workload")),
        "Raw performance samples disagree with the runner",
    )


def analysis(measured):
    """Use all paired results and the approved estimator. Never move a limit."""
    rows = measured["rows"]
    decision = candidate.comparison(rows)
    check(decision == measured["comparison"] and decision["status"] in NONPASS)
    pairs = []
    for i in range(0, 40, 2):
        left, right = rows[i : i + 2]
        base, staged = (left, right) if left["arm"] == "base" else (right, left)
        pairs.append(
            dict(
                pair=i // 2 + 1,
                first=left["arm"],
                throughputLoss=base["throughput"] - staged["throughput"],
                p95IncreaseNs=staged["p95Ns"] - base["p95Ns"],
            )
        )
    metrics = {}
    for key in ("throughputLoss", "p95IncreaseNs"):
        diff = [p[key] for p in pairs]
        metrics[key] = dict(
            mean=statistics.mean(diff),
            sampleDeviation=statistics.stdev(diff),
            worse=sum(x > 0 for x in diff),
            better=sum(x < 0 for x in diff),
            byFirstArm={
                a: statistics.mean(p[key] for p in pairs if p["first"] == a)
                for a in ("base", "candidate")
            },
        )
    return dict(
        head=measured["job"]["candidate"],
        base=measured["job"]["base"],
        status=decision["status"],
        bounds=decision["bounds"],
        method=decision["method"],
        units="Results/s lost and ns added. Positive means worse. Order groups are descriptive only.",
        samples=sum(r["count"] for r in rows),
        minimumCount=min(r["count"] for r in rows),
        minimumWarmup=min(r["warmup"] for r in rows),
        minimumDuration=min(r["seconds"] for r in rows),
        metrics=metrics,
        pairs=pairs,
        workload=rows[0]["workload"],
        parity=rows[0]["parity"],
    )


def evidence(host, board, cfg, task, folder, scope, saved, *, full):
    """Read the exact comparison and patch only. Never invoke a launcher or sign anything."""
    signed = folder / "signed"
    repo = signed / "candidate"
    seal = candidate.freeze(host, scope, task, folder)
    measured = read(signed / "comparison.json")
    job = read(signed / "job.json")
    head = job["candidate"]
    fast = read(signed / "fast.json")
    check(
        saved["action"] == "sign"
        and saved["stage"] == wf.BUILD
        and saved == read(folder / "checkpoint.json")
        and saved["target"]["issueId"] == task["id"] == folder.name
        and task["status"] == "in_review"
        and not task.get("executionRunId")
        and len({cfg[k] for k in (*ROLES, "agent")}) == 5
        and not any(
            (signed / name).exists()
            for name in (
                "verified.json",
                "qa-suite.json",
                "host-return.json",
                "published.json",
                "push.json",
                "open-pr.json",
            )
        )
        and (signed / "commit.json").is_file()
        and (signed / "measure.json").is_file()
        and measured["job"]
        == job
        == dict(
            base=seal["base"],
            candidate=head,
            probe=seal["files"][candidate.REPLAY],
            runtime=cfg["python"],
        )
        and candidate.git(repo, "rev-parse", "HEAD^") == seal["base"]
        and candidate.git(repo, "rev-parse", "HEAD^{tree}") == seal["tree"]
        and candidate.git(repo, "show", "-s", "--format=%B").endswith(
            "Signed-off-by: " + candidate.SIGNER
        )
        and candidate.git(repo, "diff", "--no-ext-diff", seal["base"], head) == seal["patch"],
        "Performance review requires the exact isolated signed revision",
    )
    for name in ("base", "candidate"):
        row = fast[name]
        check(
            row["revision"] == job[name] == candidate.git(signed / name, "rev-parse", "HEAD")
            and not candidate.git(signed / name, "status", "--porcelain")
            and row["tests"] == rework.count(row["log"])
            and digest(row["log"].encode()) == row["sha256"]
        )
    check(fast["candidate"]["tests"] > fast["base"]["tests"])
    state = finish.original(scope, folder)
    offline = read(signed / "offline.json") if (signed / "offline.json").exists() else None
    check(wf.fingerprint(finish.sign_card(state, seal, offline)["packet"]) == saved["packet"])
    method.pinned(cfg, task, folder, scope)
    instructions = wf.directory(scope, wf.CODE) / method.TESTS
    check(
        digest(instructions.read_bytes()) == read(folder / "unit-method/scope.json")["instructions"]
    )
    result = analysis(measured)
    path = "/api/issues/" + task["id"] + "/documents/"
    for key, pin in (
        (saved["target"]["key"], saved["document"]),
        ("paired-results", read(signed / "paired-results/document.json")),
    ):
        doc = board.call(path + key)
        check(
            pin
            == dict(
                document=doc["id"],
                revision=doc["latestRevisionId"],
                digest=digest(doc["body"].strip().encode()),
            )
        )
    check(json.loads(doc["body"].split("~~~json")[1].split("~~~")[0]) == measured)
    signatures = []
    check(len(list(signed.glob("arm-*.json"))) == 40)
    for i, row in enumerate(measured["rows"]):
        src = signed / f"arm-{i:02}.json"
        check(src.is_file() and src.resolve() == src)
        stat = src.stat()
        signatures.append([stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns])
        if full:
            data = src.read_bytes()
            check(digest(data) == row["raw"], "Original performance samples changed")
            audit(json.loads(data), row)
    return dict(
        task=task["id"],
        checkpoint=wf.fingerprint(saved),
        assignment=wf.fingerprint(task["description"]),
        patch=seal["digest"],
        tree=seal["tree"],
        signed=head,
        baseline=seal["base"],
        comparison=wf.fingerprint(measured),
        measurements=wf.fingerprint(signatures),
        fast=wf.fingerprint(fast),
        roles={r: cfg[r] for r in ROLES},
        result=result,
    )


def guard(board, cfg, task, folder, saved, local):
    """External evidence permits diagnosis only, never a response on behalf of the owner."""
    import project_exception

    path = "/api/issues/" + task["id"]
    rows = board.call(path + "/interactions")
    event = project_exception.pending_event(folder, rows, cfg)
    (item,) = (r for r in rows if r["id"] == saved["interaction"])
    wf.validate_card(item, saved["card"])
    check(
        board.user == cfg["owner"] == item["addresseeUserId"]
        and item["companyId"] == cfg["company"]
        and item["issueId"] == task["id"]
        and item["payload"]["target"] == saved["target"]
        and not any(
            r["status"] == "pending"
            and r["id"] != item["id"]
            and (event is None or r.get("idempotencyKey") != event)
            for r in rows
        )
    )
    if local:
        check(item["createdByUserId"] == board.user)
        if item["status"] == "pending":
            return
        check(
            (home_for(folder) / "withdraw.json").exists()
            and item["status"] == "cancelled"
            and item["result"]["outcome"] == "withdrawn"
            and item["result"]["reason"] == RETIRED
        )
    else:
        owner = wf.resolve(board, dict(cfg, parent=task["id"]), saved, event)
        check(
            owner["kind"] == "sign"
            and owner["answer"] == "accepted"
            and owner
            == read(folder / "transitions" / str(UUID(saved["interaction"])) / "owner.json")
        )


def begin(host, board, cfg, task, folder, scope, *, local=None):
    """Pin a completed non-pass. Import an already authorized local run only by explicit enrollment."""
    saved = read(folder / "checkpoint.json")
    check(not (folder / "hold.json").exists() and task["id"] == folder.name)
    guard(board, cfg, task, folder, saved, local is not None)
    proof = evidence(host, board, cfg, task, folder, scope, saved, full=True)
    if local is not None:
        auth = local["authorization"]
        receipt = local["candidate"]
        check(
            auth["kind"] == "sign"
            and auth["answer"] == "accepted"
            and auth["paperclipResolution"] is False
            and auth["task"] == task["identifier"]
            and auth["identity"] == candidate.SIGNER
            and auth["document"] == saved["document"]["digest"]
            and auth["target"] == saved["target"]
            and auth["tree"] == receipt["tree"] == proof["tree"]
            and auth["patch"] == receipt["patch"] == proof["patch"]
            and auth["base"] == receipt["base"] == proof["baseline"]
            and receipt["head"] == proof["signed"]
            and not (folder / "transitions" / str(UUID(saved["interaction"]))).exists()
            and local["comparisonDigest"]
            == digest((folder / "signed/comparison.json").read_bytes()),
            "Local record does not match the previously tested revision",
        )
    home = home_for(folder)
    home.mkdir(mode=0o700, exist_ok=True)
    finish.save(host, home / "request.json", dict(proof=proof, local=local))
    return "await_performance_review"


def finished(folder):
    home = home_for(folder)
    first = home / "complete.json"
    if not first.is_file():
        return False
    return read(first)["action"] != "investigate" or (home / "intervals/complete.json").is_file()


def settled(folder):
    """A return to the project requires an authenticated project decision."""
    location = home_for(folder) / "resolution"
    path = location / "complete.json"
    if not path.is_file():
        return False
    result = read(path)
    if result["disposition"]["route"] != "return_to_project":
        return True
    receipt = location / "handoff/received.json"
    if not receipt.is_file():
        return False
    handoff = read(receipt)
    if handoff["source"] != wf.fingerprint(result):
        return False
    if handoff["findings"]["lead"]["decision"] != "investigate":
        return True
    audit = receipt.parent / "reconciled.json"
    return audit.is_file() and read(audit)["source"] == wf.fingerprint(handoff)


def interval_data(measured, samples):
    """For the serial adapter only, n receipts and acknowledgements contain n-1 gaps."""
    check(len(measured["rows"]) == 40)
    runs = []
    for i, row in enumerate(measured["rows"]):
        value = samples(i, row)
        audit(value, row)
        n = row["count"]
        total = sum(value["latenciesNs"])
        elapsed = value["elapsedNs"]
        runs.append(
            dict(
                pair=i // 2 + 1,
                arm=row["arm"],
                count=n,
                elapsedNs=elapsed,
                sumLatencyNs=total,
                meanBetweenNs=(elapsed - total) / (n - 1),
            )
        )
    pairs = []
    for i in range(0, 40, 2):
        by_arm = {r["arm"]: r["meanBetweenNs"] for r in runs[i : i + 2]}
        check(set(by_arm) == {"base", "candidate"})
        pairs.append(by_arm["candidate"] - by_arm["base"])
    return dict(
        runs=runs,
        meanNs={
            k: statistics.fmean(r["meanBetweenNs"] for r in runs if r["arm"] == k)
            for k in ("base", "candidate")
        },
        meanDifferenceNs=statistics.fmean(pairs),
        sampleDeviationNs=statistics.stdev(pairs),
        higher=sum(v > 0 for v in pairs),
        lower=sum(v < 0 for v in pairs),
        boundary="First measured receipt to final matching ACK, serial non-overlapping intervals. "
        "Subtract the sum of all receipt-to-ACK latencies and divide by count minus one per arm. "
        "This is time between publications including other loop work. No per-call timing is available.",
    )


def follow_up(folder, proof, first):
    """Exactly one evidence-only extension after an investigation. No free-text commands."""
    signed = folder / "signed"
    check(first["action"] == next_action(first["findings"]) == "investigate")
    measured = read(signed / "comparison.json")
    check(wf.fingerprint(measured) == proof["comparison"])
    probe = (signed / "candidate" / candidate.REPLAY).read_bytes()
    check(digest(probe) == measured["job"]["probe"])
    # The interval identity requires these exact serial start/end boundaries.
    check(
        all(
            bound in probe
            for bound in (
                b"self.measured_start=self.receipt",
                b"self.latencies.append(ack-self.receipt)",
                b"self.last_ack=ack",
                b"elapsedNs=measured.last_ack-measured.measured_start",
            )
        ),
        "Unknown measurement boundaries. Do not infer publication intervals",
    )

    def samples(i, row):
        data = (signed / f"arm-{i:02}.json").read_bytes()
        check(digest(data) == row["raw"])
        return json.loads(data)

    intervals = interval_data(measured, samples)
    result = dict(proof["result"], intervals=intervals)
    return dict(
        proof, result=result, origin=first["report"], lead=first["findings"]["lead"]["reason"]
    )


def interval_summary(report):
    item = report["intervals"]
    return (
        "### Time between publications\n\n"
        "The measured interval starts at the first receipt and ends at the final acknowledgement. "
        "For each run, subtract the sum of the measured latencies and divide by the number of "
        "acknowledgements minus one. Average the 20 resulting means per revision.\n\n"
        f"Baseline **{item['meanNs']['base'] / 1000:.3f} µs** · candidate "
        f"**{item['meanNs']['candidate'] / 1000:.3f} µs**. The candidate gap was longer in "
        f"{item['higher']} pairs and shorter in {item['lower']}. "
        "This includes all work between publications. It cannot isolate a single call. "
        "These descriptive values do not change the acceptance test.\n\n"
    )


def briefing(task, folder, proof, role, findings):
    """Present evidence in the assignment. Keep the delivery verdict immutable."""
    signed = folder / "signed"
    report = proof["result"]
    brief = dict(
        assignment=task["description"],
        revision=proof["signed"],
        base=proof["baseline"],
        evidence=wf.fingerprint(proof),
        status=report["status"],
        limits="NFR2 and AC1.7.4 remain open. Both upper bounds must be at most zero. "
        "A strictly positive lower bound proves regression. Otherwise a positive upper bound "
        "is inconclusive. Use all 20 pairs. Never rerun to pass, drop samples, relax the "
        "threshold, approve delivery or infer causality from a mean. Only diagnose the result.",
        nextAction="Use investigate for a concrete analysis of existing evidence, repair for an "
        "in-scope remedy or escalate only for a material conflict requiring an owner decision. "
        "Recommend a bounded action and explain the evidence. A failed gate alone is not a conflict.",
        prior={
            k: dict(task=v["identifier"], route=v["decision"], reason=v["reason"])
            for k, v in findings.items()
        },
    )
    if role in ("engineer", "reviewer"):
        entry = read(folder / "pins.json")["entry"]
        brief["change"] = candidate.git(
            signed / "candidate",
            "diff",
            "--no-ext-diff",
            proof["baseline"],
            proof["signed"],
            "--",
            entry,
        )
        probe = (signed / "candidate" / candidate.REPLAY).read_text()
        brief["adapter"] = probe[probe.index("class Harness:") :]
    if role in ("reviewer", "lead"):
        brief["measurements"] = report
    if "intervals" in report:
        brief.update(
            intervals=True,
            lead=proof["lead"],
            nextAction="Assess attribution only. Use unverified if a cause cannot be established. Stop after assessing the existing data.",
        )
    if role == "reviewer":
        measurements = (
            report["intervals"]["runs"]
            if "intervals" in report
            else read(signed / "comparison.json")["rows"]
        )
        source = json.dumps(measurements, indent=2)
        brief["pages"] = [source[i : i + 6700] for i in range(0, len(source), 6700)]
    return brief


def provide(host, board, cfg, task, child, slot, key, role, home, proof, *, operation=None):
    """Return records by default. Require a live, bound request for a scoped operation."""
    if not (slot / "request.json").exists():
        return
    call = read(slot / "request.json")
    check(
        call
        == read(slot / "inspected.json")
        == dict(run=call["run"], role=role, agent=cfg[role], key=key, task=child["id"])
    )
    receipt = home / (role + "-result.json")
    if not receipt.exists():
        project = board.call("/api/projects/" + cfg["project"])
        check(
            ec.candidate_context(
                cfg,
                project,
                task,
                child,
                dispatch.heartbeat(board, call["run"]),
                read(slot / "input.json"),
            )
            == role
        )
        if operation:
            check(read(slot / "input.json")["briefing"]["trial"] in ("preflight", "analysis"))
            result = operation()
            check(
                result["head"] == proof["signed"] and result["status"] == proof["result"]["status"]
            )
            finish.save(host, receipt, dict(dispatch=call, summary=result))
    summary = read(receipt)["summary"] if operation else proof["result"]
    value = finish.save(host, receipt, dict(dispatch=call, summary=summary))
    finish.save(host, slot / "result.json", value)


def collect(host, board, cfg, task, folder, proof):
    home = home_for(folder)
    if "intervals" in proof["result"]:
        home = home / "intervals"
    rows = board.call("/api/companies/" + cfg["company"] + "/issues?projectId=" + cfg["project"])
    findings = {}
    for role in ROLES[:-1] if "intervals" in proof["result"] else ROLES:
        brief = briefing(task, folder, proof, role, findings)
        child, slot, key = dispatch.assign(
            host, board, cfg, task, role, home, brief, rows, performance=True
        )
        if role in ec.OPERATORS:
            provide(host, board, cfg, task, child, slot, key, role, home, proof)
        finding = dispatch.decision(board, cfg, role, child, slot, key, home, performance=True)
        if not finding:
            return "await_performance_" + role
        check(finding["run"] not in [f["run"] for f in findings.values()])
        if role == "reviewer":
            stamp = {k: finding[k] for k in ("role", "run", "key", "agent", "task")}
            ec.verify_review_pages(slot, stamp, brief["pages"])
        findings[role] = finish.save(host, home / (role + "-finding.json"), finding)
    return findings


def next_action(findings):
    """Only a reviewed, unresolved owner decision can leave the engineering team."""
    check(
        set(findings) == set(ROLES) and all(f["decision"] in ec.ROUTES for f in findings.values())
    )
    lead = findings["lead"]["decision"]
    if lead == "escalate" and findings["reviewer"]["decision"] != "escalate":
        return "investigate"
    return lead


def publish(host, board, task, folder, request, findings):
    home = home_for(folder)
    result = request["proof"]["result"]
    key = "performance-diagnosis-" + result["head"][:12]
    follow = "intervals" in result
    if follow:
        home = home / "intervals"
        key = "performance-intervals-" + result["head"][:12]
        check(
            set(findings) == set(ROLES[:-1])
            and all(f["decision"] in ec.INTERVAL_ROUTES for f in findings.values())
        )
        action = (
            "repair" if all(f["decision"] == "repair" for f in findings.values()) else "unverified"
        )
    else:
        action = next_action(findings)
    title = {
        "investigate": "Continue engineering analysis",
        "unverified": "Timing analysis complete · Cause unverified",
        "repair": "Prepare a correction",
        "escalate": "Owner decision required",
    }[action]
    pairs = wf.docs.document_link(task, "paired-results")
    wf.docs.verify(board, task, pairs)
    why = (
        "The data allow a small slowdown and also allow an improvement. No regression is established."
        if result["status"] == "inconclusive"
        else "The lower bound for at least one degradation metric is positive."
    )
    body = (
        f"## {title}\n\n**NFR2 remains open · {result['status']}**\n\n{why} "
        f"The host checked all {len(result['pairs'])} pairs and {result['samples']:,} observations "
        f"on candidate `{result['head']}` and baseline `{result['base']}`. "
        f"[View the original comparison]({pairs}).\n\n"
        "The following decisions concern the diagnosis only. The signed candidate has no "
        "delivery approval. No additional measurements or changes to the acceptance rule were made.\n\n"
    )
    if follow:
        prev = request["proof"]["origin"]
        wf.docs.verify(board, task, prev)
        body += f"[Read the project lead's request]({prev})\n\n" + interval_summary(result)
    for role, label in zip(ROLES, LABELS):
        if role not in findings:
            continue
        d = findings[role]
        url = wf.docs.issue_link(d["identifier"]) + "#comment-" + str(UUID(d["comment"]))
        wf.docs.verify(board, task, url)
        # Keep the agent's text inert even when it quotes source or earlier comments.
        why = " ".join(d["reason"].split())
        for ch in "\\[]<>":
            why = why.replace(ch, "\\" + ch)
        body += f"### [{label} · {d['identifier']}]({url})\n\n{why}\n\n"
    if not follow and action != findings["lead"]["decision"]:
        body += "The reviewer did not confirm the requested escalation. Reconcile this within the team.\n\n"
    if request["local"]:
        body += "The local sign-off was already recorded outside Inbox. No Board response was submitted.\n"
    label = "Publication timing · " if follow else "Performance diagnosis · "
    url = finish.document(host, board, task, home, key, label + result["head"][:12], body)
    note = f"NFR2 remains {result['status']} on {result['head'][:12]}. [{title}]({url}). "
    note += (
        "A decision outside delegated scope is documented in the report."
        if action == "escalate"
        else "The retained data do not establish attribution. No repeat run or owner decision was requested."
        if action == "unverified"
        else "The project team owns the follow-up. No owner action is requested."
    )
    text = "Vision delivery automation · " + note

    def matches():
        return [
            r
            for r in board.call("/api/issues/" + task["id"] + "/comments")
            if r.get("authorUserId") == board.user and not r.get("deletedAt") and r["body"] == text
        ]

    if not matches():
        host.transition(board, task, "in_review", note, home)
    (comment,) = matches()
    return dict(
        action=action,
        report=url,
        comment=comment["id"],
        head=result["head"],
        status=result["status"],
        findings=findings,
    )


def advance(host, board, cfg, task, folder, scope, saved):
    """Resume only the diagnosis. Never call signing, benchmark or delivery entry points."""
    home = home_for(folder)
    request = read(home / "request.json")
    local = request["local"] is not None
    guard(board, cfg, task, folder, saved, local)
    proof = request["proof"]
    check(
        evidence(host, board, cfg, task, folder, scope, saved, full=False) == proof,
        "Performance inputs changed",
    )
    if (home / "complete.json").exists():
        first = read(home / "complete.json")
        check(first["head"] == proof["signed"] and first["status"] == proof["result"]["status"])
        if finished(folder):
            if settled(folder):
                import project_exception

                facts = project_exception.basis(folder)
                if facts:
                    return project_exception.advance(host, board, cfg, task, folder, proof, facts)
            import project_resolution

            return project_resolution.advance(host, board, cfg, task, folder, request)
        return intervals(host, board, cfg, task, folder, scope, saved, request, first)
    findings = collect(host, board, cfg, task, folder, proof)
    if isinstance(findings, str):
        return findings
    check(
        evidence(host, board, cfg, task, folder, scope, saved, full=True) == proof,
        "Recheck original performance evidence",
    )
    guard(board, cfg, task, folder, saved, local)
    if local:
        rework.withdraw(host, board, task, home, saved, reason=RETIRED)
    outcome = publish(host, board, task, folder, request, findings)
    finish.save(host, home / "complete.json", outcome)
    return DONE if finished(folder) else "await_performance_intervals"


def intervals(host, board, cfg, task, folder, scope, saved, request, first):
    home = home_for(folder) / "intervals"
    home.mkdir(mode=0o700, exist_ok=True)
    check(home.resolve() == home)
    path = home / "evidence.json"
    proof = request["proof"]
    for role, finding in first["findings"].items():
        check(finding == read(home.parent / (role + "-finding.json")))
    if not path.exists():
        finish.save(host, path, follow_up(folder, proof, first))
    stage = read(path)
    check(stage["origin"] == first["report"] and stage["signed"] == proof["signed"])
    findings = collect(host, board, cfg, task, folder, stage)
    if isinstance(findings, str):
        return findings.replace("performance_", "performance_intervals_")
    check(
        evidence(host, board, cfg, task, folder, scope, saved, full=False) == proof
        and follow_up(folder, proof, first) == stage
    )
    guard(board, cfg, task, folder, saved, request["local"] is not None)
    outcome = publish(host, board, task, folder, dict(request, proof=stage), findings)
    finish.save(host, home / "complete.json", outcome)
    return DONE
