#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
"""Translate a Paperclip heartbeat into one typed request and publish the result."""

import json
import os
import re
from pathlib import Path
import secrets
import subprocess
import time
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from uuid import UUID

QUEUE = Path("/workflow/queue")
TITLE = "Run AI-DLC on the Vision recovery verification"
MARKER = "Workflow: `vision-offline-v1`."
WORKSPACE_TITLE = "Verify the Vision Services workspace offline"
WORKSPACE_MARKER = "Workflow: `vision-services-workspace-v1`."
WORKSPACE_ROOT = Path("/paperclip/task-workspaces/vision-pilot-services")
WORKSPACE_RESULT = "offline-workspace-result"
WORKSPACE_REVIEW = "vision-workspace-verification"
DELEGATED_TITLE = "Run Vision Services protocol checks"
DELEGATED_MARKER = "Workflow: `vision-services-delegated-v1`."
PROTOCOL_REQUEST = re.compile(
    # Agent Chat may copy this command with Markdown delimiters. Accept the
    # entire standalone command only. Owner and latest-comment checks still apply.
    r"\A`Please run the Vision Services protocol checks offline\.`\Z|"
    r"(?:\A|(?<=[.!?])\s+)(?:please\s+|can you\s+|could you\s+)?run\s+"
    r"(?:the\s+)?(?:vision services\s+)?protocol\s+(?:checks|tests|suite)\s+offline\b",
    re.IGNORECASE,
)
PROJECT_AGENT_MODEL_DEFAULTS = {"model": "gpt-6.1-sol", "effort": "medium"}
SERVICES_REPO = "https://github.com/alexmaninblack/vision-pilot-services.git"
SERVICES_REVISION = "9bc39eaff04494c6a134a216b2a96f10bd4b23a2"


def request(path, method="GET", body=None, headers=None):
    base = os.environ.get("PAPERCLIP_API_URL") or "http://127.0.0.1:3100"
    fields = {
        "Authorization": "Bearer " + os.environ["PAPERCLIP_API_KEY"],
        "X-Paperclip-Run-Id": os.environ["PAPERCLIP_RUN_ID"],
    }
    fields.update(headers or {})
    if isinstance(body, dict):
        fields["Content-Type"] = "application/json"
        body = json.dumps(body).encode()
    with urlopen(Request(base.rstrip("/") + path, data=body, method=method, headers=fields),
                 timeout=20) as response:
        return json.load(response)


def attachment(issue, name, mime, content):
    path = f"/api/issues/{issue['id']}/attachments"
    for item in request(path):
        if item["originalFilename"] == name:
            return item["contentPath"]
    boundary = "PaperclipEvidence-" + secrets.token_hex(16)
    header = (
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="file"; filename="{name}"\r\n'
        f"Content-Type: {mime}\r\n\r\n"
    )
    payload = content.encode() if isinstance(content, str) else content
    data = header.encode() + payload + f"\r\n--{boundary}--\r\n".encode()
    result = request(
        f"/api/companies/{issue['companyId']}/issues/{issue['id']}/attachments",
        "POST", data, {"Content-Type": f"multipart/form-data; boundary={boundary}"},
    )
    return result["contentPath"]


def get_issue():
    issue_id = os.environ.get("PAPERCLIP_TASK_ID")
    if not issue_id:
        issue_id = current_run().get("issueId")
    if issue_id:
        return request(f"/api/issues/{str(UUID(issue_id))}")
    company = str(UUID(os.environ["PAPERCLIP_COMPANY_ID"]))
    agent = str(UUID(os.environ["PAPERCLIP_AGENT_ID"]))
    issues = request(f"/api/companies/{company}/issues?assigneeAgentId={agent}&status=todo,in_progress")
    matches = [
        issue for issue in issues if issue["title"] in {TITLE, WORKSPACE_TITLE, DELEGATED_TITLE}
        and issue["status"] in {"todo", "in_progress"}
        and issue.get("assigneeAgentId") == agent
    ]
    return matches[0] if len(matches) == 1 else None


