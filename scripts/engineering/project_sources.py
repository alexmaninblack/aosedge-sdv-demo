# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
"""Attest a registered project against its own remote, contract and local specification."""

import hashlib
import json
from pathlib import Path
import re
import subprocess

import project_profile as profiles


def check(ok, reason="Source, workspace or contract mismatch."):
    profiles.require(ok, reason)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def cmd(cwd, *args):
    p = subprocess.run(args, cwd=cwd, stdin=subprocess.DEVNULL, capture_output=True, timeout=60)
    check(p.returncode == 0, "Source operation failed: " + args[0])
    return p.stdout


def git(cwd, *args):
    return cmd(cwd, "git", *args).decode().strip()


def workspace(profile, cfg, project):
    """Distinguish a private agent working directory from the primary Git workspace."""
    rows = project["workspaces"]
    check(project["id"] == cfg["project"] and project["companyId"] == cfg["company"])
    assigned = [w for w in rows if w["id"] == cfg["workspace"]]
    primary = [w for w in rows if w.get("isPrimary") is True]
    check(len(assigned) == len(primary) == 1, "Missing or ambiguous project workspace.")
    source = primary[0]
    for w in (assigned[0], source):
        check(w["projectId"] == cfg["project"] and w["companyId"] == cfg["company"])
    check(
        source["repoUrl"] == "https://github.com/" + profile["repository"] + ".git"
        and source["repoRef"] == profile["branch"],
        "Primary Git workspace does not match the project profile.",
    )
    check(
        assigned[0] == source or not assigned[0].get("repoUrl"), "Unexpected assignment repository."
    )
    return source["id"]


def collect(profile, host, cfg, draft, project, component):
    """Read Git objects without modifying a developer checkout or executing repository code."""
    profiles.registration(profile, cfg)
    profiles.check_trace(profile, draft)
    item = profiles.component(profile, component)
    check(project["id"] == cfg["project"] and project["companyId"] == cfg["company"])
    src = cfg["source"]
    repo = profile["repository"]
    url = f"https://github.com/{repo}.git"
    source_workspace = workspace(profile, cfg, project)
    check(git(src, "remote", "get-url", "origin") == url)
    main = (
        cmd(
            src,
            "gh",
            "api",
            "repos/" + repo + "/commits/" + profile["branch"],
            "--jq",
            ".sha",
        )
        .decode()
        .strip()
    )
    check(re.fullmatch("[0-9a-f]{40}", main))
    check(git(src, "rev-parse", main + "^{commit}") == main)

    def blob(path, revision=main):
        return cmd(src, "git", "show", revision + ":" + path)

    spec = cfg["spec"]
    check(re.fullmatch("[0-9a-f]{40}", spec))
    check(json.loads(blob(profile["specification"], spec)) == draft)
    snapshot = (
        host.ROOT / "paperclip/specification/plugins" / (profile["snapshotPrefix"] + "-" + spec[:7])
    )
    check(json.loads((snapshot / "dist/snapshot.json").read_bytes())["document"]["draft"] == draft)
    pins = json.loads(blob(profile["contract"]))
    check(digest(Path(cfg["contract"]).read_bytes()) == pins["sourceSha256"])
    profiles.path(pins["projectionPath"])
    check(digest(blob(pins["projectionPath"])) == pins["projectionSha256"])
    prs = json.loads(
        cmd(
            src,
            "gh",
            "pr",
            "list",
            "--repo",
            repo,
            "--state",
            "open",
            "--limit",
            "100",
            "--json",
            "number,headRefOid,baseRefOid,isDraft,files",
        )
    )
    check(len(prs) < 100 and all(len(r["files"]) < 100 for r in prs))
    drafts = [
        {
            "number": p["number"],
            "head": p["headRefOid"],
            "base": p["baseRefOid"],
            "draft": p["isDraft"],
            "files": sorted(f["path"] for f in p["files"]),
        }
        for p in prs
    ]
    inputs = {
        profile["verification"][key]: digest(blob(profile["verification"][key]))
        for key in ("suite", "dependencies")
    }
    entry = item["entry"]
    folder = str(profiles.path(entry).parent)
    roots = [
        folder,
        *profile["sharedRoots"],
        profile["testRoot"],
        profile["documentRoot"],
    ]
    paths = git(src, "ls-tree", "-r", "--name-only", main, "--", *roots).splitlines()
    files = {
        path: blob(path).decode() for path in paths if profiles.adapter(profile).source_file(path)
    }
    check(entry in files and len(files[entry]) < 16000 and sum(map(len, files.values())) < 1500000)
    return dict(
        profile=profiles.identity(profile),
        sourceWorkspace=source_workspace,
        main=main,
        spec=spec,
        contract=pins["sourceSha256"],
        openWork=drafts,
        entry=entry,
        files={path: digest(v.encode()) for path, v in files.items()},
        existing=sorted(paths),
        verification=inputs,
    ), files


def sources(host, cfg, draft, project, component):
    return collect(profiles.registered(cfg), host, cfg, draft, project, component)


def catalog(profile, host, cfg, draft, project):
    """Build a coherent read-only component catalog from one pinned baseline."""
    result = {}
    baseline = None
    for name in profile["components"]:
        pins, files = collect(profile, host, cfg, draft, project, name)
        current = [
            pins[k]
            for k in ("main", "spec", "contract", "openWork", "verification", "sourceWorkspace")
        ]
        check(baseline is None or baseline == current, "Catalog inputs changed.")
        baseline = current
        result[name] = dict(component=name, **profiles.adapter(profile).catalog_entry(pins, files))
    return dict(
        profile=profiles.identity(profile),
        specification=profiles.digest(draft),
        components=result,
    )
