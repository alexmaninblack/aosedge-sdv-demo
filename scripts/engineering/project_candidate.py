# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
"""Confine generation to an export. Seal and test its content in a separate private clone."""

import json
import math
import os
from pathlib import Path
import re
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
from uuid import UUID

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
import vision_candidate as source
from vision_execution import check, digest, read

git = source.git
SIGNER = "alexmaninblack <Alex@agizim.com>"
REPLAY = "tests/assessment_replay.py"
RULES = """For changes requiring the paired Assessment comparison, propose the following interface
at test design, confirm it in the implementation plan and stop for a conflict. The signed
candidate supplies tests/assessment_replay.py, an isolated synthetic replay using only
the source under its current working directory. The host supplies the same file to both
revisions, via isolated Python without project site paths. With no arguments it emits
one JSON object, keys workload (fixed input and configuration SHA256), parity (SHA256
over the same fixed input prefix's ordered validated payloads, capture IDs and validity),
clock ('monotonic_ns'), resolutionNs, warmupNs, elapsedNs and latenciesNs (array of
per-result receipt to matching ACCEPTED latency in ns, after warm-up). No devices,
models, network or filesystem writes. The host alternates 20 pairs, requires 30 seconds
warm-up and >=120 seconds and >=1000 results per arm, uses nearest rank p95 and paired
Student t bounds (df 19). Keep all observations. Delivery requires both upper bounds
<= 0. No promises of a pass. Separate signed verification will run this long comparison,
not the fast unit checkpoint. Do not execute it or sign in the native agent."""


def command(cfg, task):
    name = task["identifier"].lower()
    check(re.fullmatch(r"[a-z]+-\d+", name) and re.fullmatch(r"/[\w./-]+", cfg["python"]))
    return cfg["python"] + " -I -B changes/" + name + "/candidate/tools/check.py"


def work(scope, task):
    path = scope.parents[4] / "changes" / task["identifier"].lower() / "candidate"
    check(path.resolve() == path and path.is_relative_to(scope.parents[4] / "changes"))
    return path


def clone(cfg, root, base):
    check(re.fullmatch("[0-9a-f]{40}", base))
    git(
        root.parent,
        "clone",
        "--no-local",
        "--no-checkout",
        "--",
        cfg["source"],
        str(root),
    )
    git(root, "remote", "remove", "origin")
    git(root, "-c", "core.hooksPath=/dev/null", "checkout", "--detach", base)
    check(git(root, "rev-parse", "HEAD") == base and not git(root, "status", "--porcelain"))


def manifest(path):
    result = {}
    for file in path.rglob("*"):
        if file.relative_to(path).parts[0] == ".git":
            continue
        check(not file.is_symlink() and file.resolve() == file)
        if file.is_dir():
            continue
        check(file.is_file() and file.stat().st_nlink == 1)
        result[file.relative_to(path).as_posix()] = digest(file.read_bytes())
    check(result)
    return result


def prepare(host, cfg, task, scope, folder, record):
    check(record.get("kind") == "implementation" and record["answer"] == "accepted")
    dest = work(scope, task)
    base = read(folder / "pins.json")["main"]
    home = folder / "signed"
    if not (home / "plan.json").exists():
        check(
            not dest.exists() and not home.exists(),
            "Inspect the isolated candidate before continuing",
        )
        home.mkdir(mode=0o700)
        clone(cfg, home / "candidate", base)
        shutil.copytree(
            home / "candidate",
            dest,
            ignore=shutil.ignore_patterns(".git"),
            symlinks=True,
        )
        check(manifest(dest) == manifest(home / "candidate"))
        host.write(home / "plan.json", record)
    original = read(home / "plan.json")
    if original == record:
        return
    # A corrected plan needs its own owner receipt. Never overwrite the first
    # approval, reset the export or carry implementation work into a new plan.
    repo = home / "candidate"
    check(
        original["interaction"] != record["interaction"]
        and original["target"]["issueId"] == record["target"]["issueId"] == task["id"]
        and original["target"]["revisionId"] != record["target"]["revisionId"]
        and not (home / "patch.json").exists()
        and git(repo, "rev-parse", "HEAD") == base
        and not git(repo, "status", "--porcelain")
        and not (dest / ".git").exists()
        and manifest(dest) == manifest(repo),
        "A revised plan requires an unchanged isolated candidate",
    )
    receipt = home / ("plan-" + str(UUID(record["interaction"])) + ".json")
    if not receipt.exists():
        host.write(receipt, record)
    check(read(receipt) == record)


