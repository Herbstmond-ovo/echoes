"""Streamlit 界面的渲染与交互测试：全部离线，不触发真实模型调用。"""

from __future__ import annotations

from pathlib import Path

from streamlit.testing.v1 import AppTest

from src import alignment, claim_extractor, llm_client

APP_PATH = str(Path(__file__).resolve().parents[1] / "app.py")


def _enter_app(monkeypatch, env_sink: list | None = None) -> AppTest:
    # 屏蔽本地 .env 与环境密钥，保证离线测试起点确定
    monkeypatch.setattr(llm_client, "_load_env", lambda: None)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_BASE_URL", raising=False)
    monkeypatch.delenv("OPENAI_MODEL", raising=False)
    monkeypatch.delenv("OPENAI_TEMPERATURE", raising=False)
    monkeypatch.delenv("ALIGNMENT_RUNS", raising=False)

    def fake_save_env(path, updates):
        # 模拟 save_env_settings：记录写入内容并同步进程环境变量，绝不触碰真实 .env
        if env_sink is not None:
            env_sink.append((Path(path), dict(updates)))
        for key, value in updates.items():
            if value is not None:
                monkeypatch.setenv(key, str(value))
        return Path(path)

    monkeypatch.setattr(llm_client, "save_env_settings", fake_save_env)

    at = AppTest.from_file(APP_PATH).run(timeout=30)
    assert not at.exception
    assert at.button[0].label == "进入翻译评估 →"
    at.button[0].click().run(timeout=30)
    assert not at.exception
    return at


def test_app_renders_shared_llm_toggle(monkeypatch):
    at = _enter_app(monkeypatch)
    assert any("把一段原文和译文放进来。" in item.value for item in at.markdown)
    assert [tab.label for tab in at.tabs] == ["单篇分析", "CSV 批量"]
    assert len(at.checkbox) == 1
    assert at.checkbox[0].label == "完整语义评估（关闭 = 离线演示 Mock）"


def test_config_dialog_probe_apply_and_reset(monkeypatch):
    monkeypatch.setattr(llm_client, "_chat", lambda *a, **k: "OK")
    saved_env: list = []
    at = _enter_app(monkeypatch, env_sink=saved_env)

    assert any("SAFE MODE" in item.value for item in at.markdown)
    at.button(key="open_config_top").click().run(timeout=30)
    assert not at.exception

    at.text_input(key="cfg_api_key").set_value("sk-frontend-12345678")
    at.text_input(key="cfg_model").set_value("deepseek-chat")
    at.text_input(key="cfg_base_url").set_value("https://api.deepseek.com/v1")
    at.slider(key="cfg_alignment_runs").set_value(3)
    at.number_input(key="cfg_w_claim").set_value(50.0)
    at.number_input(key="cfg_w_detail").set_value(50.0)
    at.number_input(key="cfg_w_tone").set_value(0.0)
    at.number_input(key="cfg_w_trace").set_value(0.0)

    at.button(key="cfg_test_conn").click().run(timeout=30)
    assert not at.exception
    assert any("模型连接成功" in item.value for item in at.markdown)

    at.button(key="cfg_save_apply").click().run(timeout=30)
    assert not at.exception
    assert any("MODEL READY" in item.value for item in at.markdown)
    assert any("deepseek-chat" in item.value for item in at.markdown)
    assert at.checkbox[0].value is True
    # 「保存并应用」必须真正写入仓库根目录 .env，而不是只在当前会话覆盖
    assert any("已保存到仓库根目录 .env" in item.value for item in at.markdown)
    assert len(saved_env) == 1
    env_path, updates = saved_env[0]
    assert env_path.name == ".env"
    assert updates["OPENAI_API_KEY"] == "sk-frontend-12345678"
    assert updates["OPENAI_MODEL"] == "deepseek-chat"
    assert updates["OPENAI_BASE_URL"] == "https://api.deepseek.com/v1"
    assert updates["ALIGNMENT_RUNS"] == "3"
    assert updates["OPENAI_TEMPERATURE"] == "0"

    # 恢复环境默认：清除会话覆盖后仍从 .env / 环境变量读回已保存的配置
    at.button(key="open_config_top").click().run(timeout=30)
    at.button(key="cfg_reset_env").click().run(timeout=30)
    assert not at.exception
    assert any("MODEL READY" in item.value for item in at.markdown)
    assert any("deepseek-chat" in item.value for item in at.markdown)


def test_config_dialog_session_only_does_not_touch_env(monkeypatch):
    saved_env: list = []
    at = _enter_app(monkeypatch, env_sink=saved_env)

    at.button(key="open_config_top").click().run(timeout=30)
    at.text_input(key="cfg_api_key").set_value("sk-session-12345678")
    at.text_input(key="cfg_model").set_value("session-only-model")
    at.button(key="cfg_session_only").click().run(timeout=30)
    assert not at.exception
    # 「仅本次会话」只覆盖当前会话，不改动 .env
    assert saved_env == []
    assert any("MODEL READY" in item.value for item in at.markdown)
    assert any("session-only-model" in item.value for item in at.markdown)
    assert any("未写入 .env" in item.value for item in at.markdown)

    # 清除会话覆盖后回到环境默认（无密钥 → SAFE MODE）
    at.button(key="open_config_top").click().run(timeout=30)
    at.button(key="cfg_reset_env").click().run(timeout=30)
    assert not at.exception
    assert any("SAFE MODE" in item.value for item in at.markdown)