def current_run():
    run_id = str(UUID(os.environ["PAPERCLIP_RUN_ID"]))
    return request(f"/api/heartbeat-runs/{run_id}")


def dispatch(issue, run_id, payload):
    issue_id = str(UUID(issue["id"]))
    pending = QUEUE / f"{run_id}.request"
    result = QUEUE / f"{run_id}.result"
    if not pending.exists():
        draft = pending.with_suffix(".partial")
        draft.write_text(json.dumps({
            "issueId": issue_id, "expires": time.time() + 90, **payload,
        }))
        draft.replace(pending)
    print(f"Dispatched {payload['scenario']} from {issue['identifier']} to the M5 runner", flush=True)
    for _ in range(280):
        if result.exists():
            break
        time.sleep(2)
    else:
        raise SystemExit("The M5 runner did not return a result before the deadline")
    record = json.loads(result.read_text())
    if record.get("issueId") != issue_id:
        raise SystemExit("The run receipt does not match the assigned issue")
    return record


def git_value(directory, *args):
    return subprocess.check_output(
        ["git", "-C", str(directory), *args], text=True, timeout=15
    ).strip()


def finish_workspace_review(issue, agent_id):
    issue_path = f"/api/issues/{issue['id']}"
    review_prefix = f"{WORKSPACE_REVIEW}:{issue['id']}:"
    reviews = [
        review for review in request(issue_path + "/interactions")
        if review["kind"] == "request_confirmation"
        and review.get("createdByAgentId") == agent_id
        and (review.get("idempotencyKey") or "").startswith(review_prefix)
        and review["status"] in {"pending", "accepted"}
    ]
    if not reviews:
        return False

    document = request(issue_path + f"/documents/{WORKSPACE_RESULT}")
    revision = document["latestRevisionId"]
    review = next((item for item in reviews if item["idempotencyKey"] == review_prefix + revision), None)
    if review is None:
        raise RuntimeError("The review does not cover the current verification revision")
    if review["status"] == "pending":
        if issue.get("status") != "in_review":
            request(issue_path, "PATCH", {"status": "in_review"})
        return True

    project = request(f"/api/projects/{issue['projectId']}")
    owner = project.get("decisionOwnerUserId")
    target = review["payload"]["target"]
    if (
        not owner or review.get("resolvedByUserId") != owner
        or review.get("addresseeUserId") != owner or review.get("resolvedByAgentId")
        or review.get("resolverPolicy") != "human_only"
        or review.get("result", {}).get("outcome") != "accepted"
        or target["type"] != "issue_document" or target["issueId"] != issue["id"]
        or target["key"] != WORKSPACE_RESULT or target["documentId"] != document["id"]
        or target["revisionId"] != revision
    ):
        raise RuntimeError("The project decision owner has not approved this verification revision")

    evidence = {item["originalFilename"]: item["contentPath"] for item in request(issue_path + "/attachments")}
    evidence_name = f"vision-services-{str(UUID(review['sourceRunId']))[:8]}"
    log_url = evidence.get(evidence_name + ".txt")
    receipt_url = evidence.get(evidence_name + ".json")
    if not all(url and f"]({url})" in document["body"] for url in (log_url, receipt_url)):
        raise RuntimeError("The approved report is missing evidence from its source run")

    receipt = request(receipt_url)
    if (
        receipt["issueId"] != issue["id"] or receipt["sourceRevision"] != SERVICES_REVISION
        or receipt["status"] != "passed" or receipt["exitCode"] != 0 or receipt["offlinePassed"] != 11
    ):
        raise RuntimeError("The approved run does not have a passing Vision Services receipt")

    reviewed_document = f"#document-{WORKSPACE_RESULT}&revision={revision}&interaction={review['id']}"
    request(issue_path, "PATCH", {
        "status": "done",
        "comment": (
            "The project decision owner approved the offline verification. "
            "All 11 protocol checks passed.\n\n"
            f"[Approved verification]({reviewed_document}) · [Offline test log]({log_url})"
        ),
    })
    print(f"Closed {issue['identifier']} using its recorded human approval.", flush=True)
    return True


