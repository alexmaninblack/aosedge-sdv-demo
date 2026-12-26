# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
"""Project-bound change requests shared by the coordinator, project lead and host."""

import hashlib
import json
import re
from uuid import UUID

import project_intake as intake
import project_profile as profiles
import project_scope as scope

TOOL = "delegate_project_change"
MARKER = "Project change v1"
REVIEW = "Validate the change scope and request Requirements Analysis"
DESIGN_REVIEW = "Engineering Lead · Resolve the returned technical design"
SCOPE = (
    "Only offline analysis is authorized by this handoff. The project lead checks "
    "the request before AWS AI-DLC starts. No product edits, acceptance, sign-off, "
    "publication, merge, device access or deployment."
)
TRANSFER = (
    "Run native Requirements Analysis only after project review. Park at its independently "
    "reviewed gate without answering for the owner. Then use a separate Paperclip workflow "
    "for the three new files, offline tests, QA and independent review. Require owner DCO "
    "on the exact change and fresh checks on the signed commit before one draft PR. "
    "No merge, hardware access or deployment."
)
FIELDS = {
    "title": "Short imperative English title",
    "outcome": "Observable outcome requested by the owner",
    "acceptance": "Positive, negative and repeat behavior to verify",
    "constraints": "Existing contracts and exclusions to preserve",
}


def require(ok, message="Unconfirmed change context"):
    if not ok:
        raise ValueError(message)


def fingerprint(value):
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, ensure_ascii=False).encode()
    ).hexdigest()


def limit(key):
    return 110 if key == "title" else 2600


def schema():
    props = {
        k: {
            "type": "string",
            "description": text + ". Use one line of plain English.",
            "minLength": 8,
            "maxLength": limit(k),
        }
        for k, text in FIELDS.items()
    }
    props["requirements"] = {
        "type": "array",
        "items": {"type": "string"},
        "minItems": 1,
        "maxItems": 8,
        "description": "Relevant existing requirements, primary first, from the project trace",
    }
    required = list(FIELDS)
    props["analysisId"] = {
        "type": "string",
        "pattern": "^[0-9a-f]{64}$",
        "description": "Copy the verified analysisId from feature_progress. Omit requirements.",
    }
    props["interpretation"] = {
        "type": "string",
        "description": "Repeat a suggested topic only when used during analysis.",
    }
    props["target"] = {
        "type": "string",
        "description": "Omit for a new module with native analysis and delegated delivery. For an anchored offline fix, use feature_progress with inspectComponent first. Choose one unique statement in module:first-last or module:line form. Omit otherwise.",
    }
    props["replyLanguage"] = {
        "type": "string",
        "enum": ["Russian", "English"],
        "description": "Requested chat language only. Always write all other fields in English.",
    }
    return {
        "name": TOOL,
        "description": "Route one explicit, compatible owner change in Auto. English brief. "
        "The original message, registered project, lead and trace are resolved by the server.",
        "inputSchema": {
            "type": "object",
            "properties": props,
            "required": required,
            "additionalProperties": False,
        },
    }


def source(cfg, chat, project, run, messages, *, observing=False):
    """Derive authority exclusively from the bound live chat and its direct owner."""
    require(chat["id"] == cfg["chat"] == run["issueId"])
    require(chat["workMode"] == "standard" and run["status"] in ("running", "succeeded"))
    require(chat["companyId"] == project["companyId"] == run["companyId"] == cfg["company"])
    require(
        chat["assigneeAgentId"] == chat["conversationAgentId"] == run["agentId"] == cfg["agent"]
    )
    require(chat["conversationUserId"] == project["decisionOwnerUserId"] == cfg["owner"])
    require(project["id"] == cfg["project"] and project["status"] == "in_progress")
    require(project["leadAgentId"] == cfg["lead"] != cfg["agent"])
    snap = run["contextSnapshot"]
    require(not snap.get("chatCompletionUpdates"))
    owners = [m for m in messages if m.get("authorUserId") and not m.get("deletedAt")]
    msg = max(owners, key=lambda x: x["createdAt"])
    if observing:
        # A later status question cannot replace the original authority or
        # strand an already running read-only stage. Never use this for launch.
        (msg,) = [row for row in owners if row["id"] == snap["commentId"]]
    require(msg["id"] == str(UUID(snap["commentId"])) and msg["issueId"] == cfg["chat"])
    require(msg["authorUserId"] == cfg["owner"] and not msg.get("authorAgentId"))
    require(msg.get("authorType", "user") == "user" and not msg.get("onBehalfOfUserId"))
    require(not msg.get("createdByRunId") and not msg.get("derivedAuthorAgentId"))
    require(msg.get("updatedAt", msg["createdAt"]) == msg["createdAt"], "Edited request")
    generation = chat["conversationSessionGeneration"]
    require(snap["conversationSessionGeneration"] == generation)
    require((msg.get("conversationSessionGeneration") or 0) == generation)
    return msg