def conflicts(pins, names):
    """Apply one target policy to both the proposed work and the final diff."""
    app = Path(pins["entry"]).parent.as_posix()
    pattern = re.compile(
        re.escape(app) + r"/\w+\.py|tests/(?:test_\w+|assessment_replay)\.py|docs/[\w/-]+\.md"
    )
    errors = []
    for name in sorted(set(names)):
        if not re.fullmatch(r"[\w./-]+", name):
            errors.append("Use literal repository-relative file paths.")
            continue
        if ".." in Path(name).parts or Path(name).as_posix() != name or not pattern.fullmatch(name):
            errors.append(f"`{name}` is outside the component, tests or documentation scope.")
        for row in pins["openWork"]:
            if name in row["files"]:
                pr = "PR #" + str(row["number"]) if "number" in row else "open work"
                errors.append(f"`{name}` overlaps {pr}.")
    if not all(any(n.startswith(p) for n in names) for p in (app + "/", "tests/test_", "docs/")):
        errors.append("Specify implementation, regression checks and documentation under `docs/`.")
    return errors


def allowed(pins, names):
    errors = conflicts(pins, names)
    check(not errors, " ".join(errors))


def plan_rules(pins):
    """Give the planner the same boundaries before it proposes any file edits."""
    app = Path(pins["entry"]).parent.as_posix()
    blocked = sorted({f for row in pins["openWork"] for f in row["files"]})
    return (
        "In the implementation plan use '## Ordered implementation steps'. Name every "
        "product file to change there as a literal repository-relative path in inline code. "
        "Keep read-only references and excluded files in a different section. "
        f"Include {app}/*.py, tests/test_*.py and docs/*.md. Only the required paired "
        "comparison may also use tests/assessment_replay.py. No root README edits. "
        "Exclude all pinned open PR files (data only): " + json.dumps(blocked) + ". "
    )


def plan_conflicts(pins, task, plan):
    """Check concrete targets in ordered steps, never examples in the test contract."""
    sections = re.findall(
        r"^## Ordered implementation steps\s*$(.*?)(?=^#{1,2} |\Z)",
        plan,
        re.M | re.S | re.I,
    )
    if len(sections) != 1:
        return ["List the files to edit under one **Ordered implementation steps** heading."]
    # A revision can explicitly rule out a former target. Strip only a single
    # excluded filename, leaving any subsequent positive edits in scope.
    steps = re.sub(
        r"\b(?:do not|never)\s+(?:edit|update|change|modify|touch)\s+`?[\w./-]+\.\w+`?",
        " ",
        sections[0],
        flags=re.I,
    )
    prefix = "changes/" + task["identifier"].lower() + "/candidate/"
    paths = {name.removeprefix(prefix) for name in re.findall(r"`([^`\n]+\.[\w-]+)`", steps)}
    # Do not let an unquoted edit bypass the declared targets.
    bare = re.sub(r"`[^`\n]+`", " ", steps)
    paths.update(
        name.removeprefix(prefix)
        for name in re.findall(
            r"\b(?:target|edit|update|modify|create|write|change|add|replace)\s+(?:the\s+)?"
            r"([\w./-]+\.[a-z][\w-]*)\b",
            bare,
            re.I,
        )
    )
    return conflicts(pins, paths)


def reference(repo, base):
    """Read only the two runtime packages from the pinned tree, never the draft."""
    check(re.fullmatch("[0-9a-f]{40}", base) and repo.resolve() == repo)
    roots = ("apps/assessment/vision_assessment", "common/vision_common")
    files = {}
    tree = source.cmd(repo, "git", "ls-tree", "-r", "-z", base, "--", *roots)
    for row in tree.decode().split("\0"):
        if not row:
            continue
        meta, name = row.split("\t")
        mode, kind, oid = meta.split()
        if not name.endswith(".py"):
            continue
        check(mode in ("100644", "100755") and kind == "blob")
        check(str(Path(name).parent) in roots and re.fullmatch(r"\w+\.py", Path(name).name))
        files[name] = source.cmd(repo, "git", "cat-file", "blob", oid)
    check(roots[0] + "/__main__.py" in files and roots[1] + "/protocol.py" in files)
    return files


