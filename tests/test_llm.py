"""The model backends against a local fake server: no key, no network, no cost."""

import base64
import io
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from PIL import Image

from danmakugen import LLMConfig, cli
from danmakugen.llm import LLMError, PRESETS, create
from danmakugen.llm.base import similar_models
from danmakugen.llm.openai_compat import _NO_MODEL
from danmakugen.llm.selftest import check


class Server:
    """`reply(body, server)` returns text, or (status, json) for an error."""

    def __init__(self, reply, models=()):
        self.bodies, self.model_calls, self.headers = [], 0, []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _send(self, code, obj):
                raw = json.dumps(obj, ensure_ascii=False).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_GET(self):
                outer.model_calls += 1
                if models is None:
                    return self._send(404, {"error": "no such route"})
                self._send(200, {"data": [{"id": m, "type": "model", "display_name": m, "created_at": "2026-01-01T00:00:00Z"} for m in models],
                                 "has_more": False, "first_id": None, "last_id": None})

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                outer.bodies.append(body)
                outer.headers.append(dict(self.headers))
                res = reply(body, outer)
                if isinstance(res, tuple):
                    return self._send(*res)
                self._send(200, {"choices": [{"message": {"content": res}, "finish_reason": "stop"}]})

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.httpd.server_port}/v1"
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for env in {"DANMAKU_LLM_PROVIDER", "DANMAKU_LLM_API_KEY", "DANMAKU_LLM_BASE_URL", "DANMAKU_LLM_MODEL", "DANMAKU_LLM_VISION_MODEL",
                *(e for p in PRESETS.values() for e in p.key_envs)}:
        monkeypatch.delenv(env, raising=False)


@pytest.fixture
def serve():
    running = []

    def start(reply, models=()):
        running.append(Server(reply, models))
        return running[-1]
    yield start
    for s in running:
        s.close()


def picture(body):
    """The image a request carries, or None."""
    content = body["messages"][-1]["content"]
    if isinstance(content, str):
        return None
    url = content[0]["image_url"]["url"]
    return Image.open(io.BytesIO(base64.b64decode(url.split(",", 1)[-1]))).convert("RGB")


def seeing(body, _server):
    img = picture(body)
    if img is None:
        return "收到"
    names = {(220, 30, 30): "红", (30, 160, 60): "绿", (30, 80, 220): "蓝", (250, 210, 30): "黄", (0, 0, 0): "黑"}
    return names[img.getpixel((5, 5))]


def cfg(server, provider="custom", **kw):
    kw.setdefault("model", None if PRESETS[provider].model else "m")
    return LLMConfig(provider=provider, api_key="k", base_url=server.url, retries=0, **kw)


# ------------------------------------------------------------------- presets

@pytest.mark.parametrize("provider,extra", [("deepseek", {"thinking": {"type": "disabled"}}), ("doubao", {"thinking": {"type": "disabled"}}),
                                            ("glm", {"thinking": {"type": "disabled"}}), ("qwen", {"enable_thinking": False}), ("gemini", {})])
def test_preset_request(serve, tmp_path, provider, extra):
    s = serve(seeing)
    llm = create(cfg(s, provider))
    img = tmp_path / "a.png"
    Image.new("RGB", (64, 64), (220, 30, 30)).save(img)
    assert llm.complete("s", "t") == "收到"
    assert llm.complete("s", "t", [img]) == "红"
    text, image = s.bodies
    assert text["model"] == PRESETS[provider].model and image["model"] == PRESETS[provider].vision_model
    for body in s.bodies:
        assert {k: v for k, v in body.items() if "thinking" in k} == extra
    url = image["messages"][-1]["content"][0]["image_url"]["url"]
    assert url.startswith("data:image/png;base64,") != (provider == "glm")  # GLM documents bare base64


def test_extra_body_can_be_replaced(serve):
    s = serve(seeing)
    create(cfg(s, "deepseek", extra_body={})).complete("s", "t")
    create(cfg(s, "deepseek", extra_body={"top_p": 0.8})).complete("s", "t")
    assert "thinking" not in s.bodies[0]
    assert s.bodies[1]["top_p"] == 0.8 and "thinking" not in s.bodies[1]