def completion_result(api, cfg, uid):
    """Read a completed handoff in this chat. No generic task or document access."""
    path = "issues/" + str(UUID(uid))
    task = api(path)
    if not (task.get("description") or "").startswith(MARKER + " · "):
        return None
    require(
        task["id"] == uid
        and task["companyId"] == cfg["company"]
        and task["status"] == "done"
        and task["originIssueId"] == cfg["chat"]
        and task["createdByAgentId"] == cfg["agent"]
        and task["projectId"] == cfg["project"]
        and task["projectWorkspaceId"] == cfg["workspace"]
        and task["assigneeAgentId"] == cfg["lead"]
        and not task.get("parentId")
        and not task.get("hiddenAt")
    )
    issue = task["identifier"]
    require(re.fullmatch(r"[A-Z][A-Z0-9]*-[0-9]+", issue))
    url = "/" + issue.split("-")[0] + "/issues/" + issue
    profile = profiles.registered(cfg)
    require(
        [line for line in task["description"].splitlines() if line.startswith("Project profile · ")]
        == [profile_marker(profile)]
    )
    prefix = profile["deliveryLabel"] + " · Verified "
    matches = [
        row
        for row in api(path + "/comments")
        if row["body"].startswith(prefix)
        and row.get("authorUserId") == cfg["owner"]
        and not row.get("deletedAt")
        and row.get("issueId") == uid
        and not row.get("createdByRunId")
    ]
    if not matches:
        return None
    (message,) = matches
    head = message["body"][len(prefix) :].split(" ", 1)[0]
    require(re.fullmatch("[0-9a-f]{40}", head))
    (pr,) = re.findall(
        r"\[Draft PR\]\((https://github\.com/"
        + re.escape(profile["repository"])
        + r"/pull/[1-9][0-9]*)\)",
        message["body"],
    )
    links = dict(
        pr=pr,
        report=url + "#document-verification-report",
        log=url + "#document-verification-log",
    )
    require(all("](" + value + ")" in message["body"] for value in links.values()))
    report = api(path + "/documents/verification-report")
    log = api(path + "/documents/verification-log")
    tests = json.loads(log["body"].split("~~~json\n", 1)[1].rsplit("\n~~~", 1)[0])
    require(
        tests["candidate"]["revision"] == tests["qa"]["revision"] == head
        and tests["qa"]["passed"] is True
        and tests["candidate"]["tests"] == tests["qa"]["tests"] > 0
        and report["body"].startswith(
            "## Verified candidate\n\n" + head + " on " + tests["base"]["revision"] + "\n"
        )
        and all("[" + role + " · Pass](" in report["body"] for role in ("QA", "REVIEWER"))
    )
    for role in ("candidate", "qa"):
        result = tests[role]
        require(
            hashlib.sha256(result["log"].encode()).hexdigest() == result["sha256"]
            and profiles.adapter(profile).verify_log(result)
        )
    return dict(
        **reply_metadata(task),
        issue=issue,
        url=url,
        revision=head,
        links=links,
        count=tests["qa"]["tests"],
        reportRevision=report["latestRevisionId"],
        logRevision=log["latestRevisionId"],
        outcome="Offline checks, QA and independent review passed. Draft only. No merge or deployment.",
    )