def fixture(repo, base, dest, *, prepare=False):
    """Materialize once, then verify every byte and mode on each handoff."""
    sources = reference(repo, base)
    prefix = ".tmp/verification-base/" + base
    root = dest / prefix
    check(root.resolve() == root and not root.is_symlink())
    if prepare and not root.exists():
        root.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=root.parent) as tmp:
            stage = Path(tmp) / base
            for name, content in sources.items():
                file = stage / name
                file.parent.mkdir(parents=True, exist_ok=True)
                file.write_bytes(content)
                file.chmod(0o400)
            for directory in [p for p in stage.rglob("*") if p.is_dir()]:
                directory.chmod(0o500)
            stage.rename(root)
            root.chmod(0o500)
    expected = {name: digest(raw) for name, raw in sources.items()}
    check(root.is_dir() and manifest(root) == expected, "Pinned comparison input changed")
    for path in [root, *root.rglob("*")]:
        check(not path.is_symlink() and path.name != ".git" and not path.stat().st_mode & 0o222)
    return {prefix + "/" + name: value for name, value in expected.items()}


def product_files(path, folder):
    """Exclude exactly the authenticated fixture, never a scratch directory or glob."""
    current = manifest(path)
    pin = folder / "unit-parity/fixture.json"
    if pin.exists():
        base = read(folder / "pins.json")["main"]
        expected = fixture(folder / "signed/candidate", base, path)
        check(expected == read(pin))
        for name, value in expected.items():
            check(current.pop(name) == value)
    return current


def freeze(host, scope, task, folder):
    """Keep signing credentials and the Git database outside the generator's workspace."""
    return seal_export(host, work(scope, task), folder)


def seal_export(host, path, folder):
    """Pin one validated offline export, regardless of the workflow that prepared it."""
    home = folder / "signed"
    repo = home / "candidate"
    pins = read(folder / "pins.json")
    check((home / "plan.json").exists() and not (path / ".git").exists())
    current = product_files(path, folder)
    if not (home / "patch.json").exists():
        check(git(repo, "rev-parse", "HEAD") == pins["main"])
        base = manifest(repo)
        check(base.keys() <= current.keys(), "Unexpected deletion")
        names = sorted(n for n, v in current.items() if base.get(n) != v)
        allowed(pins, names)
        for name in names:
            content = (path / name).read_bytes()
            check(0 < len(content) <= 150000 and b"\0" not in content)
            content.decode()
            dest = repo / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(content)
        git(repo, "add", "--", *names)
        git(repo, "diff", "--cached", "--check")
        check(sorted(git(repo, "diff", "--cached", "--name-only").splitlines()) == names)
        patch = git(repo, "diff", "--cached", "--no-ext-diff")
        check(0 < len(patch) < 72000)
        host.write(
            home / "patch.json",
            dict(
                files=current,
                names=names,
                base=pins["main"],
                tree=git(repo, "write-tree"),
                patch=patch,
                digest=digest(patch.encode()),
                component=Path(pins["entry"]).parts[1],
            ),
        )
    seal = read(home / "patch.json")
    repo_files = (
        product_files(repo, folder)
        if (repo / ".tmp/verification-base").exists()
        else manifest(repo)
    )
    check(
        current == repo_files == seal["files"]
        and git(repo, "write-tree") == seal["tree"]
        and seal["base"] == pins["main"]
        and seal["digest"] == digest(seal["patch"].encode()),
        "Candidate changed after the review snapshot",
    )
    return seal


