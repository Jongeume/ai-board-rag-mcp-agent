import os
import subprocess
import sys
import types

import httpx2
import pytest

from app import llm
from app.db import REPO_ROOT


def test_missing_key_raises_without_network(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.setattr(llm, "_call_gemini", lambda *a: pytest.fail("네트워크 호출됨"))
    with pytest.raises(llm.LLMError) as e:
        llm.generate("hi")
    assert str(e.value) == "GEMINI_API_KEY가 설정되지 않았습니다"


@pytest.mark.parametrize("reply", [None, "", "   "])
def test_empty_reply_is_error(monkeypatch, reply):
    monkeypatch.setenv("GEMINI_API_KEY", "k")
    monkeypatch.setattr(llm, "_call_gemini", lambda *a: reply)
    with pytest.raises(llm.LLMError) as e:
        llm.generate("hi")
    assert str(e.value) == "Gemini가 빈 응답을 돌려주었습니다"


def test_client_gets_api_key_model_and_timeout(monkeypatch):
    seen = {}

    class FakeModels:
        def generate_content(self, model, contents, **kw):
            seen["model"], seen["contents"] = model, contents
            return types.SimpleNamespace(text="답")

    class FakeClient:
        def __init__(self, api_key=None, http_options=None, **kw):
            seen["api_key"], seen["http_options"] = api_key, http_options
            self.models = FakeModels()

    monkeypatch.setattr(llm.genai, "Client", FakeClient)
    monkeypatch.setattr(llm, "_call_gemini", llm._real_call_gemini)
    assert llm._call_gemini("질문", "k", "m") == "답"
    assert seen["api_key"] == "k" and seen["model"] == "m" and seen["contents"] == "질문"
    assert seen["http_options"].timeout == llm._http_options().timeout == 30 * 1000  # Task 0 Step 8 의 단위


def test_rate_limit_message():
    class E(Exception):
        code = 429

    assert llm._classify_error(E()) == "무료 호출 한도를 넘었습니다. 분당 한도면 잠시 후, 일일 한도면 내일 다시 시도하세요"


def test_timeout_message(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "k")

    def slow(*a):
        raise TimeoutError()

    monkeypatch.setattr(llm, "_call_gemini", slow)
    with pytest.raises(llm.LLMError) as e:
        llm.generate("hi")
    assert str(e.value) == "Gemini 응답이 30초 안에 오지 않았습니다"


def test_sdk_timeout_exception_is_timeout():
    assert llm._classify_error(httpx2.TimeoutException("t")) == "Gemini 응답이 30초 안에 오지 않았습니다"


def test_current_model_reads_env(monkeypatch):
    monkeypatch.setenv("GEMINI_MODEL", "my-model")
    assert llm.current_model() == "my-model"
    for empty in ("", "  "):
        monkeypatch.setenv("GEMINI_MODEL", empty)
        assert llm.current_model() == llm.DEFAULT_MODEL
    monkeypatch.delenv("GEMINI_MODEL")
    assert llm.current_model() == llm.DEFAULT_MODEL


def test_conftest_blocks_real_call():
    with pytest.raises(pytest.fail.Exception):
        llm._call_gemini("x", "k", "m")


def test_sdk_error_becomes_llm_error(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "k")

    def boom(*a):
        raise RuntimeError("x" * 500)

    monkeypatch.setattr(llm, "_call_gemini", boom)
    with pytest.raises(llm.LLMError) as e:
        llm.generate("hi")
    assert str(e.value) == ("Gemini 호출 실패: " + "x" * 500)[:200]


def test_smoke_script_without_key(tmp_path):
    env = dict(os.environ, GEMINI_API_KEY="", GEMINI_MODEL="smoke-model")
    r = subprocess.run([sys.executable, str(REPO_ROOT / "scripts" / "llm_smoke.py")], cwd=REPO_ROOT, env=env,
                       capture_output=True, text=True, encoding="utf-8")
    assert r.returncode == 1
    assert "모델: smoke-model" in r.stdout and "GEMINI_API_KEY가 설정되지 않았습니다" in r.stdout