def reply_metadata(row):
    """Only per-request metadata can direct the completion wake."""
    matches = re.findall(r"^Chat replies · (Russian|English)$", row.get("description", ""), re.M)
    return dict(replyLanguage=matches[0]) if len(matches) == 1 else {}


def hold_requested(text):
    """Distinguish a local preservation constraint from a hold on the entire request."""
    # "Pass the original exception through unchanged" constrains the implementation.
    # Match the entire local phrase. A separate hold anywhere still takes precedence.
    text = re.sub(
        r"\b(?:пропускай|передай|передавай|верни|возвращай|оставь|сохрани) "
        r"(?:(?:исходн|текущ|существующ)\w* )?"
        r"(?:исключени\w*|ошибк\w*|значени\w*|сообщени\w*|результат\w*|формат\w*)"
        r"(?: [a-z_]\w*)? без изменений\b",
        " ",
        scope.visible_words(text),
    )
    return bool(
        re.search(
            r"\b(?:(?:do not|don't|never) (?:start|implement|change|proceed|add|edit)|"
            r"no (?:changes|edits|action)|discussion only|"
            r"only (?:discuss|explain|plan)|for discussion|hypothetical|cancel|hold off|"
            r"без изменен\w*|только (?:обсудим|обсуждаем|план)|ничего не (?:меня\w*|дела\w*)|не (?:начина\w*|"
            r"реализу\w*|запуска\w*|меня\w*)|отмен\w*|передумал\w*|представим|допустим)\b",
            text,
        )
    )


def actionable(body, project_name=""):
    """Accept direct prose with inline names, never a question or quoted instruction."""
    require(len(body) <= 6000, "Request exceeds the intake limit.")
    require(not re.search(r"[?？]", body), "The message contains a question.")
    require(
        not re.search(r"(?m)^\s*(?:>|~~~)|> ", body),
        "Quoted blocks and fenced examples are read-only.",
    )
    text = " ".join(scope.prose(body).casefold().split())
    require(
        "`" not in scope.INLINE_NAME.sub("", text),
        "Only single inline technical names are supported inside backticks.",
    )
    if project_name:
        text = re.sub(r"^" + re.escape(project_name.casefold()) + r"[ ,:!—-]+", "", text)
    require(len(text) >= 15, "The change request is too short.")
    require(
        not hold_requested(text),
        "The message requests discussion, cancellation or a hold.",
    )
    require(
        re.search(
            r"^(?:(?:ok(?:ay)?|please|давай(?:те)?|пожалуйста|ок(?:ей)?)[ ,:!—-]+)*"
            r"(?:add|implement|make|fix|change|update|support|improve|enable|create|"
            r"i (?:want|need|would like) (?:you to |to )?(?:add|implement|change|update|fix|improve|make|see|show|display)|"
            r"reject|prevent|"
            r"(?:отклоняй|добавь|измени|реализуй|исправь|сделай|обнови|внедри)(?:те)?|"
            r"(?:давай(?:те)?[ ,:!—-]+)(?:добавим|изменим|реализуем|исправим|сделаем|обновим|внедрим)|"
            r"(?:я )?хочу,? (?:внести|добавить|изменить|исправить|реализовать|чтобы|видеть)|"
            r"нужно (?:добавить|изменить|исправить|сделать|обновить))\b",
            text,
        ),
        "No clear change instruction.",
    )