# ------------------------------------------------------------ rejected fields

def test_rejected_fields_are_dropped_once(serve):
    def picky(body, _):
        if "enable_thinking" in body:
            return 400, {"error": {"message": "parameter.enable_thinking is not supported by this model"}}
        if "temperature" in body:
            return 400, {"error": {"message": "temperature is fixed for this model"}}
        if "max_tokens" in body:
            return 400, {"error": {"message": "Unsupported parameter: 'max_tokens'. Use 'max_completion_tokens' instead."}}
        return "好"
    s = serve(picky)
    llm = create(cfg(s, "qwen"))  # retries=0: dropping a field must not use up an attempt
    assert llm.complete("s", "t") == "好"
    assert len(s.bodies) == 4 and s.bodies[-1]["max_completion_tokens"] == 8000
    assert llm.complete("s", "t") == "好"
    assert len(s.bodies) == 5  # the second call already knows


def test_unrelated_400_is_reported(serve):
    s = serve(lambda b, _: (400, {"error": {"message": "content blocked"}}))
    with pytest.raises(LLMError, match="content blocked"):
        create(cfg(s, "qwen")).complete("s", "t")
    assert len(s.bodies) == 1 and s.model_calls == 0


def test_output_used_up_by_thinking(serve):
    s = serve(lambda b, _: (200, {"choices": [{"message": {"content": "", "reasoning_content": "嗯……"}, "finish_reason": "length"}]}))
    with pytest.raises(LLMError, match="输出额度"):
        create(cfg(s)).complete("s", "t")


# -------------------------------------------------------------- unknown model

@pytest.mark.parametrize("message", [
    "Model Not Exist", "The model `gpt-9` does not exist or you do not have access to it.",
    "models/gemini-2.5-flash is not found for API version v1main, or is not supported for generateContent.",
    "The model or endpoint doubao-x does not exist or you do not have access to it.", "模型不存在，请检查模型代码。",
    "Not found the model kimi-latest or Permission denied", "foo/bar is not a valid model ID", 'model "qwen9" not found, try pulling it first',
    "Your account 1 has not activated the model doubao-x. Please activate the model service in the Ark Console.",
    "The model `x` has been deprecated, learn more here"])
def test_unknown_model_wordings(message):
    assert _NO_MODEL.search(json.dumps({"error": {"message": message}}, ensure_ascii=False))


@pytest.mark.parametrize("message", ["This model does not support image input", "Invalid API key", "insufficient balance",
                                     "This model's maximum context length is 65536 tokens", "请求内容不合规"])
def test_other_errors_are_not_unknown_model(message):
    assert not _NO_MODEL.search(json.dumps({"error": {"message": message}}, ensure_ascii=False))


def test_unknown_model_suggests_close_ids(serve):
    s = serve(lambda b, _: (404, {"error": {"message": "Model Not Exist"}}), models=["models/deepseek-flash", "deepseek-pro", "text-embedding-v4"])
    llm = create(cfg(s, model="deepseek-chat", vision_model="deepseek-see"))
    with pytest.raises(LLMError) as e:
        llm.complete("s", "t")
    msg = str(e.value)
    assert "deepseek-chat" in msg and "deepseek-flash" in msg and "deepseek-pro" in msg and "embedding" not in msg and "--model" in msg
    with pytest.raises(LLMError):
        llm.complete("s", "t")
    assert s.model_calls == 1  # asked once, remembered


def test_unknown_image_model_names_the_other_flag(serve, tmp_path):
    s = serve(lambda b, _: (404, {"error": {"message": "Model Not Exist"}}), models=None)
    img = tmp_path / "a.png"
    Image.new("RGB", (64, 64)).save(img)
    with pytest.raises(LLMError, match="see-x.*--vision-model"):
        create(cfg(s, vision_model="see-x")).complete("s", "t", [img])


