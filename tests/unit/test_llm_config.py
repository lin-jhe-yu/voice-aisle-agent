"""Settings and role handling for the LLM layer (no network, no keys, no SDKs needed)."""
import pytest

from voice_aisle_agent.agent.llm import (
    ROLES,
    FakeChatModel,
    LLMConfigError,
    LLMSettings,
    get_chat_model,
    load_settings,
)


def test_default_is_the_fake_provider():
    settings = load_settings("router", env={})
    assert settings.provider == "fake"
    assert settings.max_retries == 4 and settings.requests_per_minute == 0
    assert settings.deadline_s == 90.0
    assert settings.api_key is None


def test_real_provider_needs_a_model_and_a_key():
    with pytest.raises(LLMConfigError, match="LLM_MODEL"):
        load_settings("router", env={"LLM_PROVIDER": "gemini", "GEMINI_API_KEY": "k"})
    with pytest.raises(LLMConfigError, match="GEMINI_API_KEY"):
        load_settings("router", env={"LLM_PROVIDER": "gemini", "LLM_MODEL": "m"})


def test_provider_specific_key_and_generic_fallback():
    env = {"LLM_PROVIDER": "openai", "LLM_MODEL": "m", "OPENAI_API_KEY": "specific", "LLM_API_KEY": "generic"}
    assert load_settings("critic", env=env).api_key == "specific"
    env.pop("OPENAI_API_KEY")
    assert load_settings("critic", env=env).api_key == "generic"


def test_key_is_never_shown_in_repr():
    settings = load_settings("critic", env={"LLM_PROVIDER": "anthropic", "LLM_MODEL": "m", "ANTHROPIC_API_KEY": "secret-key"})
    assert "secret-key" not in repr(settings)


def test_unknown_provider_and_role_are_rejected():
    with pytest.raises(LLMConfigError, match="LLM_PROVIDER"):
        load_settings("router", env={"LLM_PROVIDER": "nope"})
    with pytest.raises(LLMConfigError, match="Unknown role"):
        load_settings("barista", env={})
    with pytest.raises(LLMConfigError, match="Unknown role"):
        get_chat_model("barista")


def test_per_role_overrides_beat_the_global_value():
    env = {
        "LLM_PROVIDER": "gemini", "GEMINI_API_KEY": "k",
        "LLM_MODEL": "small-model", "LLM_MODEL_ANSWERER": "big-model",
        "LLM_THINKING": "low", "LLM_THINKING_ANSWERER": "high",
        "LLM_MAX_OUTPUT_TOKENS": "512", "LLM_MAX_OUTPUT_TOKENS_ANSWERER": "2048",
    }
    router, answerer = load_settings("router", env=env), load_settings("answerer", env=env)
    assert (router.model, router.thinking, router.max_output_tokens) == ("small-model", "low", 512)
    assert (answerer.model, answerer.thinking, answerer.max_output_tokens) == ("big-model", "high", 2048)


def test_a_role_can_use_a_different_provider():
    env = {
        "LLM_PROVIDER": "gemini", "LLM_MODEL": "g", "GEMINI_API_KEY": "k1",
        "LLM_PROVIDER_CRITIC": "anthropic", "LLM_MODEL_CRITIC": "c", "ANTHROPIC_API_KEY": "k2",
    }
    assert load_settings("router", env=env).provider == "gemini"
    critic = load_settings("critic", env=env)
    assert (critic.provider, critic.api_key) == ("anthropic", "k2")


def test_numbers_are_validated():
    with pytest.raises(LLMConfigError, match="LLM_MAX_RETRIES"):
        load_settings("router", env={"LLM_MAX_RETRIES": "many"})
    settings = load_settings("router", env={"LLM_TIMEOUT_S": "12.5", "LLM_RPM": "10", "LLM_DEADLINE_S": "30"})
    assert settings.timeout_s == 12.5 and settings.requests_per_minute == 10 and settings.deadline_s == 30.0
    assert load_settings("router", env={"LLM_DEADLINE_S_ANSWERER": "5"}).deadline_s == 90.0
    assert load_settings("answerer", env={"LLM_DEADLINE_S_ANSWERER": "5"}).deadline_s == 5.0


def test_empty_values_count_as_unset():
    settings = load_settings("router", env={"LLM_MODEL": "", "LLM_THINKING": "", "LLM_MODEL_ROUTER": ""})
    assert settings.model == "" and settings.thinking is None