def verify_workspace(issue, run_id, agent_id, delegated=False):
    issue_path = f"/api/issues/{issue['id']}"
    current = request(issue_path)
    workspace_id = str(UUID(current["executionWorkspaceId"]))
    directory = Path.cwd().resolve()
    if not directory.is_relative_to(WORKSPACE_ROOT):
        workspace = request(f"/api/execution-workspaces/{workspace_id}")
        if workspace["strategyType"] != "git_worktree":
            raise RuntimeError("Paperclip did not create an isolated Git worktree")
        directory = Path(workspace["cwd"]).resolve(strict=True)
    if not directory.is_relative_to(WORKSPACE_ROOT) or directory == WORKSPACE_ROOT:
        raise RuntimeError("The task workspace is outside the Vision workspace root")
    top_level = Path(git_value(directory, "rev-parse", "--show-toplevel")).resolve()
    branch = git_value(directory, "branch", "--show-current")
    revision = git_value(directory, "rev-parse", "HEAD")
    if (top_level != directory or not branch.lower().endswith(issue["identifier"].lower())
            or revision != SERVICES_REVISION or git_value(directory, "remote", "get-url", "origin") != SERVICES_REPO):
        raise RuntimeError("The task checkout does not match the pinned project repository and task branch")

    record = dispatch(issue, run_id, {
        "scenario": "Vision Services protocol",
        "workspacePath": str(directory),
        "workspaceId": workspace_id,
        "branch": branch,
        "sourceRevision": revision,
    })
    log_url = attachment(
        issue, f"vision-services-{run_id[:8]}.txt", "text/plain", record["offlineLog"]
    ) if record.get("offlineLog") else None
    record_url = attachment(
        issue, f"vision-services-{run_id[:8]}.json", "application/json",
        json.dumps(record, indent=2) + "\n",
    )
    passed = record.get("offlinePassed", 0)
    status = "Passed" if record.get("status") == "passed" else "Incomplete"
    links = f"[Run receipt]({record_url})"
    if log_url:
        links = f"[Offline test log]({log_url}) · " + links
    document_path = issue_path + f"/documents/{WORKSPACE_RESULT}"
    try:
        prior_document = request(document_path)
    except HTTPError as error:
        if error.code != 404:
            raise
        prior_document = None
    document = request(document_path, "PUT", {
        "baseRevisionId": prior_document["latestRevisionId"] if prior_document else None,
        "title": "Offline workspace verification",
        "format": "markdown",
        "body": (
            f"## {status}\n\n"
            f"Paperclip prepared a separate Git worktree from the Vision Pilot project repository. "
            f"The runner checked out commit `{revision}` on branch `{branch}` and "
            f"ran the protocol suite in a network-disabled Linux ARM64 container.\n\n"
            f"**Protocol checks:** {passed}/11 passed.\n\n"
            f"{links}\n\n"
            "This is an offline workspace and decision-routing check. Physical qualification is separate.\n"
        ),
        "changeSummary": "Publish verification from the isolated Vision Services checkout.",
    })
    if status != "Passed":
        request(issue_path, "PATCH", {
            "status": "blocked",
            "unblockDescriptor": {
                "owner": {"agentId": agent_id},
                "action": "Inspect the offline log and reconcile the test failure before retrying.",
            },
            "comment": "[Offline workspace verification](#document-offline-workspace-result)",
        })
        raise SystemExit("Vision Services verification did not pass")
    if delegated:
        request(issue_path, "PATCH", {
            "status": "done",
            "comment": "The requested offline check passed. [Verification report](#document-offline-workspace-result)",
        })
        return

    project = request(f"/api/projects/{issue['projectId']}")
    decision_owner = project.get("decisionOwnerUserId")
    if not decision_owner:
        raise RuntimeError("The Vision project has no configured decision owner")
    request(issue_path + "/interactions", "POST", {
        "kind": "request_confirmation",
        "resolverPolicy": "human_only",
        "addresseeUserId": decision_owner,
        "continuationPolicy": "wake_assignee_on_accept",
        "idempotencyKey": f"{WORKSPACE_REVIEW}:{issue['id']}:{document['latestRevisionId']}",
        "title": "Review the Vision Services offline result",
        "summary": "11 protocol checks passed in the Paperclip task checkout.",
        "payload": {
            "version": 1,
            "prompt": "Do you accept the offline verification for this workspace?",
            "acceptLabel": "Accept verification",
            "rejectLabel": "Request changes",
            "rejectRequiresReason": True,
            "detailsMarkdown": (
                f"Paperclip created branch `{branch}` at commit `{revision[:12]}`. "
                "All 11 protocol checks passed. [Open verification](#document-offline-workspace-result)"
            ),
            "target": {
                "type": "issue_document", "issueId": issue["id"], "documentId": document["id"],
                "key": document["key"], "revisionId": document["latestRevisionId"],
                "revisionNumber": document["latestRevisionNumber"],
            },
        },
    })
    print(f"Published {passed} passing checks and a human confirmation request to {issue['identifier']}", flush=True)
    reviewing_issue = request(issue_path, "PATCH", {
        "status": "in_review",
        "comment": "[Offline workspace verification](#document-offline-workspace-result) is ready for human review.",
    })
    # An acceptance during publication can be coalesced into this run.
    finish_workspace_review(reviewing_issue, agent_id)