def test_similar_models():
    ids = ["qwen-plus", "qwen-max", "qwen3.7-plus", "wan-video", "deepseek-flash"]
    assert similar_models("qwen-vl-max", ids)[0] == "qwen-max"
    assert set(similar_models("qwen-vl-max", ids)) <= {"qwen-plus", "qwen-max", "qwen3.7-plus"}
    assert similar_models("abc", []) == []


# --------------------------------------------------------------- doctor --llm

def run_cli(capsys, *argv):
    assert cli.main(list(argv)) == 0
    return json.loads(capsys.readouterr().out)


def test_doctor_llm_ok(serve, capsys):
    s = serve(seeing)
    out = run_cli(capsys, "doctor", "--llm", "--provider", "deepseek", "--api-key", "sk-secret", "--base-url", s.url)
    assert out["ok"] and out["llm"]["ok"] and out["llm"]["text"]["ok"] and out["llm"]["image"]["ok"]
    assert out["llm"]["model"] == "deepseek-flash" and len(s.bodies) == 2
    assert "sk-secret" not in json.dumps(out)


def test_doctor_without_llm_sends_nothing(capsys):
    assert "llm" not in run_cli(capsys, "doctor")


def test_doctor_reports_a_missing_key(capsys):
    out = run_cli(capsys, "doctor", "--llm", "--provider", "qwen")
    assert not out["ok"] and "DASHSCOPE_API_KEY" in out["llm"]["error"]


def test_doctor_reports_a_wrong_key(serve, capsys):
    s = serve(lambda b, _: (401, {"error": {"message": "invalid api key"}}))
    out = run_cli(capsys, "doctor", "--provider", "deepseek", "--api-key", "x", "--base-url", s.url)
    assert not out["ok"] and "API Key 不对" in out["llm"]["error"] and "invalid api key" in out["llm"]["error"]


def test_check_notices_a_blind_model(serve):
    s = serve(lambda b, _: "收到" if picture(b) is None else "我看不到图片")
    res = check(cfg(s, vision_model="blind"))
    assert res["text"]["ok"] and not res["image"]["ok"] and not res["ok"] and "--vision-model" in res["error"]


def test_check_without_image_model(serve):
    s = serve(seeing)
    res = check(cfg(s))
    assert res["ok"] and res["image"]["ok"] is None and len(s.bodies) == 1


# -------------------------------------------------------------------- Claude

def test_claude_unknown_model(serve):
    pytest.importorskip("anthropic")
    s = serve(lambda b, _: (404, {"type": "error", "error": {"type": "not_found_error", "message": "model: claude-opus-5-55"}}),
              models=["claude-opus-5-6", "claude-sonnet-5-6"])
    llm = create(LLMConfig(provider="claude", api_key="k", base_url=s.url.removesuffix("/v1"), model="claude-opus-5-55", retries=0))
    with pytest.raises(LLMError, match="claude-opus-5-6"):
        llm.complete("s", "t")
    assert "temperature" not in s.bodies[0] and s.bodies[0]["output_config"] == {"effort": "medium"}


def test_claude_default_model_uses_fallbacks(serve):
    pytest.importorskip("anthropic")
    s = serve(lambda b, _: (400, {"type": "error", "error": {"type": "invalid_request_error", "message": "stop here"}}))
    with pytest.raises(LLMError, match="stop here"):
        create(LLMConfig(provider="claude", api_key="k", base_url=s.url.removesuffix("/v1"), retries=0)).complete("s", "t")
    assert s.bodies[0]["model"] == "claude-opus-5-6" and s.bodies[0]["fallbacks"] == "default"


@pytest.mark.parametrize("raised,expected", [
    ("Messages.stream() got an unexpected keyword argument 'fallbacks'", "pip install -U anthropic"),
    ('"Could not resolve authentication method. Expected one of api_key, auth_token"', "ANTHROPIC_API_KEY")])
def test_claude_sdk_type_errors(raised, expected):
    pytest.importorskip("anthropic")
    from types import SimpleNamespace as NS

    def stream(**kw):
        raise TypeError(raised)
    llm = create(LLMConfig(provider="claude", api_key="k"))
    llm.client = NS(beta=NS(messages=NS(stream=stream)))
    with pytest.raises(LLMError, match=expected):
        llm.complete("s", "t")