def test_extra_json_must_be_an_object():
    assert load_settings("router", env={"LLM_EXTRA_JSON": '{"top_p": 0.5}'}).extra == {"top_p": 0.5}
    with pytest.raises(LLMConfigError, match="not valid JSON"):
        load_settings("router", env={"LLM_EXTRA_JSON": "{oops"})
    with pytest.raises(LLMConfigError, match="JSON object"):
        load_settings("router", env={"LLM_EXTRA_JSON": "[1, 2]"})


def test_factory_returns_a_fake_for_every_role_without_any_setup():
    for role in ROLES:
        model = get_chat_model(role, env={})
        assert isinstance(model, FakeChatModel)
        assert model.generate([{"role": "user", "content": "hi"}]).provider == "fake"


def test_factory_accepts_explicit_settings():
    model = get_chat_model("router", settings=LLMSettings(provider="fake", model="x"))
    assert model.generate([{"role": "user", "content": "hi"}]).model_id == "x"


# ---------------------------------------------------------------- API key precedence
# Order: <PROVIDER>_API_KEY_<ROLE>, then <PROVIDER>_API_KEY, then LLM_API_KEY. There is no LLM_API_KEY_<ROLE>.
KEY_VARIABLES = [("openai", "OPENAI_API_KEY"), ("anthropic", "ANTHROPIC_API_KEY"), ("gemini", "GEMINI_API_KEY")]


def _key_env(provider, **keys):
    return {"LLM_PROVIDER": provider, "LLM_MODEL": "m", **keys}


@pytest.mark.parametrize("provider,variable", KEY_VARIABLES)
def test_only_the_role_key_is_enough(provider, variable):
    env = _key_env(provider, **{f"{variable}_ROUTER": "role-key"})
    assert load_settings("router", env=env).api_key == "role-key"


@pytest.mark.parametrize("provider,variable", KEY_VARIABLES)
def test_only_the_provider_key_is_enough_for_every_role(provider, variable):
    env = _key_env(provider, **{variable: "provider-key"})
    assert all(load_settings(role, env=env).api_key == "provider-key" for role in ROLES)


@pytest.mark.parametrize("provider,variable", KEY_VARIABLES)
def test_only_the_generic_key_is_enough(provider, variable):
    env = _key_env(provider, LLM_API_KEY="generic-key")
    assert load_settings("critic", env=env).api_key == "generic-key"


@pytest.mark.parametrize("provider,variable", KEY_VARIABLES)
def test_role_key_beats_provider_key_beats_generic_key(provider, variable):
    env = _key_env(provider, LLM_API_KEY="generic-key", **{variable: "provider-key", f"{variable}_ROUTER": "role-key"})
    assert load_settings("router", env=env).api_key == "role-key"
    assert load_settings("answerer", env=env).api_key == "provider-key"
    env.pop(variable)
    assert load_settings("answerer", env=env).api_key == "generic-key"


@pytest.mark.parametrize("provider,variable", KEY_VARIABLES)
def test_a_role_never_uses_another_roles_key(provider, variable):
    env = _key_env(provider, **{f"{variable}_ROUTER": "router-key"})
    with pytest.raises(LLMConfigError):
        load_settings("answerer", env=env)
    env[variable] = "provider-key"
    assert load_settings("answerer", env=env).api_key == "provider-key"


@pytest.mark.parametrize("provider,variable", KEY_VARIABLES)
def test_a_missing_key_names_the_variables_and_prints_no_value(provider, variable):
    env = _key_env(provider, **{f"{variable}_ROUTER": "router-secret-value"})
    with pytest.raises(LLMConfigError) as info:
        load_settings("answerer", env=env)
    message = str(info.value)
    assert f"{variable}_ANSWERER" in message and variable in message and "LLM_API_KEY" in message
    assert "router-secret-value" not in message


def test_empty_key_values_count_as_unset():
    env = _key_env("openai", OPENAI_API_KEY_ROUTER="", OPENAI_API_KEY="provider-key")
    assert load_settings("router", env=env).api_key == "provider-key"


def test_a_roles_provider_decides_which_key_variables_it_reads():
    env = {
        "LLM_PROVIDER": "gemini", "LLM_MODEL": "m", "GEMINI_API_KEY": "gemini-key",
        "LLM_PROVIDER_CRITIC": "anthropic", "LLM_MODEL_CRITIC": "c", "ANTHROPIC_API_KEY_CRITIC": "critic-key",
        "GEMINI_API_KEY_CRITIC": "wrong-provider-key",
    }
    assert load_settings("critic", env=env).api_key == "critic-key"
    assert load_settings("router", env=env).api_key == "gemini-key"