def trace(draft, args):
    required = {*FIELDS, "requirements"}
    require(
        required
        <= set(args)
        <= required | {"target", "base", "replyLanguage", "analysisId", "interpretation"}
    )
    if "analysisId" in args:
        require(re.fullmatch("[0-9a-f]{64}", args["analysisId"]))
    else:
        require("interpretation" not in args)
    require(("target" in args) == ("base" in args))
    if "replyLanguage" in args:
        require(args["replyLanguage"] in ("English", "Russian"))
    if "target" in args:
        require(re.fullmatch("[0-9a-f]{40}", args["base"]) and "replyLanguage" in args)
        require(re.fullmatch(r"[a-z_]\w*:[1-9]\d{0,4}(?:-[1-9]\d{0,4})?", args["target"], re.ASCII))
        require(
            5 <= len(args["title"]) <= 58,
            "Invalid scope. Use a short imperative English title of 8 to 58 characters.",
        )
    for key in FIELDS:
        value = args[key]
        require(
            isinstance(value, str)
            and value == value.strip()
            and re.search("[A-Za-z]", value)
            and not any(ch.isalpha() and not ch.isascii() for ch in value)
            and not re.search(r"(?i)\b[\w-]+-by:", value)
            and value.isprintable()
            and 8 <= len(value) <= limit(key)
            and not any(c in value for c in ("@", "<", ">", "://", "](", chr(96))),
            f"Invalid {key}. Use one plain English line of 8 to {limit(key)} characters, "
            "without markup, URLs or mentions.",
        )
    ids = args["requirements"]
    require(isinstance(ids, list) and 1 <= len(ids) <= 8 and len(set(ids)) == len(ids))
    return related(draft, ids)


def related(draft, ids):
    reqs = {r["id"]: r for r in draft["requirements"]}
    require(all(i in reqs for i in ids), "Unknown requirement")
    selected = [reqs[i] for i in ids]
    components = {r["component"] for r in selected}
    require(len(components) == 1, "Cross-component decision needed")
    refs = {
        "requirements": ids,
        "useCases": list(dict.fromkeys(u for r in selected for u in r["useCases"])),
        "design": list(dict.fromkeys(d for r in selected for d in r["design"])),
        "testCases": list(dict.fromkeys(r["testCase"] for r in selected)),
    }
    for key, names in refs.items():
        require(names and set(names) <= {x["id"] for x in draft[key]}, "Incomplete trace")
    return dict(component=components.pop(), **refs)


def origin(msg):
    return "[Original request](/SDV/chats/sdv-engineering-coordinator#comment-" + msg["id"] + ")"


def profile_marker(profile):
    return "Project profile · " + profile["id"] + " · " + profiles.digest(profile)


def ticket(cfg, draft, msg, args):
    profile = profiles.registered(cfg)
    profiles.check_trace(profile, draft)
    actionable(msg["body"], profile["name"])
    refs = trace(draft, args)
    transfer = scope.native_transfer(msg["body"])
    analysis = []
    if "analysisId" in args:
        require(not transfer)
        plan = intake.outline(profile, draft, msg["body"], args.get("interpretation"))
        require(
            plan.get("component") == refs["component"]
            and plan["requirements"] == refs["requirements"]
        )
        transfer = plan["route"] == "native-then-delegated"
        require(("target" in args) == (plan["route"] == "select-anchor"))
        if "target" in args:
            require(args["target"].split(":")[0] == profile["intake"][plan["topics"][0]]["module"])
        analysis = [
            "## Coordinator analysis",
            "Behavior · " + ", ".join(plan["topics"]),
            "Inspect · " + ", ".join(plan["inspect"]),
            "Route · " + plan["route"],
            *(
                ["Proposed files · " + ", ".join(plan["proposedFiles"])]
                if plan["proposedFiles"]
                else []
            ),
            *(["Interpretation · " + args["interpretation"]] if "interpretation" in args else []),
            "<!-- analysis " + args["analysisId"] + " -->",
            "",
        ]
    elif transfer:
        require("target" not in args and args.get("replyLanguage") == "English")
        entry = profiles.component(profile, refs["component"])["entry"]
        paths = scope.addition_files(msg["body"], entry, refs)
        require(all(p in args["acceptance"] for p in paths))
    if "target" in args:
        require(
            scope.offline_request(msg["body"]),
            "Invalid scope. An explicit offline draft request is required.",
        )
    if "replyLanguage" in args:
        require(scope.language(msg["body"], args["replyLanguage"]) == args["replyLanguage"])
    lines = [
        MARKER + " · " + refs["component"],
        origin(msg),
        profile_marker(profile),
        "",
        "## Requested outcome",
        args["outcome"],
        "",
        "## Acceptance criteria",
        args["acceptance"],
        "",
        "## Constraints",
        args["constraints"],
        "",
        *analysis,
        "## Existing trace",
        "Requirements · " + ", ".join(refs["requirements"]),
        "Use cases · " + ", ".join(refs["useCases"]),
        "Design · " + ", ".join(refs["design"]),
        "Test cases · " + ", ".join(refs["testCases"]),
        "",
        *(["Chat replies · " + args["replyLanguage"], ""] if "replyLanguage" in args else []),
        *(
            [
                "## Proposed offline change",
                "Source revision · " + args["base"],
                "Source selection · " + args["target"],
                "After project review, limit work to one anchored edit, a regression test and a design note. "
                "Require separate DCO authorization, signed offline tests, QA and independent review before a draft PR. "
                "No merge, hardware access or deployment.",
            ]
            if "target" in args
            else [TRANSFER if transfer else SCOPE]
        ),
        "The delivery worker owns this parent task. Wait for a separate scope review.",
    ]
    return dict(
        title=args["title"],
        description="\n".join(lines),
        status="backlog",
        projectId=cfg["project"],
        projectWorkspaceId=cfg["workspace"],
        assigneeAgentId=cfg["lead"],
        idempotencyKey="change-" + msg["id"],
    )