def commit(host, home, seal, task, owner):
    check(owner["kind"] == "sign" and owner["answer"] == "accepted")
    repo = home / "candidate"
    head = git(repo, "rev-parse", "HEAD")
    if head == seal["base"]:
        host.vd.journal(home, "commit", "started")
        import textwrap

        request = (
            task["description"].split("## Requested outcome\n", 1)[1].split("\n\n", 1)[0].strip()
        )
        subject = (
            seal["component"]
            + ": "
            + textwrap.shorten(request.split(". ")[0], width=56, placeholder="…")
        )
        body = textwrap.fill(request, width=75, break_long_words=False)
        if owner.get("channel") == "delegated":
            subject = owner["subject"]
            check(
                subject.startswith(seal["component"] + ": ")
                and len(subject) <= 72
                and subject.isprintable()
            )
            body = "\n\n".join(textwrap.fill(line, width=75) for line in owner["rationale"])
            check(not re.search(r"(?im)^[\w-]+-by:", body))
        message = (
            subject
            + "\n\n"
            + body
            + "\n\n"
            + task["identifier"]
            + " tracks the approved scope and offline verification.\nThe signed revision requires fresh QA and independent review.\n\nSigned-off-by: "
            + SIGNER
        )
        check("signed-off-by:" not in request.lower())
        git(
            repo,
            "-c",
            "core.hooksPath=/dev/null",
            "-c",
            "user.name=alexmaninblack",
            "-c",
            "user.email=Alex@agizim.com",
            "commit",
            "--author",
            SIGNER,
            "-m",
            message,
        )
        head = git(repo, "rev-parse", "HEAD")
    check(
        (home / "commit.json").exists()
        and git(repo, "rev-parse", "HEAD^") == seal["base"]
        and git(repo, "rev-parse", "HEAD^{tree}") == seal["tree"]
        and git(repo, "show", "-s", "--format=%an <%ae>") == SIGNER
        and git(repo, "show", "-s", "--format=%B").endswith("Signed-off-by: " + SIGNER)
        and not git(repo, "status", "--porcelain")
    )
    return head


def execute(cfg, repo, args, timeout, *, observe=False):
    """Run isolated Python. Return the exit status too when collecting failure evidence."""
    with tempfile.TemporaryDirectory(dir=repo.parent) as tmp:
        # Keep host user data and the other SSD workspaces out of the replay.
        readable = [
            str(repo.resolve()),
            str(Path(tmp).resolve()),
            str(Path(cfg["python"]).parent.parent.resolve()),
        ]
        if args and Path(args[0]).is_absolute():
            check(Path(args[0]) == repo.parent / "candidate" / REPLAY)
            readable.append(args[0])
        policy = (
            "(version 1) (allow default) (deny network*) (deny file-write*) "
            '(deny file-read-data (subpath "/Users") (subpath "/Volumes") (subpath "/private/tmp")) '
            "(allow file-read-data "
            + " ".join("(subpath " + json.dumps(p) + ")" for p in readable)
            + ") "
            "(allow file-write* (subpath " + json.dumps(str(Path(tmp).resolve())) + "))"
        )
        out = subprocess.run(
            ["/usr/bin/sandbox-exec", "-p", policy, cfg["python"], "-I", "-B", *args],
            cwd=repo,
            stdin=subprocess.DEVNULL,
            env={"TMPDIR": tmp, "PATH": "/usr/bin:/bin", "LC_ALL": "C"},
            capture_output=True,
            timeout=timeout,
        )
        if observe:
            return out
        check(out.returncode == 0, "Isolated verification failed")
        return out.stdout, out.stderr


def suite(cfg, repo, head):
    check(git(repo, "rev-parse", "HEAD") == head and not git(repo, "status", "--porcelain"))
    pin = repo.parent.parent / "unit-parity/fixture.json"
    if repo.name == "candidate" and pin.exists():
        base = read(pin.parent.parent / "pins.json")["main"]
        check(fixture(repo, base, repo, prepare=True) == read(pin))
    out, err = execute(cfg, repo, ["tools/check.py"], 80)
    if repo.name == "candidate" and pin.exists():
        check(fixture(repo, base, repo) == read(pin))
    log = (out + err).decode()
    (count,) = re.findall(r"^Ran ([1-9]\d*) tests? in ", log, re.M)
    check(log.rstrip().endswith("\nOK") and not git(repo, "status", "--porcelain"))
    return dict(revision=head, tests=int(count), log=log, sha256=digest(log.encode()))


def sample(item, wall):
    """Recalculate the per-arm metrics, including duration and clock eligibility."""
    times = item["latenciesNs"]
    check(
        isinstance(times, list)
        and len(times) >= 1000
        and all(type(t) is int and t >= 0 for t in times)
    )
    check(
        item["clock"] == "monotonic_ns"
        and type(item["resolutionNs"]) in (int, float)
        and 0 < item["resolutionNs"] <= 1e9
        and item["warmupNs"] >= 30e9
        and item["elapsedNs"] >= 120e9
        and sum(times) <= item["elapsedNs"]
        and item["warmupNs"] + item["elapsedNs"] <= wall
    )
    check(all(re.fullmatch("[0-9a-f]{64}", item[k]) for k in ("workload", "parity")))
    return dict(
        throughput=len(times) * 1e9 / item["elapsedNs"],
        p95Ns=sorted(times)[math.ceil(0.95 * len(times)) - 1],
        count=len(times),
        seconds=item["elapsedNs"] / 1e9,
        warmup=item["warmupNs"] / 1e9,
    )