def project_reply_link(comment_id, kind):
    label = {"answer": "Source question", "result": "Offline request", "handoff": "Verification request"}[kind]
    return f"[{label}](#comment-{comment_id})"


def post_project_reply(issue_path, comment_id, kind, body):
    return request(issue_path + "/comments", "POST", {"body": body + "\n\n" + project_reply_link(comment_id, kind)})


def delegate_protocol_check(issue, comment_id, runner_id):
    child = request(f"/api/companies/{issue['companyId']}/issues", "POST", {
        "idempotencyKey": f"vision-protocol:{issue['id']}:{comment_id}",
        "parentId": issue["id"],
        "projectId": issue["projectId"],
        "title": DELEGATED_TITLE,
        "description": f"{DELEGATED_MARKER}\n\nRun the pinned Vision Services protocol suite offline and return the report and log to the parent task.",
        "assigneeAgentId": runner_id,
        "status": "todo",
        "executionWorkspaceSettings": {
            "mode": "isolated_workspace",
            "workspaceStrategy": {"type": "git_worktree", "baseRef": SERVICES_REVISION},
        },
    })
    if child.get("parentId") != issue["id"] or child.get("assigneeAgentId") != runner_id:
        raise RuntimeError("The runner assignment does not match the project task")
    return child


def project_model_settings(agent_id):
    agent = request(f"/api/agents/{str(UUID(agent_id))}")
    configuration = agent["adapterConfig"]
    return {
        "model": configuration.get("model") or PROJECT_AGENT_MODEL_DEFAULTS["model"],
        "reasoningEffort": configuration.get("effort") or PROJECT_AGENT_MODEL_DEFAULTS["effort"],
    }


