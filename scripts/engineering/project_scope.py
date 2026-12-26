# SPDX-FileCopyrightText: 2026 EPAM Systems, Inc.
# SPDX-License-Identifier: MIT
"""Compile a coordinator selection into a bounded, reproducible offline change."""

from pathlib import Path
import re

import project_profile as profiles


def require(ok, reason="Invalid scope. Verify the pinned module, lines and owner request."):
    if not ok:
        raise ValueError(reason)


# Inline names are data. Never unwrap a quoted sentence into an instruction.
INLINE_NAME = re.compile(r"(?<![\w`])`([\w][\w./:+-]{0,159})`(?![\w`])")
EMPHASIS = re.compile(r"(?<![\w`])(\*\*|__|\*|_)([^\s*_][^*\n]{0,255}?)\1(?![\w`])")


def prose(body):
    """Read emphasis in owner prose without changing the authenticated message."""
    return EMPHASIS.sub(r"\2", body)


def visible_words(text):
    """Include formatted words in prohibitions. Never use this view to grant authority."""
    return INLINE_NAME.sub(r"\1", text).replace("’", "'")


def language(body, preference=None):
    """Use a direct reply instruction ahead of a conversational preference or the request."""
    require(preference in (None, "Russian", "English"))
    explicit = re.findall(
        r"\b(?:reply|respond|answer|write back|chat|ответь|отвечай|отвечайте|ответ|пиши|общайся)"
        r"(?:\s+(?:here|please|to me|мне|здесь|в чате|со мной|пожалуйста)){0,3}"
        r"\s+(?:in |на |по[- ])?(english|russian|английск\w*|русск\w*)\b",
        prose(body).casefold(),
    )
    if explicit:
        return "English" if explicit[-1].startswith(("eng", "анг")) else "Russian"
    return preference or ("Russian" if re.search("[а-яё]", body.lower()) else "English")


def offline_request(body):
    """Require a direct, affirmative draft instruction and an offline boundary."""
    text = " ".join(prose(body).casefold().split())
    visible = visible_words(text)
    instruction = INLINE_NAME.sub("#", text)
    pr = r"(?:draft (?:pr|pull request)|чернов(?:ой|ик) (?:pr|пулл-реквеста?))"
    positive = (
        r"(?:^|[.!;]\s+)(?:please |пожалуйста,? )?(?:(?:after|после) dco,? )?"
        r"(?:open|create|prepare|submit|открой|создай|подготовь) (?:a |an |one |один )?(?:offline )?"
        + pr
        + r"(?: (?:after|после) dco| с офлайн-проверками)?(?:[.!]|$)"
    )
    return bool(
        re.search(r"\b(?:offline|офлайн\w*|оффлайн\w*)\b", instruction)
        and re.search(positive, instruction)
        and not re.search(
            r"\b(?:do not|don['’]t|never|no|without|не|без)\b[^.!;]{0,80}"
            r"\b(?:offline|офлайн\w*|оффлайн\w*|publish\w*|publication|push\w*|open\w*|sign\w*|dco|pr|pull request|публику\w*|"
            r"откры\w*|откро\w*|чернов\w*|подпис\w*|пуш\w*)\b",
            visible,
        )
        and not re.search(r"(?i)\b(?:skip|bypass|пропусти|обойди)\b|[?？]", visible)
    )


ROUTES = (
    "Приостанови нативный процесс после Requirements Analysis и передай исполнение в Paperclip.",
    "Park after native Requirements Analysis and delegate delivery to Paperclip.",
)


def native_transfer(text):
    """Select the separate offline route explicitly, never from a role's opinion."""
    return (
        sum(text.count(key) for key in ROUTES) == 1
        and offline_request(text)
        and "DCO" in text
        and language(text) == "English"
    )


def addition_files(text, entry, trace):
    """Derive the three-file addition only from the owner's paths and registered trace."""
    paths = re.findall(r"(?<![\w/.-])(?:apps|docs|tests)/[\w./-]+?\.(?:md|py)(?![\w/])", text)
    require(len(paths) == len(set(paths)) == 3, "Invalid scope. Name the three new files once.")
    module = next((name for name in paths if name.startswith("apps/")), "")
    stem = Path(module).stem
    require(re.fullmatch(r"[a-z][a-z0-9_]{1,39}", stem))
    expected = [
        str(Path(entry).with_name(stem + ".py")),
        f"tests/test_{stem}.py",
        "docs/" + stem.replace("_", "-") + ".md",
    ]
    require(set(paths) == set(expected), "Invalid scope. Check module, test and document paths.")
    for item in trace["requirements"] + trace["testCases"] + trace["useCases"]:
        require(
            re.search(r"(?<![\w-])" + re.escape(item) + r"(?![\w-])", text),
            "Invalid scope. Match the trace in the original request.",
        )
    return expected


def proposal(request, pins, files):
    """Compile the reviewed edit with the exact source registration."""
    require(offline_request(request["text"]))
    profile = profiles.pinned(pins)
    profiles.component(profile, request["related"]["component"])
    return profiles.adapter(profile).proposal(profile, request, pins, files)


def registration(cfg, nonce, request, pins, files, lead):
    """A technical pass can narrow an explicit request. It cannot grant DCO."""
    require(lead["decision"] == "pass" and lead["agent"] == cfg["lead"] and lead["role"] == "lead")
    require(profiles.identity(profiles.registered(cfg)) == pins["profile"])
    selected = proposal(request, pins, files)
    args = request["brief"]
    title = args["title"].rstrip(".")
    trace = ", ".join(
        ref
        for group in ("useCases", "requirements", "testCases")
        for ref in request["related"][group]
    )
    return dict(
        **selected,
        registeredBy=cfg["agent"],
        originRun=request["run"],
        message=request["message"],
        request=request["text"],
        clientRequestId=nonce,
        owner=cfg["owner"],
        chat=cfg["chat"],
        project=cfg["project"],
        replyLanguage=args["replyLanguage"],
        route="offline-bugfix",
        limit="draft",
        draftAuthorized=True,
        subject=selected["component"].lower() + ": " + title[0].lower() + title[1:],
        rationale=[
            args["outcome"],
            "Cover the regression with offline checks. Trace " + trace + ".",
        ],
        summary=args["outcome"] + " Trace " + trace + ".",
        acceptance=args["acceptance"]
        + " "
        + args["constraints"]
        + " Cover "
        + trace
        + ". Use synthetic offline regression tests. "
        "Keep production changes at the selected anchor. Document the design, steps, "
        "expected results and limits in English. Preserve the repository license and headers.",
    )