def validate(cfg, draft, msg, row):
    """Reconstruct the canonical assignment so edits to any derived field fail closed."""

    def field(prefix):
        _, match, value = row["description"].partition(prefix)
        require(match)
        return value.partition("\n")[0]

    args = dict(
        title=row["title"],
        outcome=field("## Requested outcome\n"),
        acceptance=field("## Acceptance criteria\n"),
        constraints=field("## Constraints\n"),
        requirements=field("## Existing trace\nRequirements · ").split(", "),
    )
    args.update(reply_metadata(row))
    if "\n## Coordinator analysis\n" in row["description"]:
        args["analysisId"] = field("\n<!-- analysis ").removesuffix(" -->")
        if "\nInterpretation · " in row["description"]:
            args["interpretation"] = field("\nInterpretation · ")
    if "\n## Proposed offline change\n" in row["description"]:
        args.update(base=field("\nSource revision · "), target=field("\nSource selection · "))
    body = ticket(cfg, draft, msg, args)
    # Existing cards can carry the source link after the trace. Verify both renderings.
    canonical = body["description"]
    previous = canonical.replace("\n" + origin(msg), "", 1).replace(
        "\n" + SCOPE, "\n" + origin(msg) + "\n\n" + SCOPE, 1
    )
    require(row["description"] in (canonical, previous))
    require(
        all(
            row[k] == body[k]
            for k in ("title", "projectId", "projectWorkspaceId", "assigneeAgentId")
        )
    )
    require(row["companyId"] == cfg["company"] and row["originIssueId"] == cfg["chat"])
    require(row["createdByAgentId"] == cfg["agent"] and not row.get("parentId"))
    require(
        row["workMode"] == "standard"
        and not row.get("executionPolicy")
        and not row.get("executionState")
        and not row.get("hiddenAt")
    )
    return args


def matches(api, cfg, msg):
    """Paperclip list previews can omit the request link. Verify the full issue."""
    route = "companies/" + cfg["company"] + "/issues?projectId=" + cfg["project"]
    result = []
    for row in api(route):
        if row.get("originIssueId") != cfg["chat"] or row.get("createdByAgentId") != cfg["agent"]:
            continue
        preview = row.get("description") or ""
        if origin(msg) not in preview and not (
            preview.startswith(MARKER + " · ") and "[Original request]" not in preview
        ):
            continue
        item = api("issues/" + str(UUID(row["id"])))
        require(item["originIssueId"] == cfg["chat"] and item["createdByAgentId"] == cfg["agent"])
        if origin(msg) in item["description"]:
            result.append(item)
    require(len(result) < 2, "Multiple assignments for one message")
    return result


