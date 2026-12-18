# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
"""Project an offline AI-DLC document onto verified Paperclip issue documents."""

import re
from uuid import UUID

from vision_execution import check

PLAN = "units-generation-plan"
PLAN_FILE = "units-generation-questions.md"

# The native plan selects the actual successor from the supported offline stages.
STAGES = {
    "requirements-analysis": ("Requirements Analysis", ("requirements.md",)),
    "user-stories": ("User Stories", ("stories.md", "personas.md")),
    "domain-design": ("Domain Design", ("decisions.md", "components.md")),
    "units-generation": (
        "Units Generation",
        ("unit-of-work.md", "unit-of-work-dependency.md", "unit-of-work-story-map.md"),
    ),
    "contract-design": ("Contract Design", ("contract-summary.md",)),
    "delivery-planning": (
        "Delivery Planning",
        (
            "bolt-plan.md",
            "team-allocation.md",
            "risk-and-sequencing-rationale.md",
            "external-dependency-map.md",
            "delivery-planning-questions.md",
        ),
    ),
    "functional-design": ("Functional Design", ("functional-spec.md", "entities.md", "rules.md")),
    "nfr-requirements": (
        "NFR Requirements",
        (
            "performance-requirements.md",
            "security-requirements.md",
            "scalability-requirements.md",
            "reliability-requirements.md",
            "observability-requirements.md",
            "tech-stack-decisions.md",
        ),
    ),
    "nfr-design": (
        "NFR Design",
        (
            "performance-design.md",
            "security-design.md",
            "scalability-design.md",
            "reliability-design.md",
            "observability-design.md",
            "logical-components.md",
        ),
    ),
    "infrastructure-design": (
        "Infrastructure Design",
        (
            "infrastructure-specification.md",
            "monitoring-design.md",
            "cicd-pipeline.md",
        ),
    ),
    "code-generation": (
        "Code Generation",
        (
            "code-generation-plan.md",
            "unit-test-instructions.md",
            "code-summary.md",
        ),
    ),
    "build-and-test": (
        "Build and Test",
        (
            "build-and-test-summary.md",
            "test-results.md",
            "build-instructions.md",
            "cross-unit-traceability.md",
            "integration-test-instructions.md",
        ),
    ),
}
BY_UNIT = (
    "functional-design",
    "nfr-requirements",
    "nfr-design",
    "infrastructure-design",
    "code-generation",
)
EXTENDED = ("contract-design", "delivery-planning", *BY_UNIT, "build-and-test")

# Only files actually shown in a review have a Paperclip destination. Never
# serve an arbitrary workspace path or fetch an agent-supplied network URL.
ARTIFACTS = {(stage, name): stage for stage, (_, names) in STAGES.items() for name in names}
ARTIFACTS.update(
    {
        ("units-generation", PLAN_FILE): PLAN,
        ("requirements-analysis", "requirements-questions.md"): "requirements-questions",
        ("domain-design", "stage-evidence.md"): "domain-design",
        ("units-generation", "stage-evidence.md"): "units-generation",
        ("user-stories", "stage-evidence.md"): "user-stories",
    }
)
ARTIFACTS.update({(stage, "stage-evidence.md"): stage for stage in EXTENDED})


def issue_link(identifier):
    """Derive the company route from the task identifier, including in other companies."""
    match = re.fullmatch(r"([A-Z][A-Z0-9]*)-[0-9]+", identifier)
    check(match, "Unknown task identifier")
    return "/" + match[1] + "/issues/" + identifier


def document_link(task, key):
    return issue_link(task["identifier"]) + "#document-" + key


def destination(target, stage, intent):
    """Resolve only registered names, relative to their stage or this exact intent."""
    root = f"aidlc/spaces/default/intents/{intent}/inception/"
    if intent and target.startswith(root):
        parts = target[len(root) :].split("/")
    elif target.startswith(("inception/", "../")):
        parts = target.split("/")[1:]
    else:
        parts = [stage, target.removeprefix("./")]
    return ARTIFACTS.get(tuple(parts))