def project_agent():
    run = current_run()
    task = run.get("issueId") or os.environ.get("PAPERCLIP_TASK_ID")
    if not task:
        return
    issue_path = f"/api/issues/{str(UUID(task))}"
    issue = request(issue_path)
    agent_id = os.environ["PAPERCLIP_AGENT_ID"]
    if (issue.get("projectId") != os.environ["SDV_VISION_PROJECT"]
            or issue.get("assigneeAgentId") != agent_id or issue["status"] == "cancelled"):
        return
    comments = request(issue_path + "/comments")
    questions = sorted((c for c in comments if c.get("authorUserId")), key=lambda c: c["createdAt"])
    if not questions:
        return
    context = run.get("contextSnapshot") or {}
    wake_comment = context.get("commentId") or run.get("wakeCommentId") or os.environ.get("PAPERCLIP_WAKE_COMMENT_ID")
    question = next((c for c in questions if c["id"] == wake_comment), questions[-1])
    body = question["body"].strip()
    if not body:
        return
    comment_id = question["id"]
    replies = [c["body"] for c in comments if c.get("authorAgentId") == agent_id]
    if any(project_reply_link(comment_id, "result") in reply for reply in replies):
        return

    run_checks = question["id"] == questions[-1]["id"] and PROTOCOL_REQUEST.search(body) is not None
    if not run_checks or "?" in body:
        if not any(project_reply_link(comment_id, "answer") in reply for reply in replies):
            settings = project_model_settings(agent_id)
            record = dispatch(issue, str(UUID(os.environ["PAPERCLIP_RUN_ID"])), {
                "scenario": "Vision source question",
                "question": body[:2500],
                "previousQuestions": [c["body"][:700] for c in questions if c["createdAt"] < question["createdAt"]][-3:],
                **settings,
            })
            if record["status"] != "answered":
                raise RuntimeError(record.get("error") or "The Vision source answer could not be verified")
            if any(record.get(key) != value for key, value in settings.items()):
                raise RuntimeError("The answer receipt does not match the project agent model settings")
            print(f"Model: {record['model']}\nThinking effort: {record['reasoningEffort']}", flush=True)
            refs = []
            for ref in record["references"]:
                path, start, end = ref["path"], ref["start"], ref["end"]
                url = f"{SERVICES_REPO.removesuffix('.git')}/blob/{SERVICES_REVISION}/{path}#L{start}-L{end}"
                refs.append(f"[{path} lines {start}–{end}]({url})")
            post_project_reply(issue_path, comment_id, "answer", record["answer"] + "\n\n" + " · ".join(refs))
        if not run_checks:
            return

    project = request(f"/api/projects/{issue['projectId']}")
    if question["authorUserId"] != project.get("decisionOwnerUserId"):
        post_project_reply(issue_path, comment_id, "result", "The project decision owner can request this offline run.")
        return
    child = delegate_protocol_check(issue, comment_id, os.environ["SDV_VISION_RUNNER"])
    child_path = f"/api/issues/{child['id']}"
    for _ in range(60):
        child = request(child_path)
        if child["status"] in {"done", "blocked", "cancelled"}:
            break
        time.sleep(2)
    project_prefix = issue['identifier'].rsplit('-', 1)[0]
    report_link = f"/{project_prefix}/issues/{child['identifier']}#document-{WORKSPACE_RESULT}"
    if child["status"] != "done":
        post_project_reply(issue_path, comment_id, "handoff", (
            f"I assigned the offline check to AI-DLC Vision Runner in {child['identifier']}. "
            f"Its status is **{child['status']}**. [Runner task](/{project_prefix}/issues/{child['identifier']})"
        ))
        if child["status"] not in {"blocked", "cancelled"}:
            raise RuntimeError("The Vision Runner delegation has not reached a terminal status")
        return
    report = request(child_path + f"/documents/{WORKSPACE_RESULT}")
    log = re.search(r"\[Offline test log\]\((/api/attachments/[a-f0-9-]+/content)\)", report["body"])
    if not log or "11/11 passed" not in report["body"]:
        raise RuntimeError("The runner task lacks a passing report or test log")
    post_project_reply(issue_path, comment_id, "result", (
        f"AI-DLC Vision Runner completed the offline check in {child['identifier']}. "
        f"**11 of 11 protocol checks passed** at commit `{SERVICES_REVISION[:12]}`.\n\n"
        f"[Verification report]({report_link}) · [Offline test log]({log[1]})"
    ))
    if issue["status"] not in {"done", "cancelled"}:
        request(issue_path, "PATCH", {"status": "done"})


