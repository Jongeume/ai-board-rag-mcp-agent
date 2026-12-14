from app.agent.slots import empty_slots, slot_for_call, slots_for


def test_check_draft_slots_before_duplicate():
    state = {"intent": "check_draft", "steps": []}

    assert [slot["key"] for slot in empty_slots(state, min_score=0.75)] == [
        "duplicate", "detail", "tags",
    ]


def test_check_draft_detail_slots_follow_related_candidates():
    state = {
        "intent": "check_draft",
        "steps": [{
            "tool": "detect_duplicate",
            "args": {},
            "ok": True,
            "result": {"candidates": [
                {"post_id": 3, "score": 0.9},
                {"post_id": 5, "score": 0.8},
                {"post_id": 7, "score": 0.7},
            ]},
        }],
    }

    assert [
        slot["key"] for slot in slots_for(state, min_score=0.75)
        if slot["key"].startswith("detail")
    ] == ["detail:3", "detail:5"]
    assert [
        slot for slot in slots_for(state, min_score=0.95)
        if slot["key"].startswith("detail")
    ] == []


def test_failed_step_does_not_fill():
    state = {
        "intent": "writing_help",
        "steps": [{"tool": "suggest_tags", "args": {}, "ok": False, "result": None}],
    }

    assert [slot["key"] for slot in empty_slots(state, min_score=0.75)] == ["tags"]


def test_thread_summary_slots_need_matching_post_id():
    state = {
        "intent": "thread_summary",
        "post_id": 1,
        "steps": [{
            "tool": "get_post", "args": {"post_id": 2}, "ok": True, "result": {"id": 2},
        }],
    }

    assert [slot["key"] for slot in empty_slots(state, min_score=0.75)] == ["post", "summary"]


def test_rag_qa_answer_filled_by_search_posts():
    state = {
        "intent": "rag_qa",
        "steps": [
            {"tool": "rag_ask", "args": {}, "ok": False, "result": None},
            {"tool": "search_posts", "args": {}, "ok": True, "result": []},
        ],
    }

    assert empty_slots(state, min_score=0.75) == []


def test_slot_for_call():
    state = {
        "intent": "check_draft",
        "steps": [{
            "tool": "detect_duplicate",
            "args": {},
            "ok": True,
            "result": {"candidates": [
                {"post_id": 3, "score": 0.9},
                {"post_id": 5, "score": 0.8},
            ]},
        }],
    }

    assert slot_for_call(state, 0.75, "get_post", {"post_id": 3})["key"] == "detail:3"
    assert slot_for_call(state, 0.75, "get_post", {"post_id": 4}) is None

    state["steps"].append({
        "tool": "get_post", "args": {"post_id": 3}, "ok": True, "result": {"id": 3},
    })

    assert slot_for_call(state, 0.75, "get_post", {"post_id": 3}) is None