def comparison(rows):
    check(
        len(rows) == 40
        and len({r["workload"] for r in rows}) == 1
        and len({r["parity"] for r in rows}) == 1,
        "Incomplete replay or output mismatch",
    )
    diffs = {"throughput": [], "p95Ns": []}
    for i in range(20):
        pair = rows[2 * i : 2 * i + 2]
        check(
            [r["arm"] for r in pair]
            == (["base", "candidate"] if i % 2 == 0 else ["candidate", "base"])
        )
        base, candidate = pair[:: (-1 if i % 2 else 1)]
        diffs["throughput"].append(base["throughput"] - candidate["throughput"])
        diffs["p95Ns"].append(candidate["p95Ns"] - base["p95Ns"])
    bounds = {}
    for name, values in diffs.items():
        delta = statistics.mean(values)
        margin = 2.093024054408263 * statistics.stdev(values) / math.sqrt(20)
        bounds[name] = dict(lower=delta - margin, upper=delta + margin)
    status = (
        "pass"
        if all(b["upper"] <= 0 for b in bounds.values())
        else ("regression" if any(b["lower"] > 0 for b in bounds.values()) else "inconclusive")
    )
    return dict(
        status=status,
        bounds=bounds,
        method="Paired Student t, df 19, one-sided 97.5%, nearest-rank p95",
    )


def benchmark(home, config):
    cfg = read(config)
    job = read(home / "job.json")
    rows = []
    for i in range(40):
        arm = "base" if i % 4 in (0, 3) else "candidate"
        repo = home / arm
        check(git(repo, "rev-parse", "HEAD") == job[arm] and not git(repo, "status", "--porcelain"))
        probe = home / "candidate" / REPLAY
        check(digest(probe.read_bytes()) == job["probe"])
        start = time.monotonic_ns()
        out, _ = execute(cfg, repo, [str(probe)], 1200)
        data = json.loads(out)
        values = sample(data, time.monotonic_ns() - start)
        record = home / f"arm-{i:02}.json"
        with record.open("xb") as file:
            file.write(out)
        rows.append(
            dict(
                values,
                arm=arm,
                workload=data["workload"],
                parity=data["parity"],
                raw=digest(out),
                clock=data["clock"],
                resolutionNs=data["resolutionNs"],
            )
        )
    return dict(job=job, rows=rows, comparison=comparison(rows))


def measurements(host, home, head, seal):
    job = dict(
        base=seal["base"],
        candidate=head,
        probe=seal["files"][REPLAY],
        runtime=read(host.HERE / "execution.json")["python"],
    )
    if not (home / "job.json").exists():
        check(git(home / "base", "rev-parse", "HEAD") == seal["base"])
        host.write(home / "job.json", job)
    check(read(home / "job.json") == job)
    if not (home / "measure.json").exists():
        host.vd.journal(home, "measure", "started")
        proc = subprocess.Popen(
            [
                sys.executable,
                "-I",
                "-B",
                str(Path(__file__).resolve()),
                str(home),
                str(host.HERE / "execution.json"),
            ],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        host.write(home / "observer.json", dict(pid=proc.pid, started=time.time()))
        return None
    if not (home / "comparison.json").exists():
        observer = read(home / "observer.json")
        check(time.time() - observer["started"] < 50000, "Measurement timeout")
        os.kill(observer["pid"], 0)
        return None
    ret = read(home / "comparison.json")
    check(ret.get("job") == job, "Measurement failed. Inspect the retained arm evidence.")
    check(
        all(
            row["raw"] == digest((home / f"arm-{i:02}.json").read_bytes())
            for i, row in enumerate(ret["rows"])
        )
    )
    check(comparison(ret["rows"]) == ret["comparison"])
    return ret


if __name__ == "__main__":
    home = Path(sys.argv[1])
    try:
        result = benchmark(home, Path(sys.argv[2]))
    except Exception as exc:
        result = dict(failure=type(exc).__name__)
    tmp = home / "comparison.partial"
    tmp.write_text(json.dumps(result))
    tmp.replace(home / "comparison.json")