def catalog_component(profile, draft, catalog, component):
    profiles.check_trace(profile, draft)
    profiles.component(profile, component)
    require(catalog["profile"] == profiles.identity(profile))
    require(catalog["specification"] == profiles.digest(draft))
    require(set(catalog["components"]) == set(profile["components"]))
    data = catalog["components"][component]
    require(data["profile"] == catalog["profile"] and data["component"] == component)
    return data


def analyze(profile, draft, msg, catalog, interpretation=None):
    """Preview an authenticated request. Reading a plan never creates an issue."""
    body = msg["body"]
    try:
        actionable(body, profile["name"])
    except ValueError as exc:
        return dict(route="answer", reason=f"{exc} Keep the conversation read-only.")
    plan = intake.outline(profile, draft, body, interpretation)
    contracts = [
        {"id": row["id"], "title": row["title"], "contract": row["contract"]}
        for row in draft["requirements"]
        if row["id"] in plan["requirements"]
    ]
    if "component" not in plan:
        return dict(
            plan,
            contracts=contracts,
            traces=[related(draft, [key]) for key in plan["requirements"]],
        )
    data = catalog_component(profile, draft, catalog, plan["component"])
    result = intake.assess(profile, draft, msg, data, plan)
    result["trace"] = related(draft, plan["requirements"])
    result["contracts"] = contracts
    result["links"] = [
        "https://github.com/" + profile["repository"] + "/pull/" + str(number)
        for number in result["relatedPullRequests"]
    ]
    if result["route"] == "select-anchor":
        result["next"] = (
            "Inspect the identified component and select a unique statement for lead review."
        )
    return result


def delegate(api, cfg, draft, chat, project, run, args, catalog=None, *, require_analysis=False):
    require(run["status"] == "running")
    msg = source(cfg, chat, project, run, api("issues/" + cfg["chat"] + "/comments"))
    require("base" not in args and (("analysisId" in args) != ("requirements" in args)))
    args = dict(args, replyLanguage=scope.language(msg["body"], args.get("replyLanguage")))
    if "analysisId" in args:
        require("requirements" not in args and catalog)
        profile = profiles.registered(cfg)
        result = analyze(profile, draft, msg, catalog, args.get("interpretation"))
        require(
            result.get("analysisId") and result["analysisId"] == args["analysisId"],
            "Invalid scope. Reconcile this request and the current Git catalog before delegation.",
        )
        if result.get("reviewedReferences"):
            intake.cited(result["relatedPullRequests"], args.get("constraints", ""))
        args["requirements"] = result["requirements"]
        if result["route"] == "select-anchor":
            require("target" in args, "Invalid scope. Select a unique source statement.")
            data = catalog_component(profile, draft, catalog, result["component"])
            profiles.adapter(profile).selection(data, args["target"])
            args["base"] = data["base"]
    elif scope.native_transfer(msg["body"]):
        require("target" not in args, "Native analysis and an anchored edit are separate requests.")
        refs = trace(draft, args)
        entry = profiles.component(profiles.registered(cfg), refs["component"])["entry"]
        paths = scope.addition_files(msg["body"], entry, refs)
        if not all(name in args["acceptance"] for name in paths):
            args["acceptance"] += " Create only " + ", ".join(paths) + "."
    elif require_analysis:
        raise ValueError("Invalid scope. Use feature_progress with analyzeRequest first.")
    elif "target" in args or scope.offline_request(msg["body"]):
        require(
            "target" in args and catalog,
            "Invalid scope. Inspect the component and supply a target for this offline draft request.",
        )
        ids = args["requirements"]
        component = next((r["component"] for r in draft["requirements"] if r["id"] in ids), None)
        profile = profiles.registered(cfg)
        data = catalog_component(profile, draft, catalog, component)
        profiles.adapter(profile).selection(data, args["target"])
        args["base"] = data["base"]
    body = ticket(cfg, draft, msg, args)
    route = "companies/" + cfg["company"] + "/issues"
    existing = matches(api, cfg, msg)
    item = existing[0] if existing else api(route, body)
    row = api("issues/" + str(UUID(item["id"])))
    recorded = validate(cfg, draft, msg, row)
    if "analysisId" in args:
        require(
            recorded.get("analysisId") == args["analysisId"],
            "Invalid scope. Reconcile the original assignment before continuing.",
        )
    if not existing:
        require(row["originRunId"] == run["id"] and row["description"] == body["description"])
    return dict(
        task=row["identifier"],
        url="/SDV/issues/" + row["identifier"],
        status=row["status"],
        reused=bool(existing),
        **reply_metadata(row),
        scope=scope_summary(row),
    )