def main():
    if os.environ.get("SDV_VISION_RUNNER"):
        project_agent()
        return
    issue = get_issue()
    agent_id = str(UUID(os.environ["PAPERCLIP_AGENT_ID"]))
    if (not issue or issue.get("projectId") != os.environ["SDV_VISION_PROJECT"]
            or issue.get("assigneeAgentId") != agent_id
            or {TITLE: MARKER, WORKSPACE_TITLE: WORKSPACE_MARKER, DELEGATED_TITLE: DELEGATED_MARKER}.get(issue["title"], "\0")
               not in (issue.get("description") or "")
            or issue["status"] not in {"todo", "in_progress"}):
        print("No eligible Vision offline assignment.")
        return
    run_id = str(UUID(os.environ["PAPERCLIP_RUN_ID"]))
    issue_id = str(UUID(issue["id"]))
    issue_path = f"/api/issues/{issue_id}"
    if issue.get("executionRunId") != run_id:
        request(issue_path + "/checkout", "POST", {
            "agentId": agent_id, "expectedStatuses": ["todo", "in_progress"],
        })
    if issue["title"] == WORKSPACE_TITLE:
        if not finish_workspace_review(issue, agent_id):
            verify_workspace(issue, run_id, agent_id)
        return
    if issue["title"] == DELEGATED_TITLE:
        parent = request(f"/api/issues/{str(UUID(issue['parentId']))}")
        if parent["projectId"] != issue["projectId"] or parent.get("assigneeAgentId") != issue.get("createdByAgentId"):
            raise RuntimeError("Expected a delegated Vision project task")
        verify_workspace(issue, run_id, agent_id, delegated=True)
        return
    record = dispatch(issue, run_id, {"scenario": "VIS-01"})
    if record.get("offlineLog"):
        log = attachment(issue, f"VIS-01-{run_id[:8]}.txt", "text/plain", record["offlineLog"])
        log_link = f"[Offline verification log]({log})"
    else:
        log_link = "Offline verification log unavailable."
    receipt = attachment(
        issue, f"AI-DLC-{run_id[:8]}.json", "application/json",
        json.dumps(record, indent=2) + "\n",
    )
    stage_status = "Completed" if record.get("nativeStageCompleted") else "Incomplete"
    body = (
        f"## Outcome\n\n"
        f"- **Offline VIS-01:** {record.get('offlinePassed', 0)}/4 passed.\n"
        f"- **AI-DLC Reverse Engineering:** {stage_status}.\n"
        f"- **Scope:** pinned source and synthetic frames. Physical qualification is separate.\n\n"
        f"{log_link} · [Run record]({receipt})\n\n"
    )
    if record.get("stageSummary"):
        summary = re.sub(
            r"\[([^\]\n]+)\]\(aidlc/[^)\n]+\)", r"\1", record["stageSummary"]
        )
        body += summary.strip() + "\n"
    if record.get("error"):
        body += "\nRunner note: " + record["error"] + "\n"
    bundle = QUEUE / f"{run_id}.zip"
    if record.get("nativeStageCompleted") and bundle.is_file():
        bundle_link = attachment(issue, f"AI-DLC-{run_id[:8]}-artifacts.zip",
                                 "application/zip", bundle.read_bytes())
        body += f"\n[Download native AI-DLC artifacts]({bundle_link})\n"
    if record.get("artifacts"):
        body += "\n### Native AI-DLC artifacts\n\n"
        body += "\n".join(f"- `{path}`" for path in record["artifacts"]) + "\n"
    request(issue_path + f"/documents/workflow-{run_id[:8]}", "PUT", {
        "title": "AI-DLC workflow result",
        "format": "markdown",
        "body": body,
        "changeSummary": "Publish the result of the assigned Vision workflow run.",
    })
    link = f"[AI-DLC workflow result](#document-workflow-{run_id[:8]})"
    update = {
        "status": "done" if record["status"] == "reported" else "blocked",
        "comment": f"{link} · {log_link}.",
    }
    if record["status"] != "reported":
        update["unblockDescriptor"] = {
            "owner": {"agentId": agent_id},
            "action": "Check the published AI-DLC run record and retry after resolving the blocker.",
        }
    request(issue_path, "PATCH", update)
    print(f"Published workflow outcome {record['status']} to {issue['identifier']}", flush=True)
    if record["status"] != "reported":
        raise SystemExit("AI-DLC stage incomplete; see the attached receipt")


if __name__ == "__main__":
    main()
