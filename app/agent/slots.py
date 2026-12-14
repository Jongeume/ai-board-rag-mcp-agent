from typing import TypedDict


Slot = TypedDict("Slot", {
    "key": str,
    "label": str,
    "tools": tuple[str, ...],
    "post_id": int | None,
    "hint": str,
})


def _slot(
    key: str,
    label: str,
    tools: tuple[str, ...],
    post_id: int | None = None,
    *,
    hint: str | None = None,
) -> Slot:
    if hint is None:
        target = f"(post_id={post_id})" if post_id is not None else ""
        hint = f"{' 또는 '.join(tools)}{target} 성공 필요"
    return Slot(key=key, label=label, tools=tools, post_id=post_id, hint=hint)


def _detail_slots(steps: list[dict], min_score: float) -> list[Slot]:
    for step in reversed(steps):
        if step["tool"] == "detect_duplicate" and step["ok"]:
            result = step.get("result") or {}
            candidates = result.get("candidates", [])
            post_ids = [hit["post_id"] for hit in candidates if hit["score"] >= min_score][:2]
            return [
                _slot(f"detail:{post_id}", f"관련 글 상세 #{post_id}", ("get_post",), post_id)
                for post_id in post_ids
            ]
    return [_slot(
        "detail", "관련 글 상세", ("detect_duplicate",),
        hint="detect_duplicate 로 관련 글을 찾은 뒤 문턱 이상 관련 글(앞 2개)을 get_post 로 조회",
    )]


def slots_for(state: dict, min_score: float) -> list[Slot]:
    intent = state.get("intent")
    if intent == "thread_summary":
        post_id = state.get("post_id")
        if post_id is None:
            return [_slot("candidates", "후보 글", ("search_posts",))]
        return [
            _slot("post", "글 · 요약 (글)", ("get_post",), post_id),
            _slot("summary", "글 · 요약 (요약)", ("summarize_thread",), post_id),
        ]
    if intent == "rag_qa":
        return [_slot("answer", "답변 또는 후보", ("rag_ask", "search_posts"))]

    slots = []
    if intent in ("check_draft", "duplicate_check"):
        slots.append(_slot("duplicate", "중복 판단", ("detect_duplicate",)))
    if intent == "check_draft":
        slots.extend(_detail_slots(state.get("steps", []), min_score))
    if intent in ("check_draft", "writing_help"):
        slots.append(_slot("tags", "추천 태그", ("suggest_tags",)))
    return slots


def _matches_call(slot: Slot, name: str, args: dict) -> bool:
    post_id = slot["post_id"]
    return name in slot["tools"] and (post_id is None or args.get("post_id") == post_id)


def is_filled(slot: Slot, steps: list[dict]) -> bool:
    return any(
        step["ok"] and _matches_call(slot, step["tool"], step.get("args", {}))
        for step in steps
    )


def empty_slots(state: dict, min_score: float) -> list[Slot]:
    steps = state.get("steps", [])
    return [slot for slot in slots_for(state, min_score) if not is_filled(slot, steps)]


def slot_for_call(state: dict, min_score: float, name: str, args: dict) -> Slot | None:
    return next(
        (slot for slot in empty_slots(state, min_score) if _matches_call(slot, name, args)),
        None,
    )