def scope_summary(row):
    """Use the same boundary for an initial acknowledgement and a repeat status query."""
    if TRANSFER in row["description"].splitlines():
        return TRANSFER
    if "\n## Proposed offline change\n" in row["description"]:
        return "Proposed offline scope awaiting project review. DCO is separate."
    return SCOPE


def review_text(parent, key):
    return (
        "Project scope review v1 · lead · " + key + "\n\n"
        "Scope review for ["
        + parent["identifier"]
        + "](/SDV/issues/"
        + parent["identifier"]
        + "). Use sdv_candidate.inspect_assignment. Check owner intent, the proposed trace, "
        "current code, open work and scope. Authorize Requirements Analysis only if compatible. "
        "Call sdv_candidate.record_decision once with pass or revise and an English rationale. "
        "No implementation, publication, owner approval, deployment or device access."
    )


def lead_review(parent, key, briefing):
    """Keep initial scope review and technical arbitration distinct on the same parent."""
    if "engineeringConflict" not in briefing:
        return REVIEW, review_text(parent, key)
    require(briefing["engineeringConflict"]["kind"] == "technical")
    return DESIGN_REVIEW, (
        "Engineering Lead decision v1 · lead · " + key + "\n\n"
        "Resolve the returned design for ["
        + parent["identifier"]
        + "](/SDV/issues/"
        + parent["identifier"]
        + "). Use sdv_candidate.inspect_assignment and inspect every "
        "numbered page. Compare the latest finding, conflicting clauses and pinned sources. "
        "Choose a single compatible implementation rule and state what it replaces, why, "
        "and the required checks. Record pass with that English decision through "
        "sdv_candidate.record_decision. Use revise for a real unresolved conflict and name "
        "the trade-off, options and recommendation. No native approval, acceptance change, "
        "sign-off, implementation, publication, equipment access or deployment."
    )


def review_role(cfg, project, parent, task, run, data):
    require(profile_marker(profiles.registered(cfg)) in parent["description"].splitlines())
    require(data["role"] == "lead" and data["task"] == task["id"] == run["issueId"])
    require(data["parent"] == task["parentId"] == parent["id"])
    require(task["assigneeAgentId"] == run["agentId"] == cfg["lead"] == project["leadAgentId"])
    require(run["status"] == "running" and task["status"] in ("todo", "in_progress"))
    require(project["status"] == "in_progress" and project["decisionOwnerUserId"] == cfg["owner"])
    require(
        project["companyId"]
        == run["companyId"]
        == parent["companyId"]
        == task["companyId"]
        == cfg["company"]
    )
    require(project["id"] == task["projectId"] == parent["projectId"] == cfg["project"])
    require(task["projectWorkspaceId"] == parent["projectWorkspaceId"] == cfg["workspace"])
    require(parent["assigneeAgentId"] == cfg["lead"] and parent["status"] == "backlog")
    require(parent["originIssueId"] == cfg["chat"] and parent["createdByAgentId"] == cfg["agent"])
    require(parent["description"].startswith(MARKER + " · "))
    require(data["briefing"]["assignment"] == parent["description"])
    require(data["key"] == fingerprint(data["briefing"]))
    title, description = lead_review(parent, data["key"], data["briefing"])
    require(task["title"] == title and task["description"] == description)
    return "lead"