def verify(board, task, url):
    """Read the exact target through the signed-in owner session, never the SPA fallback."""
    prefix = issue_link(task["identifier"]).split("/")[1]
    match = re.fullmatch(
        r"/([A-Z0-9]+)/(issues|chats)/([A-Za-z0-9-]+)#(document|comment)-([\w-]+)", url
    )
    check(match and match[1] == prefix, "Unsupported Paperclip review link")
    _, kind, name, anchor, key = match.groups()
    if anchor == "document":
        check(kind == "issues" and name == task["identifier"], "Document outside this task")
        doc = board.call("/api/issues/" + task["id"] + "/documents/" + key)
        check(
            doc["key"] == key and doc["latestRevisionId"] and doc["body"].strip(),
            "Unavailable review document",
        )
        return
    if kind == "chats":
        parent = board.call("/api/issues/" + str(UUID(task["originIssueId"])))
        agent = board.call("/api/agents/" + str(UUID(parent["conversationAgentId"])))
        check(agent["urlKey"] == name)
    else:
        check(issue_link(name).startswith("/" + prefix + "/"))
        parent = board.call("/api/issues/" + name)
        check(parent["identifier"] == name)
    check(parent["companyId"] == task["companyId"])
    reply = board.call("/api/issues/" + parent["id"] + "/comments/" + str(UUID(key)))
    check(reply["id"] == key and reply["issueId"] == parent["id"] and not reply.get("deletedAt"))


# Support inline Markdown links in prose. Preserve literal examples. Refuse
# unsupported active link forms instead of guessing at paths in generated text.
TOKEN = re.compile(
    r"(?P<fence>^ {0,3}(?P<ticks>`{3,}|~{3,})[^\n]*\n.*?^ {0,3}(?P=ticks)[ \t]*$)"
    r"|(?P<code>(?P<tick>`+)[^`\n]*?(?P=tick))"
    # AI-DLC uses this field in question files across stages. Consume only
    # the marker so links in the answer still go through normal validation.
    r"|^(?P<indent> {0,3})(?P<answer>\[Answer\]:)[ \t]*"
    r"|(?P<link>\[(?P<label>[^\[\]\n]+)\]\((?P<url>[^\s()]+)\))"
    r"|(?P<unsupported>!\[|\]\(|^ {0,3}\[[^\]\n]+\]:[ \t]*(?:\n[ \t]*)?\S|<(?:a|img)\b|(?:https?|file)://|\bwww\.)",
    re.M | re.S | re.I,
)


def render(board, task, key, body, intent, *, included=(), origin=None):
    """Check all active links before writing. Keep the native packet unchanged."""
    stage = origin or {
        PLAN: "units-generation",
        "requirements-questions": "requirements-analysis",
    }.get(key, key)
    verified = set()

    def replace(token):
        if token["fence"] or token["code"]:
            return token[0]
        if token["answer"]:
            inline = token.end() < len(body) and body[token.end()] not in "\r\n"
            return token["indent"] + ("**Answer** — " if inline else "**Answer**")
        check(token["link"], "Unsupported link in offline review")
        url = token["url"]
        if not url.startswith("/"):
            if origin and url.removeprefix("./") in included:
                return token["label"] + " (included in this document)"
            target = destination(url, stage, intent)
            check(target, "Unmapped AI-DLC file in review")
            if target == key or (origin and target == origin):
                check(url.rsplit("/", 1)[-1] in included, "Missing inline artifact")
                return token["label"] + " (included in this document)"
            url = document_link(task, target)
        check(url != document_link(task, key), "Circular review link")
        if url not in verified:
            verify(board, task, url)
            verified.add(url)
        return "[" + token["label"] + "](" + url + ")"

    text = TOKEN.sub(replace, body)
    check(text.strip() and len(text.encode("utf-16-le")) // 2 < 95000, "Check review document size")
    return text


def full_plan(packet):
    """Show the actual proposal and its referenced decisions without copying chat instructions."""
    source = packet["artifacts"].get(PLAN_FILE, "").strip()
    check(source, "Missing full decomposition plan")
    links = {}
    for ref in re.findall(r"`(\.\./[\w-]+/[\w.-]+\.md)`", source):
        key = destination(ref, "units-generation", packet["intent"])
        if key in STAGES and key != "units-generation":
            links[key] = "[" + STAGES[key][0] + "](" + ref + ")"
    header = (
        "Review the full plan below. In Inbox, choose **Approve plan** to generate the unit "
        "documents or **Revise plan** to request changes. The stage requires a separate review."
    )
    if links:
        header += "\n\n" + " · ".join(links[k] for k in STAGES if k in links)
    return header + "\n\n---\n\n" + source