def test_single_analysis_and_score_traceability_views(monkeypatch):
    def fake_complete_json(system, user, **kwargs):
        if "原子主张" in system:
            if "nature" in user:
                return {
                    "claims": [
                        {
                            "text": "recent research showed nature can regulate our sense of time",
                            "kind": "attribution",
                            "subject": "recent research",
                            "predicate": "showed",
                            "object": "nature can regulate our sense of time",
                            "qualifiers": [],
                        }
                    ]
                }
            return {
                "claims": [
                    {
                        "text": "最近的研究表明，大自然可以调节我们的时间感。",
                        "kind": "attribution",
                        "subject": "最近的研究",
                        "predicate": "表明",
                        "object": "大自然可以调节我们的时间感",
                        "qualifiers": [],
                    }
                ]
            }
        if "对齐" in system:
            return {
                "alignments": [
                    {
                        "source_id": "S1",
                        "target_id": "T1",
                        "status": "preserved",
                        "confidence": 0.96,
                        "detail_score": 1.0,
                        "tone_score": None,
                        "reason": "研究结论与来源归属均保留",
                    }
                ],
                "traceability_score": 0.9,
                "traceability_reason": "保留了研究引导来源",
            }
        raise AssertionError("未预期的模型提示词")

    monkeypatch.setattr(claim_extractor, "complete_json", fake_complete_json)
    monkeypatch.setattr(alignment, "complete_json", fake_complete_json)

    at = _enter_app(monkeypatch)
    # 在配置窗口填入测试密钥并应用
    at.button(key="open_config_top").click().run(timeout=30)
    at.text_input(key="cfg_api_key").set_value("sk-mock-12345678")
    at.button(key="cfg_save_apply").click().run(timeout=30)

    # 载入示例文本并执行单篇分析
    at.button(key="load_example").click().run(timeout=30)
    at.button(key="run_single").click().run(timeout=30)
    assert not at.exception
    assert any("评分溯源与证据链" in item.value for item in at.markdown)
    assert any("100.0" in item.value for item in at.markdown)

    # 依次切换四个评分溯源视角
    for view_name in ("维度逐条明细", "主张与原文定位", "多轮与运行溯源", "总分合成链路"):
        at.segmented_control(key="trace_view_single").set_value(view_name).run(timeout=30)
        assert not at.exception

    # 验证维度溯源与原文高亮均成功渲染
    at.segmented_control(key="trace_view_single").set_value("维度逐条明细").run(timeout=30)
    at.selectbox(key="trace_dim_single").set_value("traceability").run(timeout=30)
    assert any("保留了研究引导来源" in item.value for item in at.markdown)

    at.segmented_control(key="trace_view_single").set_value("主张与原文定位").run(timeout=30)
    assert any("<mark class=\"ec-hl\"" in item.value for item in at.markdown)


def test_offline_safe_mode_traceability_and_batch_drilldown(monkeypatch):
    at = _enter_app(monkeypatch)
    at.button(key="load_example").click().run(timeout=30)
    at.button(key="run_single").click().run(timeout=30)
    assert not at.exception
    assert any("降级熔断溯源" in item.value for item in at.markdown)

    # 模拟存在批量分析结果时，批内样本下钻与单篇结果不发生控件 key 冲突
    sample_a = dict(at.session_state["single_result"], sample_id="sample-A")
    sample_b = dict(at.session_state["single_result"], sample_id="sample-B")
    at.session_state["batch_results"] = [sample_a, sample_b]
    at.run(timeout=30)
    assert not at.exception
    assert any("单样本下钻溯源" in item.value for item in at.markdown)
    at.selectbox(key="batch_sample_select").set_value(1).run(timeout=30)
    assert not at.exception


def test_batch_failed_sample_shows_error_without_breaking_others(monkeypatch):
    at = _enter_app(monkeypatch)
    at.button(key="load_example").click().run(timeout=30)
    at.button(key="run_single").click().run(timeout=30)
    assert not at.exception

    good = dict(at.session_state["single_result"], sample_id="sample-ok")
    failed_reason = "该样本处理失败：缺少 source_text 或 translated_text"
    failed = {
        "sample_id": "sample-bad",
        "error": failed_reason,
        "degraded": True,
        "degraded_reasons": [failed_reason],
        "unstable": False,
        "evaluation": {"overall_score": None, "dimensions": {}, "counts": {}},
        "alignments": [],
        "source_claims": [],
        "target_claims": [],
        "report_markdown": "",
    }
    at.session_state["batch_results"] = [good, failed]
    at.run(timeout=30)
    assert not at.exception
    at.selectbox(key="batch_sample_select").set_value(1).run(timeout=30)
    assert not at.exception
    assert any("样本处理失败" in item.value for item in at.markdown)
    assert any(failed_reason in item.value for item in at.markdown)
