"""Tests for tools/llm_provider.py"""

import inspect
import json
import os
import sys
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
from tools.llm_provider import (
    LANGSMITH_TRACE_URL_BASE,
    AnthropicProvider,
    CompletionAnalysis,
    FallbackChainProvider,
    GitHubModelsProvider,
    LLMProvider,
    OpenAIProvider,
    RegexFallbackProvider,
    SessionQualityContext,
    SubscriptionCLIProvider,
    _is_token_limit_error,
    _setup_langsmith_tracing,
    build_langsmith_metadata,
    check_providers,
    derive_langsmith_trace_url,
    extract_trace_id,
    get_llm_provider,
    get_quality_context_capable_providers,
    get_quality_context_support_table,
    supports_quality_context,
)


class TestProviderAvailability:
    """Test provider availability checks."""

    def test_github_models_unavailable_even_with_token(self):
        """GitHub Models has no reviewed selection since 2026-10-31, so a token alone is not enough."""
        with patch.dict(os.environ, {"GITHUB_TOKEN": "test-token"}, clear=True):
            provider = GitHubModelsProvider()
            assert provider.is_available() is False

    def test_github_models_unavailable_without_token(self):
        """GitHub Models is unavailable without GITHUB_TOKEN."""
        env = {k: v for k, v in os.environ.items() if k != "GITHUB_TOKEN"}
        with patch.dict(os.environ, env, clear=True):
            provider = GitHubModelsProvider()
            assert provider.is_available() is False

    def test_openai_available_with_key(self):
        """OpenAI is available when OPENAI_API_KEY is set."""
        with patch.dict(os.environ, {"OPENAI_API_KEY": "sk-test"}):
            provider = OpenAIProvider()
            assert provider.is_available() is True

    def test_openai_unavailable_without_key(self):
        """OpenAI is unavailable without OPENAI_API_KEY."""
        env = {k: v for k, v in os.environ.items() if k != "OPENAI_API_KEY"}
        with patch.dict(os.environ, env, clear=True):
            provider = OpenAIProvider()
            assert provider.is_available() is False

    @pytest.mark.parametrize(
        ("provider", "environment"),
        [
            (GitHubModelsProvider, {"GITHUB_TOKEN": "test-token"}),
            (OpenAIProvider, {"OPENAI_API_KEY": "sk-test"}),
            (AnthropicProvider, {"CLAUDE_API_STRANSKE": "test-key"}),
        ],
    )
    def test_provider_unavailable_when_model_selection_cannot_resolve(self, provider, environment):
        with (
            patch.dict(os.environ, environment, clear=True),
            patch("tools.llm_provider._configured_langchain_model", return_value=""),
        ):
            assert provider().is_available() is False

    def test_regex_always_available(self):
        """Regex fallback is always available."""
        provider = RegexFallbackProvider()
        assert provider.is_available() is True

    def test_check_providers_returns_dict(self):
        """check_providers returns availability dict."""
        result = check_providers()
        assert isinstance(result, dict)
        assert "github-models" in result
        assert "openai" in result
        assert "regex-fallback" in result
        assert result["regex-fallback"] is True

    def test_quality_context_capable_providers(self):
        """Quality-context-capable providers are identified."""
        result = get_quality_context_capable_providers()
        assert "github-models" in result
        assert "openai" in result
        assert "regex-fallback" not in result

    def test_quality_context_support_table(self):
        """Support table documents which built-ins accept quality_context."""
        result = get_quality_context_support_table()
        assert result["github-models"] is True
        assert result["openai"] is True
        assert result["regex-fallback"] is False


class TestLangsmithTracing:
    """Tests for LangSmith tracing environment wiring."""

    def test_langsmith_env_wires_langchain_tracing_and_key(self):
        with patch.dict(
            os.environ,
            {"LANGSMITH_API_KEY": "ls-key"},
            clear=True,
        ):
            enabled = _setup_langsmith_tracing()
            assert enabled is True
            assert os.environ["LANGCHAIN_TRACING_V2"] == "true"
            assert os.environ["LANGCHAIN_API_KEY"] == "ls-key"

    def test_langsmith_env_absent_disables_tracing(self):
        with patch.dict(os.environ, {}, clear=True):
            enabled = _setup_langsmith_tracing()
            assert enabled is False
            assert "LANGCHAIN_TRACING_V2" not in os.environ
            assert "LANGCHAIN_API_KEY" not in os.environ

    def test_langsmith_sets_default_project(self):
        with patch.dict(os.environ, {"LANGSMITH_API_KEY": "ls-key"}, clear=True):
            _setup_langsmith_tracing()
            assert os.environ["LANGCHAIN_PROJECT"] == "workflows-agents"

    def test_langsmith_preserves_custom_project(self):
        with patch.dict(
            os.environ,
            {"LANGSMITH_API_KEY": "ls-key", "LANGCHAIN_PROJECT": "my-project"},
            clear=True,
        ):
            _setup_langsmith_tracing()
            assert os.environ["LANGCHAIN_PROJECT"] == "my-project"

    def test_langsmith_preserves_existing_langchain_api_key(self):
        with patch.dict(
            os.environ,
            {"LANGSMITH_API_KEY": "ls-key", "LANGCHAIN_API_KEY": "existing"},
            clear=True,
        ):
            _setup_langsmith_tracing()
            assert os.environ["LANGCHAIN_API_KEY"] == "existing"

    def test_runtime_langsmith_key_enables_tracing_after_import(self):
        """Runtime secret injection should enable tracing without a module reload."""
        import tools.llm_provider as mod

        original = mod.LANGSMITH_ENABLED
        mod.LANGSMITH_ENABLED = False
        try:
            with patch.dict(os.environ, {"LANGSMITH_API_KEY": "ls-key"}, clear=True):
                assert mod._ensure_langsmith_enabled() is True
                assert os.environ["LANGCHAIN_API_KEY"] == "ls-key"
        finally:
            mod.LANGSMITH_ENABLED = original


class TestBuildLangsmithMetadata:
    """Tests for the centralized build_langsmith_metadata helper."""

    def test_basic_metadata_shape(self):
        with patch.dict(os.environ, {}, clear=True):
            config = build_langsmith_metadata(operation="test_op")
        assert "metadata" in config
        assert "tags" in config
        assert config["metadata"]["operation"] == "test_op"

    def test_resolves_repo_from_env(self):
        with patch.dict(
            os.environ,
            {"GITHUB_REPOSITORY": "stranske/Workflows"},
            clear=True,
        ):
            config = build_langsmith_metadata(operation="verify")
        assert config["metadata"]["repo"] == "stranske/Workflows"

    def test_resolves_run_id_from_env(self):
        with patch.dict(os.environ, {"GITHUB_RUN_ID": "12345"}, clear=True):
            config = build_langsmith_metadata(operation="verify")
        assert config["metadata"]["run_id"] == "12345"

    def test_explicit_params_override_env(self):
        with patch.dict(
            os.environ,
            {"GITHUB_REPOSITORY": "env-repo", "GITHUB_RUN_ID": "env-run"},
            clear=True,
        ):
            config = build_langsmith_metadata(
                operation="verify",
                repo="explicit-repo",
                run_id="explicit-run",
            )
        assert config["metadata"]["repo"] == "explicit-repo"
        assert config["metadata"]["run_id"] == "explicit-run"

    def test_pr_number_sets_issue_or_pr(self):
        with patch.dict(os.environ, {}, clear=True):
            config = build_langsmith_metadata(operation="verify", pr_number=42)
        assert config["metadata"]["issue_or_pr_number"] == "42"
        assert config["metadata"]["pr_number"] == "42"

    def test_issue_number_sets_issue_or_pr(self):
        with patch.dict(os.environ, {}, clear=True):
            config = build_langsmith_metadata(operation="verify", issue_number=99)
        assert config["metadata"]["issue_or_pr_number"] == "99"
        assert config["metadata"]["issue_number"] == "99"

    def test_env_pr_number_fallback(self):
        with patch.dict(os.environ, {"PR_NUMBER": "77"}, clear=True):
            config = build_langsmith_metadata(operation="verify")
        assert config["metadata"]["issue_or_pr_number"] == "77"

    def test_unknown_fallback(self):
        with patch.dict(os.environ, {}, clear=True):
            config = build_langsmith_metadata(operation="verify")
        assert config["metadata"]["issue_or_pr_number"] == "unknown"

    def test_tags_contain_operation(self):
        with patch.dict(os.environ, {}, clear=True):
            config = build_langsmith_metadata(operation="analyze")
        tags = config["tags"]
        assert "operation:analyze" in tags
        assert "workflows-agents" in tags

    def test_langsmith_project_included_when_enabled(self):
        with patch.dict(os.environ, {"LANGSMITH_API_KEY": "ls-key"}, clear=True):
            _setup_langsmith_tracing()
            import tools.llm_provider as mod

            original = mod.LANGSMITH_ENABLED
            mod.LANGSMITH_ENABLED = True
            try:
                config = build_langsmith_metadata(operation="verify")
                assert "langsmith_project" in config["metadata"]
            finally:
                mod.LANGSMITH_ENABLED = original

    def test_langsmith_project_absent_when_disabled(self):
        import tools.llm_provider as mod

        original = mod.LANGSMITH_ENABLED
        mod.LANGSMITH_ENABLED = False
        try:
            with patch.dict(os.environ, {}, clear=True):
                config = build_langsmith_metadata(operation="verify")
            assert "langsmith_project" not in config["metadata"]
        finally:
            mod.LANGSMITH_ENABLED = original


class TestDeriveLangsmithTraceUrl:
    """Tests for derive_langsmith_trace_url."""

    def test_derives_url_from_trace_id(self):
        url = derive_langsmith_trace_url("abc123")
        assert url == f"{LANGSMITH_TRACE_URL_BASE}abc123"

    def test_returns_none_for_empty_trace_id(self):
        assert derive_langsmith_trace_url("") is None

    def test_returns_none_for_none_trace_id(self):
        assert derive_langsmith_trace_url(None) is None


class TestExtractTraceId:
    """Tests for extract_trace_id function."""

    def test_extracts_from_response_metadata_run_id(self):
        """Extract trace ID from response.response_metadata['run_id']."""
        import tools.llm_provider as mod

        original = mod.LANGSMITH_ENABLED
        mod.LANGSMITH_ENABLED = True
        try:

            class MockResponse:
                response_metadata = {"run_id": "trace-abc-123"}

            response = MockResponse()
            trace_id = extract_trace_id(response)
            assert trace_id == "trace-abc-123"
        finally:
            mod.LANGSMITH_ENABLED = original

    def test_extracts_from_response_id_fallback(self):
        """Extract trace ID from response.id when response_metadata unavailable."""
        import tools.llm_provider as mod

        original = mod.LANGSMITH_ENABLED
        mod.LANGSMITH_ENABLED = True
        try:

            class MockResponse:
                id = "trace-def-456"

            response = MockResponse()
            trace_id = extract_trace_id(response)
            assert trace_id == "trace-def-456"
        finally:
            mod.LANGSMITH_ENABLED = original

    def test_extracts_from_dict_id_fallback(self):
        """Extract trace ID from response.__dict__['id'] as final fallback."""
        import tools.llm_provider as mod

        original = mod.LANGSMITH_ENABLED
        mod.LANGSMITH_ENABLED = True
        try:

            class MockResponse:
                def __init__(self):
                    self.__dict__["id"] = "trace-ghi-789"

            response = MockResponse()
            trace_id = extract_trace_id(response)
            assert trace_id == "trace-ghi-789"
        finally:
            mod.LANGSMITH_ENABLED = original

    def test_returns_none_when_no_trace_available(self):
        """Return None when response has no trace ID."""
        import tools.llm_provider as mod

        original = mod.LANGSMITH_ENABLED
        mod.LANGSMITH_ENABLED = True
        try:

            class MockResponse:
                pass

            response = MockResponse()
            trace_id = extract_trace_id(response)
            assert trace_id is None
        finally:
            mod.LANGSMITH_ENABLED = original

    def test_returns_none_for_none_response(self):
        """Handle None response gracefully."""
        import tools.llm_provider as mod

        original = mod.LANGSMITH_ENABLED
        mod.LANGSMITH_ENABLED = True
        try:
            trace_id = extract_trace_id(None)
            assert trace_id is None
        finally:
            mod.LANGSMITH_ENABLED = original

    def test_returns_none_when_langsmith_disabled(self):
        """Return None when LANGSMITH_ENABLED is False."""
        import tools.llm_provider as mod

        original = mod.LANGSMITH_ENABLED
        mod.LANGSMITH_ENABLED = False
        try:

            class MockResponse:
                response_metadata = {"run_id": "trace-abc-123"}

            response = MockResponse()
            trace_id = extract_trace_id(response)
            assert trace_id is None
        finally:
            mod.LANGSMITH_ENABLED = original

    def test_prefers_response_metadata_over_id(self):
        """Prefer response_metadata.run_id over response.id."""
        import tools.llm_provider as mod

        original = mod.LANGSMITH_ENABLED
        mod.LANGSMITH_ENABLED = True
        try:

            class MockResponse:
                response_metadata = {"run_id": "trace-metadata"}
                id = "trace-id-attr"

            response = MockResponse()
            trace_id = extract_trace_id(response)
            assert trace_id == "trace-metadata"
        finally:
            mod.LANGSMITH_ENABLED = original

    def test_handles_empty_response_metadata(self):
        """Handle empty response_metadata dict."""
        import tools.llm_provider as mod

        original = mod.LANGSMITH_ENABLED
        mod.LANGSMITH_ENABLED = True
        try:

            class MockResponse:
                response_metadata = {}
                id = "trace-fallback"

            response = MockResponse()
            trace_id = extract_trace_id(response)
            assert trace_id == "trace-fallback"
        finally:
            mod.LANGSMITH_ENABLED = original

    def test_converts_non_string_id_to_string(self):
        """Convert non-string trace IDs to strings."""
        import tools.llm_provider as mod

        original = mod.LANGSMITH_ENABLED
        mod.LANGSMITH_ENABLED = True
        try:

            class MockResponse:
                id = 12345

            response = MockResponse()
            trace_id = extract_trace_id(response)
            assert trace_id == "12345"
            assert isinstance(trace_id, str)
        finally:
            mod.LANGSMITH_ENABLED = original


class TestLLMProviderInterface:
    """Test LLMProvider interface expectations."""

    def test_llm_provider_abstract_contract_requires_all_three_members(self):
        """LLMProvider enforces name, is_available, and analyze_completion as abstract members.

        Note on coverage: the ``pass`` bodies of ``@abstractmethod`` stubs
        (``tools/llm_provider.py:269,274,296``) are non-executable subclass contracts rather
        than runtime behavior; this test pins the enforceable ABC contract instead.
        """
        assert LLMProvider.__abstractmethods__ == frozenset(
            {"name", "is_available", "analyze_completion"}
        )

        with pytest.raises(TypeError, match="abstract"):
            LLMProvider()  # type: ignore[abstract]

        class MissingName(LLMProvider):
            def is_available(self) -> bool:
                return True

            def analyze_completion(
                self,
                session_output: str,
                tasks: list[str],
                context: str | None = None,
                quality_context: SessionQualityContext | None = None,
            ) -> CompletionAnalysis:
                raise NotImplementedError

        class MissingIsAvailable(LLMProvider):
            @property
            def name(self) -> str:
                return "missing-available"

            def analyze_completion(
                self,
                session_output: str,
                tasks: list[str],
                context: str | None = None,
                quality_context: SessionQualityContext | None = None,
            ) -> CompletionAnalysis:
                raise NotImplementedError

        class MissingAnalyzeCompletion(LLMProvider):
            @property
            def name(self) -> str:
                return "missing-analyze"

            def is_available(self) -> bool:
                return True

        with pytest.raises(TypeError, match="name"):
            MissingName()  # type: ignore[abstract]
        with pytest.raises(TypeError, match="is_available"):
            MissingIsAvailable()  # type: ignore[abstract]
        with pytest.raises(TypeError, match="analyze_completion"):
            MissingAnalyzeCompletion()  # type: ignore[abstract]

    def test_analyze_completion_signature_includes_quality_context_default_none(self):
        """Interface defines optional quality_context with default None."""
        signature = inspect.signature(LLMProvider.analyze_completion)
        assert "quality_context" in signature.parameters
        assert signature.parameters["quality_context"].default is None

    def test_supports_quality_context_with_kwargs(self):
        """supports_quality_context returns True for providers accepting **kwargs."""

        class KwargsProvider(LLMProvider):
            @property
            def name(self) -> str:
                return "kwargs-provider"

            def is_available(self) -> bool:
                return True

            def analyze_completion(
                self,
                session_output: str,
                tasks: list[str],
                context: str | None = None,
                **_kwargs: object,
            ) -> CompletionAnalysis:
                _ = session_output
                _ = tasks
                _ = context
                return CompletionAnalysis(
                    completed_tasks=[],
                    in_progress_tasks=[],
                    blocked_tasks=[],
                    confidence=0.5,
                    reasoning="kwargs",
                    provider_used=self.name,
                )

        provider = KwargsProvider()
        assert supports_quality_context(provider) is True

    def test_supports_quality_context_raising_helper_without_param_is_false(self):
        """A raising helper must reach signature detection, not count as True."""

        class RaisingNoParamProvider(LLMProvider):
            @property
            def name(self) -> str:
                return "raising-no-param"

            def is_available(self) -> bool:
                return True

            def supports_quality_context(self) -> bool:
                raise RuntimeError("boom")

            def analyze_completion(
                self,
                session_output: str,
                tasks: list[str],
                context: str | None = None,
            ) -> CompletionAnalysis:
                raise NotImplementedError

        assert supports_quality_context(RaisingNoParamProvider()) is False

    def test_supports_quality_context_falls_back_on_supports_error(self):
        """supports_quality_context falls back to signature when helper errors."""

        class ErroringSupportProvider(LLMProvider):
            @property
            def name(self) -> str:
                return "erroring-support"

            def is_available(self) -> bool:
                return True

            def supports_quality_context(self) -> bool:
                raise RuntimeError("boom")

            def analyze_completion(
                self,
                session_output: str,
                tasks: list[str],
                context: str | None = None,
                quality_context: SessionQualityContext | None = None,
            ) -> CompletionAnalysis:
                _ = session_output
                _ = tasks
                _ = context
                _ = quality_context
                return CompletionAnalysis(
                    completed_tasks=[],
                    in_progress_tasks=[],
                    blocked_tasks=[],
                    confidence=0.5,
                    reasoning="erroring support",
                    provider_used=self.name,
                )

        provider = ErroringSupportProvider()
        assert supports_quality_context(provider) is True


class TestProviderLegacyBehavior:
    """Integration checks for calling providers without quality_context."""

    def test_github_models_analyze_completion_without_quality_context(self):
        """GitHub Models provider works with default quality_context=None."""
        provider = GitHubModelsProvider()
        mock_client = MagicMock()
        mock_client.invoke.return_value = MagicMock(content="""
{
    "completed": ["task1"],
    "in_progress": [],
    "blocked": [],
    "confidence": 0.9,
    "reasoning": "Legacy call."
}
""")

        with patch.object(provider, "_get_client", return_value=mock_client):
            result = provider.analyze_completion("output", ["task1"])

        assert result.provider_used == "github-models"
        assert result.confidence == 0.9

    def test_openai_analyze_completion_without_quality_context(self):
        """OpenAI provider works with default quality_context=None."""
        provider = OpenAIProvider()
        mock_client = MagicMock()
        mock_client.invoke.return_value = MagicMock(content="""
{
    "completed": ["task1"],
    "in_progress": [],
    "blocked": [],
    "confidence": 0.85,
    "reasoning": "Legacy call."
}
""")

        with patch.object(provider, "_get_client", return_value=mock_client):
            result = provider.analyze_completion("output", ["task1"])

        assert result.provider_used == "openai"
        assert result.confidence == 0.85

    def test_anthropic_analyze_completion_without_quality_context(self):
        """Anthropic provider works with default quality_context=None."""
        provider = AnthropicProvider()
        mock_client = MagicMock()
        mock_client.invoke.return_value = MagicMock(content="""
{
    "completed": ["task1"],
    "in_progress": [],
    "blocked": [],
    "confidence": 0.88,
    "reasoning": "Legacy call."
}
""")

        with patch.object(provider, "_get_client", return_value=mock_client):
            result = provider.analyze_completion("output", ["task1"])

        assert result.provider_used == "anthropic"
        assert result.confidence == 0.88

    def test_regex_fallback_analyze_completion_without_quality_context(self):
        """Regex fallback works with default quality_context=None."""
        provider = RegexFallbackProvider()
        result = provider.analyze_completion(
            "Completed task1 successfully.",
            ["task1"],
        )

        assert result.provider_used == "regex-fallback"
        assert result.completed_tasks == ["task1"]


class TestProviderSharedClientResolution:
    """Provider-specific clients should still use the shared model resolver."""

    def test_openai_provider_reports_configured_client_model(self):
        provider = OpenAIProvider()
        mock_client = MagicMock()
        mock_client.invoke.return_value = MagicMock(content="""
{
    "completed": ["task1"],
    "in_progress": [],
    "blocked": [],
    "confidence": 0.85,
    "reasoning": "Configured call."
}
""")
        resolved = SimpleNamespace(client=mock_client, model="gpt-configured")

        with (
            patch(
                "tools.llm_registry.configured_model_for_provider",
                return_value="gpt-configured",
            ) as mock_configured,
            patch("tools.langchain_client.build_chat_client", return_value=resolved) as mock_build,
        ):
            result = provider.analyze_completion("output", ["task1"])

        mock_configured.assert_called_with("openai", fallback="")
        mock_build.assert_called_once_with(provider="openai", model="gpt-configured")
        assert result.model_name == "gpt-configured"

    def test_openai_provider_preserves_blocked_model_signal(self):
        provider = OpenAIProvider()

        with (
            patch("tools.llm_registry.configured_model_for_provider", return_value=""),
            patch("tools.langchain_client.build_chat_client") as mock_build,
            pytest.raises(RuntimeError, match="LangChain OpenAI not available"),
        ):
            provider.analyze_completion("output", ["task1"])

        mock_build.assert_not_called()

    def test_anthropic_provider_reports_configured_client_model(self):
        provider = AnthropicProvider()
        mock_client = MagicMock()
        mock_client.invoke.return_value = MagicMock(content="""
{
    "completed": ["task1"],
    "in_progress": [],
    "blocked": [],
    "confidence": 0.88,
    "reasoning": "Configured call."
}
""")
        resolved = SimpleNamespace(client=mock_client, model="claude-configured")

        with (
            patch(
                "tools.llm_registry.configured_model_for_provider",
                return_value="claude-configured",
            ) as mock_configured,
            patch("tools.langchain_client.build_chat_client", return_value=resolved) as mock_build,
        ):
            result = provider.analyze_completion("output", ["task1"])

        mock_configured.assert_called_with("anthropic", fallback="")
        mock_build.assert_called_once_with(provider="anthropic", model="claude-configured")
        assert result.model_name == "claude-configured"

    def test_anthropic_provider_preserves_blocked_model_signal(self):
        provider = AnthropicProvider()

        with (
            patch("tools.llm_registry.configured_model_for_provider", return_value=""),
            patch("tools.langchain_client.build_chat_client") as mock_build,
            pytest.raises(RuntimeError, match="LangChain Anthropic not available"),
        ):
            provider.analyze_completion("output", ["task1"])

        mock_build.assert_not_called()


class TestRegexFallbackProvider:
    """Test regex-based analysis."""

    def test_detects_completion_keywords(self):
        """Regex detects completion keywords."""
        provider = RegexFallbackProvider()
        tasks = ["Fix the calculator tests"]
        output = "I have completed fixing the calculator tests. They all pass now."

        result = provider.analyze_completion(output, tasks)
        assert len(result.completed_tasks) == 1
        assert result.provider_used == "regex-fallback"
        assert result.confidence < 0.5  # Low confidence for regex

    def test_detects_progress_keywords(self):
        """Regex detects progress keywords."""
        provider = RegexFallbackProvider()
        tasks = ["Update documentation"]
        output = "I'm working on updating the documentation now."

        result = provider.analyze_completion(output, tasks)
        assert len(result.in_progress_tasks) == 1

    def test_detects_blocker_keywords(self):
        """Regex detects blocker keywords."""
        provider = RegexFallbackProvider()
        tasks = ["Deploy to production"]
        output = "I'm blocked on the deploy - there's an error with credentials."

        result = provider.analyze_completion(output, tasks)
        assert len(result.blocked_tasks) == 1

    def test_no_false_positives_without_keywords(self):
        """No detection without relevant keywords."""
        provider = RegexFallbackProvider()
        tasks = ["Implement feature X"]
        output = "Looking at the codebase structure."

        result = provider.analyze_completion(output, tasks)
        assert len(result.completed_tasks) == 0
        assert len(result.in_progress_tasks) == 0
        assert len(result.blocked_tasks) == 0


class TestFallbackChainProvider:
    """Test fallback chain behavior."""

    def test_uses_first_available_provider(self):
        """Chain uses first available provider."""
        mock_provider1 = MagicMock()
        mock_provider1.name = "mock1"
        mock_provider1.is_available.return_value = False

        mock_provider2 = MagicMock()
        mock_provider2.name = "mock2"
        mock_provider2.is_available.return_value = True
        mock_provider2.analyze_completion.return_value = CompletionAnalysis(
            completed_tasks=["task1"],
            in_progress_tasks=[],
            blocked_tasks=[],
            confidence=0.9,
            reasoning="test",
            provider_used="mock2",
        )

        chain = FallbackChainProvider([mock_provider1, mock_provider2])
        result = chain.analyze_completion("output", ["task1"])

        mock_provider1.analyze_completion.assert_not_called()
        mock_provider2.analyze_completion.assert_called()
        assert result.provider_used == "mock2"

    def test_passes_quality_context(self):
        """Chain forwards quality context to providers."""
        mock_provider = MagicMock()
        mock_provider.name = "mock"
        mock_provider.is_available.return_value = True
        mock_provider.analyze_completion.return_value = CompletionAnalysis(
            completed_tasks=[],
            in_progress_tasks=[],
            blocked_tasks=[],
            confidence=0.5,
            reasoning="ok",
            provider_used="mock",
        )

        quality_context = SessionQualityContext(
            has_agent_messages=True,
            has_work_evidence=True,
            file_change_count=1,
            successful_command_count=0,
            estimated_effort_score=10,
            data_quality="low",
            analysis_text_length=120,
        )

        chain = FallbackChainProvider([mock_provider])
        chain.analyze_completion(
            "output",
            ["task1"],
            context="ctx",
            quality_context=quality_context,
        )

        mock_provider.analyze_completion.assert_called_with(
            session_output="output",
            tasks=["task1"],
            context="ctx",
            quality_context=quality_context,
        )

    def test_reaches_target_provider_with_quality_context(self):
        """Chain reaches the active provider and forwards quality context."""

        class RecordingProvider(LLMProvider):
            def __init__(self, name: str, available: bool) -> None:
                self._name = name
                self._available = available
                self.received_quality_context: SessionQualityContext | None = None
                self.called = False

            @property
            def name(self) -> str:
                return self._name

            def is_available(self) -> bool:
                return self._available

            def analyze_completion(
                self,
                session_output: str,
                tasks: list[str],
                context: str | None = None,
                quality_context: SessionQualityContext | None = None,
            ) -> CompletionAnalysis:
                self.called = True
                self.received_quality_context = quality_context
                return CompletionAnalysis(
                    completed_tasks=[],
                    in_progress_tasks=[],
                    blocked_tasks=[],
                    confidence=0.4,
                    reasoning="recorded",
                    provider_used=self.name,
                )

        quality_context = SessionQualityContext(
            has_agent_messages=True,
            has_work_evidence=True,
            file_change_count=1,
            successful_command_count=0,
            estimated_effort_score=5,
            data_quality="low",
            analysis_text_length=120,
        )

        unavailable = RecordingProvider("unavailable", False)
        target = RecordingProvider("target", True)
        chain = FallbackChainProvider([unavailable, target])

        result = chain.analyze_completion(
            "output",
            ["task1"],
            context="ctx",
            quality_context=quality_context,
        )

        assert unavailable.called is False
        assert target.called is True
        assert target.received_quality_context is quality_context
        assert result.provider_used == "target"

    def test_passes_quality_context_to_kwargs_provider(self):
        """Chain forwards quality context to providers accepting **kwargs."""

        class KwargsProvider(LLMProvider):
            def __init__(self) -> None:
                self.received_quality_context: SessionQualityContext | None = None

            @property
            def name(self) -> str:
                return "kwargs-provider"

            def is_available(self) -> bool:
                return True

            def analyze_completion(
                self,
                session_output: str,
                tasks: list[str],
                context: str | None = None,
                **kwargs: object,
            ) -> CompletionAnalysis:
                _ = session_output
                _ = tasks
                _ = context
                self.received_quality_context = kwargs.get("quality_context")
                return CompletionAnalysis(
                    completed_tasks=[],
                    in_progress_tasks=[],
                    blocked_tasks=[],
                    confidence=0.5,
                    reasoning="kwargs",
                    provider_used=self.name,
                )

        quality_context = SessionQualityContext(
            has_agent_messages=True,
            has_work_evidence=True,
            file_change_count=2,
            successful_command_count=1,
            estimated_effort_score=7,
            data_quality="low",
            analysis_text_length=120,
        )

        provider = KwargsProvider()
        chain = FallbackChainProvider([provider])
        chain.analyze_completion(
            "output",
            ["task1"],
            context="ctx",
            quality_context=quality_context,
        )

        assert provider.received_quality_context is quality_context

    def test_quality_context_capable_providers_list(self):
        """Chain reports providers that support quality_context."""

        class LegacyProvider(LLMProvider):
            @property
            def name(self) -> str:
                return "legacy"

            def is_available(self) -> bool:
                return True

            def analyze_completion(
                self,
                session_output: str,
                tasks: list[str],
                context: str | None = None,
            ) -> CompletionAnalysis:
                _ = session_output
                _ = tasks
                _ = context
                return CompletionAnalysis(
                    completed_tasks=[],
                    in_progress_tasks=[],
                    blocked_tasks=[],
                    confidence=0.0,
                    reasoning="legacy",
                    provider_used=self.name,
                )

        chain = FallbackChainProvider(
            [LegacyProvider(), RegexFallbackProvider(), GitHubModelsProvider()]
        )

        assert chain.quality_context_capable_providers() == ["github-models"]

    def test_passes_quality_context_for_attribute_support_provider(self):
        """Chain forwards quality context when provider uses attribute flag."""

        class AttrSupportProvider(LLMProvider):
            supports_quality_context = True

            def __init__(self) -> None:
                self.received_quality_context: SessionQualityContext | None = None

            @property
            def name(self) -> str:
                return "attr-support"

            def is_available(self) -> bool:
                return True

            def analyze_completion(
                self,
                session_output: str,
                tasks: list[str],
                context: str | None = None,
                quality_context: SessionQualityContext | None = None,
            ) -> CompletionAnalysis:
                self.received_quality_context = quality_context
                return CompletionAnalysis(
                    completed_tasks=[],
                    in_progress_tasks=[],
                    blocked_tasks=[],
                    confidence=0.5,
                    reasoning="attr",
                    provider_used=self.name,
                )

        quality_context = SessionQualityContext(
            has_agent_messages=True,
            has_work_evidence=True,
            file_change_count=1,
            successful_command_count=0,
            estimated_effort_score=3,
            data_quality="low",
            analysis_text_length=120,
        )

        provider = AttrSupportProvider()
        chain = FallbackChainProvider([provider])
        chain.analyze_completion(
            "output",
            ["task1"],
            context="ctx",
            quality_context=quality_context,
        )

        assert provider.received_quality_context is quality_context

    def test_skips_quality_context_for_legacy_provider(self):
        """Chain avoids passing quality context to legacy providers."""

        class LegacyProvider(LLMProvider):
            @property
            def name(self) -> str:
                return "legacy"

            def is_available(self) -> bool:
                return True

            def analyze_completion(
                self,
                session_output: str,
                tasks: list[str],
                context: str | None = None,
            ) -> CompletionAnalysis:
                return CompletionAnalysis(
                    completed_tasks=["task1"],
                    in_progress_tasks=[],
                    blocked_tasks=[],
                    confidence=0.6,
                    reasoning="legacy",
                    provider_used=self.name,
                )

        quality_context = SessionQualityContext(
            has_agent_messages=True,
            has_work_evidence=True,
            file_change_count=2,
            successful_command_count=1,
            estimated_effort_score=12,
            data_quality="medium",
            analysis_text_length=150,
        )

        chain = FallbackChainProvider([LegacyProvider()])
        result = chain.analyze_completion(
            "output",
            ["task1"],
            context="ctx",
            quality_context=quality_context,
        )

        assert result.completed_tasks == ["task1"]

    def test_retries_without_quality_context_on_type_error(self):
        """Chain retries without quality_context when provider rejects it."""
        mock_provider = MagicMock()
        mock_provider.name = "misleading"
        mock_provider.is_available.return_value = True
        mock_provider.supports_quality_context = True
        mock_provider.analyze_completion.side_effect = [
            TypeError("analyze_completion() got an unexpected keyword argument 'quality_context'"),
            CompletionAnalysis(
                completed_tasks=["task1"],
                in_progress_tasks=[],
                blocked_tasks=[],
                confidence=0.6,
                reasoning="retry",
                provider_used="misleading",
            ),
        ]

        quality_context = SessionQualityContext(
            has_agent_messages=True,
            has_work_evidence=False,
            file_change_count=0,
            successful_command_count=0,
            estimated_effort_score=1,
            data_quality="low",
            analysis_text_length=90,
        )

        chain = FallbackChainProvider([mock_provider])
        result = chain.analyze_completion(
            "output",
            ["task1"],
            context="ctx",
            quality_context=quality_context,
        )

        assert result.provider_used == "misleading"
        assert len(mock_provider.analyze_completion.call_args_list) == 2
        first_call = mock_provider.analyze_completion.call_args_list[0]
        assert "quality_context" in first_call.kwargs
        second_call = mock_provider.analyze_completion.call_args_list[1]
        assert "quality_context" not in second_call.kwargs

    def test_retries_without_quality_context_on_multiple_values_type_error(self):
        """Chain retries when provider errors on duplicated quality_context values."""
        mock_provider = MagicMock()
        mock_provider.name = "misleading"
        mock_provider.is_available.return_value = True
        mock_provider.supports_quality_context = True
        mock_provider.analyze_completion.side_effect = [
            TypeError("analyze_completion() got multiple values for argument 'quality_context'"),
            CompletionAnalysis(
                completed_tasks=["task1"],
                in_progress_tasks=[],
                blocked_tasks=[],
                confidence=0.6,
                reasoning="retry",
                provider_used="misleading",
            ),
        ]

        quality_context = SessionQualityContext(
            has_agent_messages=True,
            has_work_evidence=False,
            file_change_count=0,
            successful_command_count=0,
            estimated_effort_score=1,
            data_quality="low",
            analysis_text_length=90,
        )

        chain = FallbackChainProvider([mock_provider])
        result = chain.analyze_completion(
            "output",
            ["task1"],
            context="ctx",
            quality_context=quality_context,
        )

        assert result.provider_used == "misleading"
        assert len(mock_provider.analyze_completion.call_args_list) == 2
        first_call = mock_provider.analyze_completion.call_args_list[0]
        assert "quality_context" in first_call.kwargs
        second_call = mock_provider.analyze_completion.call_args_list[1]
        assert "quality_context" not in second_call.kwargs

    def test_regex_fallback_accepts_context_kwargs(self):
        """Regex fallback handles context keyword via fallback chain."""
        chain = FallbackChainProvider([RegexFallbackProvider()])

        quality_context = SessionQualityContext(
            has_agent_messages=False,
            has_work_evidence=False,
            file_change_count=0,
            successful_command_count=0,
            estimated_effort_score=0,
            data_quality="minimal",
            analysis_text_length=80,
        )

        result = chain.analyze_completion(
            "No task updates yet.",
            ["task1"],
            context="ctx",
            quality_context=quality_context,
        )

        assert result.provider_used == "regex-fallback"

    def test_prefers_quality_context_provider(self):
        """Chain prefers providers that support quality_context when available."""

        class LegacyProvider(LLMProvider):
            @property
            def name(self) -> str:
                return "legacy"

            def is_available(self) -> bool:
                return True

            def analyze_completion(
                self,
                session_output: str,
                tasks: list[str],
                context: str | None = None,
            ) -> CompletionAnalysis:
                return CompletionAnalysis(
                    completed_tasks=["legacy"],
                    in_progress_tasks=[],
                    blocked_tasks=[],
                    confidence=0.6,
                    reasoning="legacy",
                    provider_used=self.name,
                )

        class QualityAwareProvider(LLMProvider):
            @property
            def name(self) -> str:
                return "quality-aware"

            def is_available(self) -> bool:
                return True

            def analyze_completion(
                self,
                session_output: str,
                tasks: list[str],
                context: str | None = None,
                quality_context: SessionQualityContext | None = None,
            ) -> CompletionAnalysis:
                return CompletionAnalysis(
                    completed_tasks=["quality-aware"],
                    in_progress_tasks=[],
                    blocked_tasks=[],
                    confidence=0.7,
                    reasoning="quality-aware",
                    provider_used=self.name,
                )

        quality_context = SessionQualityContext(
            has_agent_messages=True,
            has_work_evidence=True,
            file_change_count=1,
            successful_command_count=1,
            estimated_effort_score=10,
            data_quality="medium",
            analysis_text_length=250,
        )

        chain = FallbackChainProvider([LegacyProvider(), QualityAwareProvider()])
        result = chain.analyze_completion(
            "output",
            ["task1"],
            quality_context=quality_context,
        )

        assert result.provider_used == "quality-aware"

    def test_prefers_quality_context_provider_and_passes_context(self):
        """Preferred provider receives quality_context when available."""

        class LegacyProvider(LLMProvider):
            @property
            def name(self) -> str:
                return "legacy"

            def is_available(self) -> bool:
                return True

            def analyze_completion(
                self,
                session_output: str,
                tasks: list[str],
                context: str | None = None,
            ) -> CompletionAnalysis:
                return CompletionAnalysis(
                    completed_tasks=["legacy"],
                    in_progress_tasks=[],
                    blocked_tasks=[],
                    confidence=0.6,
                    reasoning="legacy",
                    provider_used=self.name,
                )

        class QualityAwareProvider(LLMProvider):
            def __init__(self) -> None:
                self.received_quality_context: SessionQualityContext | None = None

            @property
            def name(self) -> str:
                return "quality-aware"

            def is_available(self) -> bool:
                return True

            def analyze_completion(
                self,
                session_output: str,
                tasks: list[str],
                context: str | None = None,
                quality_context: SessionQualityContext | None = None,
            ) -> CompletionAnalysis:
                self.received_quality_context = quality_context
                return CompletionAnalysis(
                    completed_tasks=["quality-aware"],
                    in_progress_tasks=[],
                    blocked_tasks=[],
                    confidence=0.7,
                    reasoning="quality-aware",
                    provider_used=self.name,
                )

        quality_context = SessionQualityContext(
            has_agent_messages=True,
            has_work_evidence=True,
            file_change_count=1,
            successful_command_count=1,
            estimated_effort_score=10,
            data_quality="medium",
            analysis_text_length=250,
        )

        quality_provider = QualityAwareProvider()
        chain = FallbackChainProvider([LegacyProvider(), quality_provider])
        result = chain.analyze_completion(
            "output",
            ["task1"],
            quality_context=quality_context,
        )

        assert result.provider_used == "quality-aware"
        assert quality_provider.received_quality_context is quality_context

    def test_quality_context_reaches_selected_provider(self):
        """Chain forwards quality_context to the active quality-aware provider."""

        class LegacyProvider(LLMProvider):
            @property
            def name(self) -> str:
                return "legacy"

            def is_available(self) -> bool:
                return True

            def analyze_completion(
                self,
                session_output: str,
                tasks: list[str],
                context: str | None = None,
            ) -> CompletionAnalysis:
                return CompletionAnalysis(
                    completed_tasks=["legacy"],
                    in_progress_tasks=[],
                    blocked_tasks=[],
                    confidence=0.6,
                    reasoning="legacy",
                    provider_used=self.name,
                )

        class QualityAwareProvider(LLMProvider):
            def __init__(self) -> None:
                self.received_quality_context: SessionQualityContext | None = None

            @property
            def name(self) -> str:
                return "quality-aware"

            def is_available(self) -> bool:
                return True

            def analyze_completion(
                self,
                session_output: str,
                tasks: list[str],
                context: str | None = None,
                quality_context: SessionQualityContext | None = None,
            ) -> CompletionAnalysis:
                self.received_quality_context = quality_context
                return CompletionAnalysis(
                    completed_tasks=["quality-aware"],
                    in_progress_tasks=[],
                    blocked_tasks=[],
                    confidence=0.7,
                    reasoning="quality-aware",
                    provider_used=self.name,
                )

        quality_context = SessionQualityContext(
            has_agent_messages=True,
            has_work_evidence=True,
            file_change_count=2,
            successful_command_count=1,
            estimated_effort_score=12,
            data_quality="high",
            analysis_text_length=300,
        )

        quality_provider = QualityAwareProvider()
        chain = FallbackChainProvider([LegacyProvider(), quality_provider])

        result = chain.analyze_completion(
            "output",
            ["task1"],
            quality_context=quality_context,
        )

        assert result.provider_used == "quality-aware"
        assert quality_provider.received_quality_context is quality_context

    def test_quality_context_reaches_available_quality_provider(self):
        """Chain forwards quality_context to the available quality-aware provider."""

        class UnavailableProvider(LLMProvider):
            supports_quality_context = True

            @property
            def name(self) -> str:
                return "unavailable"

            def is_available(self) -> bool:
                return False

            def analyze_completion(
                self,
                session_output: str,
                tasks: list[str],
                context: str | None = None,
                quality_context: SessionQualityContext | None = None,
            ) -> CompletionAnalysis:
                raise AssertionError("Unavailable provider should not be called")

        class QualityAwareProvider(LLMProvider):
            def __init__(self) -> None:
                self.received_quality_context: SessionQualityContext | None = None

            @property
            def name(self) -> str:
                return "quality-aware"

            def is_available(self) -> bool:
                return True

            def analyze_completion(
                self,
                session_output: str,
                tasks: list[str],
                context: str | None = None,
                quality_context: SessionQualityContext | None = None,
            ) -> CompletionAnalysis:
                self.received_quality_context = quality_context
                return CompletionAnalysis(
                    completed_tasks=["quality-aware"],
                    in_progress_tasks=[],
                    blocked_tasks=[],
                    confidence=0.7,
                    reasoning="quality-aware",
                    provider_used=self.name,
                )

        quality_context = SessionQualityContext(
            has_agent_messages=True,
            has_work_evidence=True,
            file_change_count=2,
            successful_command_count=1,
            estimated_effort_score=12,
            data_quality="high",
            analysis_text_length=300,
        )

        quality_provider = QualityAwareProvider()
        chain = FallbackChainProvider([UnavailableProvider(), quality_provider])

        result = chain.analyze_completion(
            "output",
            ["task1"],
            quality_context=quality_context,
        )

        assert result.provider_used == "quality-aware"
        assert quality_provider.received_quality_context is quality_context

    def test_supports_quality_context_reflects_children(self):
        """Chain reports quality context support only when a child supports it."""

        class LegacyProvider(LLMProvider):
            @property
            def name(self) -> str:
                return "legacy"

            def is_available(self) -> bool:
                return True

            def analyze_completion(
                self,
                session_output: str,
                tasks: list[str],
                context: str | None = None,
            ) -> CompletionAnalysis:
                return CompletionAnalysis(
                    completed_tasks=[],
                    in_progress_tasks=[],
                    blocked_tasks=[],
                    confidence=0.4,
                    reasoning="legacy",
                    provider_used=self.name,
                )

        class QualityAwareProvider(LLMProvider):
            @property
            def name(self) -> str:
                return "quality-aware"

            def is_available(self) -> bool:
                return True

            def analyze_completion(
                self,
                session_output: str,
                tasks: list[str],
                context: str | None = None,
                quality_context: SessionQualityContext | None = None,
            ) -> CompletionAnalysis:
                _ = quality_context
                return CompletionAnalysis(
                    completed_tasks=[],
                    in_progress_tasks=[],
                    blocked_tasks=[],
                    confidence=0.5,
                    reasoning="quality-aware",
                    provider_used=self.name,
                )

        legacy_chain = FallbackChainProvider([LegacyProvider()])
        assert legacy_chain.supports_quality_context() is False

        quality_chain = FallbackChainProvider([LegacyProvider(), QualityAwareProvider()])
        assert quality_chain.supports_quality_context() is True

    def test_falls_back_on_error(self):
        """Chain falls back when provider raises error."""
        mock_provider1 = MagicMock()
        mock_provider1.name = "mock1"
        mock_provider1.is_available.return_value = True
        mock_provider1.analyze_completion.side_effect = RuntimeError("API error")

        mock_provider2 = MagicMock()
        mock_provider2.name = "mock2"
        mock_provider2.is_available.return_value = True
        mock_provider2.analyze_completion.return_value = CompletionAnalysis(
            completed_tasks=[],
            in_progress_tasks=[],
            blocked_tasks=[],
            confidence=0.5,
            reasoning="fallback",
            provider_used="mock2",
        )

        chain = FallbackChainProvider([mock_provider1, mock_provider2])
        result = chain.analyze_completion("output", ["task1"])

        assert result.provider_used == "mock2"

    def test_raises_when_all_fail(self):
        """Chain raises error when all providers fail."""
        mock_provider = MagicMock()
        mock_provider.name = "mock"
        mock_provider.is_available.return_value = True
        mock_provider.analyze_completion.side_effect = RuntimeError("Failed")

        chain = FallbackChainProvider([mock_provider])

        with pytest.raises(RuntimeError, match="All providers failed"):
            chain.analyze_completion("output", ["task1"])

    def test_confidence_capped_for_short_analysis_text(self):
        """Confidence is capped when quality context flags short analysis text."""

        class QualityAwareProvider(GitHubModelsProvider):
            @property
            def name(self) -> str:
                return "quality-aware"

            def is_available(self) -> bool:
                return True

            def analyze_completion(
                self,
                session_output: str,
                tasks: list[str],
                context: str | None = None,
                quality_context: SessionQualityContext | None = None,
            ) -> CompletionAnalysis:
                response = """
{
    "completed": ["task1"],
    "in_progress": [],
    "blocked": [],
    "confidence": 0.9,
    "reasoning": "Short analysis."
}
"""
                parsed = self._parse_response(
                    response,
                    tasks,
                    quality_context=quality_context,
                )
                return CompletionAnalysis(
                    completed_tasks=parsed.completed_tasks,
                    in_progress_tasks=parsed.in_progress_tasks,
                    blocked_tasks=parsed.blocked_tasks,
                    confidence=parsed.confidence,
                    reasoning=parsed.reasoning,
                    provider_used=self.name,
                    raw_confidence=parsed.raw_confidence,
                    confidence_adjusted=parsed.confidence_adjusted,
                    quality_warnings=parsed.quality_warnings,
                )

        quality_context = SessionQualityContext(
            has_agent_messages=False,
            has_work_evidence=True,
            file_change_count=1,
            successful_command_count=0,
            estimated_effort_score=5,
            data_quality="high",
            analysis_text_length=50,
        )

        chain = FallbackChainProvider([QualityAwareProvider()])
        result = chain.analyze_completion(
            "output",
            ["task1"],
            quality_context=quality_context,
        )

        assert result.confidence <= 0.4
        assert result.confidence_adjusted is True
        assert any("suspiciously short" in warning for warning in result.quality_warnings)

    def test_confidence_capped_for_very_short_analysis_text_with_evidence(self):
        """Confidence is capped when analysis text is <50 chars with work evidence."""

        class QualityAwareProvider(GitHubModelsProvider):
            @property
            def name(self) -> str:
                return "quality-aware"

            def is_available(self) -> bool:
                return True

            def analyze_completion(
                self,
                session_output: str,
                tasks: list[str],
                context: str | None = None,
                quality_context: SessionQualityContext | None = None,
            ) -> CompletionAnalysis:
                response = """
{
    "completed": ["task1"],
    "in_progress": [],
    "blocked": [],
    "confidence": 0.9,
    "reasoning": "Short analysis."
}
"""
                parsed = self._parse_response(
                    response,
                    tasks,
                    quality_context=quality_context,
                )
                return CompletionAnalysis(
                    completed_tasks=parsed.completed_tasks,
                    in_progress_tasks=parsed.in_progress_tasks,
                    blocked_tasks=parsed.blocked_tasks,
                    confidence=parsed.confidence,
                    reasoning=parsed.reasoning,
                    provider_used=self.name,
                    raw_confidence=parsed.raw_confidence,
                    confidence_adjusted=parsed.confidence_adjusted,
                    quality_warnings=parsed.quality_warnings,
                )

        quality_context = SessionQualityContext(
            has_agent_messages=False,
            has_work_evidence=True,
            file_change_count=2,
            successful_command_count=1,
            estimated_effort_score=6,
            data_quality="high",
            analysis_text_length=49,
        )

        chain = FallbackChainProvider([QualityAwareProvider()])
        result = chain.analyze_completion(
            "output",
            ["task1"],
            quality_context=quality_context,
        )

        assert result.confidence <= 0.4
        assert result.confidence_adjusted is True

    def test_confidence_capped_for_sub_50_analysis_text_with_work_evidence(self):
        """Regression: sub-50 analysis text with work evidence never exceeds cap."""

        class QualityAwareProvider(GitHubModelsProvider):
            @property
            def name(self) -> str:
                return "quality-aware"

            def is_available(self) -> bool:
                return True

            def analyze_completion(
                self,
                session_output: str,
                tasks: list[str],
                context: str | None = None,
                quality_context: SessionQualityContext | None = None,
            ) -> CompletionAnalysis:
                response = """
{
    "completed": ["task1"],
    "in_progress": [],
    "blocked": [],
    "confidence": 0.95,
    "reasoning": "Short analysis."
}
"""
                parsed = self._parse_response(
                    response,
                    tasks,
                    quality_context=quality_context,
                )
                return CompletionAnalysis(
                    completed_tasks=parsed.completed_tasks,
                    in_progress_tasks=parsed.in_progress_tasks,
                    blocked_tasks=parsed.blocked_tasks,
                    confidence=parsed.confidence,
                    reasoning=parsed.reasoning,
                    provider_used=self.name,
                    raw_confidence=parsed.raw_confidence,
                    confidence_adjusted=parsed.confidence_adjusted,
                    quality_warnings=parsed.quality_warnings,
                )

        quality_context = SessionQualityContext(
            has_agent_messages=False,
            has_work_evidence=True,
            file_change_count=3,
            successful_command_count=2,
            estimated_effort_score=9,
            data_quality="high",
            analysis_text_length=12,
        )

        chain = FallbackChainProvider([QualityAwareProvider()])
        result = chain.analyze_completion(
            "output",
            ["task1"],
            quality_context=quality_context,
        )

        assert result.confidence <= 0.4
        assert result.confidence_adjusted is True

    def test_confidence_capped_for_short_analysis_even_with_completed_tasks(self):
        """Regression: <50 chars with work evidence caps confidence despite completions."""

        class QualityAwareProvider(GitHubModelsProvider):
            @property
            def name(self) -> str:
                return "quality-aware"

            def is_available(self) -> bool:
                return True

            def analyze_completion(
                self,
                session_output: str,
                tasks: list[str],
                context: str | None = None,
                quality_context: SessionQualityContext | None = None,
            ) -> CompletionAnalysis:
                response = """
{
    "completed": ["task1"],
    "in_progress": [],
    "blocked": [],
    "confidence": 0.99,
    "reasoning": "Completed work."
}
"""
                parsed = self._parse_response(
                    response,
                    tasks,
                    quality_context=quality_context,
                )
                return CompletionAnalysis(
                    completed_tasks=parsed.completed_tasks,
                    in_progress_tasks=parsed.in_progress_tasks,
                    blocked_tasks=parsed.blocked_tasks,
                    confidence=parsed.confidence,
                    reasoning=parsed.reasoning,
                    provider_used=self.name,
                    raw_confidence=parsed.raw_confidence,
                    confidence_adjusted=parsed.confidence_adjusted,
                    quality_warnings=parsed.quality_warnings,
                )

        quality_context = SessionQualityContext(
            has_agent_messages=False,
            has_work_evidence=True,
            file_change_count=2,
            successful_command_count=1,
            estimated_effort_score=7,
            data_quality="high",
            analysis_text_length=40,
        )

        chain = FallbackChainProvider([QualityAwareProvider()])
        result = chain.analyze_completion(
            "output",
            ["task1"],
            quality_context=quality_context,
        )

        assert result.confidence <= 0.4
        assert result.confidence_adjusted is True
        assert any("suspiciously short" in warning for warning in result.quality_warnings)

    def test_confidence_capped_after_fallback(self):
        """Confidence capping still applies when falling back to a later provider."""

        failing_provider = MagicMock()
        failing_provider.name = "failing"
        failing_provider.is_available.return_value = True
        failing_provider.analyze_completion.side_effect = RuntimeError("provider down")

        class QualityAwareProvider(GitHubModelsProvider):
            @property
            def name(self) -> str:
                return "quality-aware"

            def is_available(self) -> bool:
                return True

            def analyze_completion(
                self,
                session_output: str,
                tasks: list[str],
                context: str | None = None,
                quality_context: SessionQualityContext | None = None,
            ) -> CompletionAnalysis:
                response = """
{
    "completed": ["task1"],
    "in_progress": [],
    "blocked": [],
    "confidence": 0.95,
    "reasoning": "Short analysis."
}
"""
                parsed = self._parse_response(
                    response,
                    tasks,
                    quality_context=quality_context,
                )
                return CompletionAnalysis(
                    completed_tasks=parsed.completed_tasks,
                    in_progress_tasks=parsed.in_progress_tasks,
                    blocked_tasks=parsed.blocked_tasks,
                    confidence=parsed.confidence,
                    reasoning=parsed.reasoning,
                    provider_used=self.name,
                    raw_confidence=parsed.raw_confidence,
                    confidence_adjusted=parsed.confidence_adjusted,
                    quality_warnings=parsed.quality_warnings,
                )

        quality_context = SessionQualityContext(
            has_agent_messages=False,
            has_work_evidence=True,
            file_change_count=3,
            successful_command_count=1,
            estimated_effort_score=8,
            data_quality="high",
            analysis_text_length=40,
        )

        chain = FallbackChainProvider([failing_provider, QualityAwareProvider()])
        result = chain.analyze_completion(
            "output",
            ["task1"],
            quality_context=quality_context,
        )

        assert result.confidence <= 0.4
        assert result.confidence_adjusted is True


class TestGitHubModelsConfidenceValidation:
    """Direct coverage for GitHubModelsProvider confidence validation rules."""

    def test_validate_confidence_flags_high_confidence_without_tasks_when_work_evidence(self):
        provider = GitHubModelsProvider()
        quality_context = SessionQualityContext(
            has_work_evidence=True,
            file_change_count=4,
            successful_command_count=2,
            analysis_text_length=500,
            data_quality="high",
        )

        confidence, warnings = provider._validate_confidence(
            raw_confidence=0.9,
            completed_count=0,
            in_progress_count=0,
            quality_context=quality_context,
            reasoning="No tasks matched.",
        )

        assert confidence <= 0.3
        assert warnings

    def test_validate_confidence_caps_effort_without_detected_tasks(self):
        provider = GitHubModelsProvider()
        quality_context = SessionQualityContext(
            estimated_effort_score=40,
            analysis_text_length=500,
            data_quality="high",
        )

        confidence, warnings = provider._validate_confidence(
            raw_confidence=0.85,
            completed_count=0,
            in_progress_count=0,
            quality_context=quality_context,
            reasoning="Nothing detected.",
        )

        assert confidence <= 0.4
        assert warnings

    def test_validate_confidence_flags_no_evidence_language_with_work(self):
        provider = GitHubModelsProvider()
        quality_context = SessionQualityContext(
            has_work_evidence=True,
            analysis_text_length=500,
            data_quality="high",
        )

        confidence, warnings = provider._validate_confidence(
            raw_confidence=0.6,
            completed_count=0,
            in_progress_count=0,
            quality_context=quality_context,
            reasoning="There is no evidence of completed work.",
        )

        assert confidence <= 0.35
        assert warnings

    def test_validate_confidence_applies_data_quality_cap(self):
        provider = GitHubModelsProvider()
        quality_context = SessionQualityContext(
            data_quality="minimal",
            analysis_text_length=500,
        )

        confidence, warnings = provider._validate_confidence(
            raw_confidence=0.95,
            completed_count=1,
            in_progress_count=0,
            quality_context=quality_context,
            reasoning="Done.",
        )

        assert confidence == 0.4
        assert warnings


class TestGetLLMProvider:
    """Test get_llm_provider factory."""

    def test_returns_fallback_chain(self):
        """get_llm_provider returns a FallbackChainProvider."""
        provider = get_llm_provider()
        assert isinstance(provider, FallbackChainProvider)

    def test_chain_always_available(self):
        """Chain is always available (regex fallback)."""
        provider = get_llm_provider()
        assert provider.is_available() is True

    def test_force_provider_rejects_unknown_name(self):
        with pytest.raises(ValueError, match="Unknown provider"):
            get_llm_provider(force_provider="not-a-provider")

    def test_force_provider_raises_when_unavailable(self, monkeypatch):
        monkeypatch.delenv("OPENAI_API_KEY", raising=False)
        monkeypatch.delenv("CLAUDE_API_STRANSKE", raising=False)
        monkeypatch.delenv("GITHUB_TOKEN", raising=False)
        with pytest.raises(RuntimeError, match="Forced provider 'openai' is not available"):
            get_llm_provider(force_provider="openai")

    def test_fallback_chain_name_reflects_active_provider(self):
        class StubProvider(LLMProvider):
            @property
            def name(self) -> str:
                return "stub"

            def is_available(self) -> bool:
                return True

            def analyze_completion(
                self,
                session_output: str,
                tasks: list[str],
                context: str | None = None,
                quality_context: SessionQualityContext | None = None,
            ) -> CompletionAnalysis:
                _ = session_output, tasks, context, quality_context
                return CompletionAnalysis(
                    completed_tasks=[],
                    in_progress_tasks=[],
                    blocked_tasks=[],
                    confidence=0.5,
                    reasoning="ok",
                    provider_used="stub",
                )

        chain = FallbackChainProvider([StubProvider()])
        chain.analyze_completion("output", ["task1"])
        assert chain.name == "fallback-chain(stub)"


class TestCompletionAnalysis:
    """Test CompletionAnalysis dataclass."""

    def test_dataclass_creation(self):
        """CompletionAnalysis can be created."""
        analysis = CompletionAnalysis(
            completed_tasks=["task1", "task2"],
            in_progress_tasks=["task3"],
            blocked_tasks=[],
            confidence=0.85,
            reasoning="Tasks 1 and 2 were completed based on output.",
            provider_used="test",
        )
        assert len(analysis.completed_tasks) == 2
        assert analysis.confidence == 0.85


class TestGitHubModelsProvider:
    """Test GitHub Models provider (mocked)."""

    def test_parse_response_valid_json(self):
        """Parses valid JSON response."""
        provider = GitHubModelsProvider()
        response = """
Here's my analysis:
{
    "completed": ["task1"],
    "in_progress": ["task2"],
    "blocked": [],
    "confidence": 0.9,
    "reasoning": "Task 1 was explicitly marked done."
}
"""
        result = provider._parse_response(response, ["task1", "task2"])
        assert result.completed_tasks == ["task1"]
        assert result.in_progress_tasks == ["task2"]
        assert result.confidence == 0.9

    def test_parse_response_invalid_json(self):
        """Handles invalid JSON gracefully."""
        provider = GitHubModelsProvider()
        response = "I couldn't analyze this properly."

        result = provider._parse_response(response, ["task1"])
        assert result.completed_tasks == []
        assert result.confidence == 0.0
        assert "parse" in result.reasoning.lower()

    def test_parse_response_list_content(self):
        """Handles Anthropic-style list-of-blocks content."""
        provider = GitHubModelsProvider()
        # Anthropic returns content as a list of dicts with "type" and "text"
        content = [
            {"type": "text", "text": '{"completed": ["task1"], "in_progress": [], '},
            {"type": "text", "text": '"blocked": [], "confidence": 0.8, "reasoning": "done"}'},
        ]
        result = provider._parse_response(content, ["task1"])
        assert result.completed_tasks == ["task1"]
        assert result.confidence == 0.8


class TestAnthropicProvider:
    """Test Anthropic provider (mocked)."""

    def test_analyze_completion_passes_quality_context_to_parse(self):
        """Quality context is forwarded to the parse step."""
        provider = AnthropicProvider()
        mock_client = MagicMock()
        mock_client.invoke.return_value = MagicMock(content="""
{
    "completed": ["task1"],
    "in_progress": [],
    "blocked": [],
    "confidence": 0.7,
    "reasoning": "Test response."
}
""")
        quality_context = SessionQualityContext(
            has_work_evidence=True,
            analysis_text_length=80,
        )
        parsed = CompletionAnalysis(
            completed_tasks=["task1"],
            in_progress_tasks=[],
            blocked_tasks=[],
            confidence=0.7,
            reasoning="Test response.",
            provider_used="github-models",
        )

        with (
            patch.object(provider, "_get_client", return_value=mock_client),
            patch.object(
                GitHubModelsProvider,
                "_parse_response",
                return_value=parsed,
            ) as mock_parse,
        ):
            result = provider.analyze_completion(
                "output",
                ["task1"],
                quality_context=quality_context,
            )

        mock_client.invoke.assert_called_once()
        mock_parse.assert_called_once()
        assert mock_parse.call_args.kwargs["quality_context"] is quality_context
        assert result.provider_used == "anthropic"
        assert result.completed_tasks == ["task1"]

    def test_analyze_completion_retries_without_quality_context_on_type_error(self):
        provider = AnthropicProvider()
        mock_client = MagicMock()
        mock_client.invoke.side_effect = [
            TypeError("invoke() got an unexpected keyword argument 'quality_context'"),
            MagicMock(
                content='{"completed": [], "in_progress": [], "blocked": [], '
                '"confidence": 0.5, "reasoning": "ok"}'
            ),
        ]
        quality_context = SessionQualityContext(analysis_text_length=200)

        with patch.object(provider, "_get_client", return_value=mock_client):
            result = provider.analyze_completion(
                "output",
                ["task1"],
                quality_context=quality_context,
            )

        assert mock_client.invoke.call_count == 2
        assert mock_client.invoke.call_args_list[0].kwargs["quality_context"] is quality_context
        assert mock_client.invoke.call_args_list[1].args == (
            mock_client.invoke.call_args_list[0].args[0],
        )
        assert mock_client.invoke.call_args_list[1].kwargs == {}
        assert result.confidence == 0.5

    def test_analyze_completion_raises_timeout_error(self):
        """API errors are raised for callers to handle."""
        provider = AnthropicProvider()
        mock_client = MagicMock()
        mock_client.invoke.side_effect = TimeoutError("timeout")

        with (
            patch.object(provider, "_get_client", return_value=mock_client),
            pytest.raises(TimeoutError),
        ):
            provider.analyze_completion("output", ["task1"])


class _LegacySignatureProvider(LLMProvider):
    """Provider whose analyze_completion does not accept quality_context."""

    @property
    def name(self) -> str:
        return "legacy"

    def is_available(self) -> bool:
        return True

    def analyze_completion(self, session_output, tasks, context=None):
        return CompletionAnalysis([], [], [], 0.5, "legacy", self.name)


class TestRemainingProviderPaths:
    """Behaviours left uncovered by Gate coverage for tools/llm_provider.py."""

    def test_configured_model_falls_back_when_registry_import_fails(self):
        from tools import llm_provider

        with patch.dict(sys.modules, {"tools.llm_registry": None}):
            assert llm_provider._configured_langchain_model("openai", fallback="fb") == "fb"

    def test_metadata_keeps_explicit_issue_or_pr_number(self):
        with patch.dict(os.environ, {"PR_NUMBER": "99"}, clear=True):
            config = build_langsmith_metadata(
                operation="op", repo="o/r", run_id="1", issue_or_pr_number="explicit-7"
            )

        assert config["metadata"]["issue_or_pr_number"] == "explicit-7"
        assert "issue_or_pr:explicit-7" in config["tags"]

    def test_extract_trace_id_uses_instance_dict_when_id_attribute_hidden(self):
        class HiddenId:
            @property
            def id(self):
                raise AttributeError("hidden")

        response = HiddenId()
        response.__dict__["id"] = "dict-id"

        with patch("tools.llm_provider._ensure_langsmith_enabled", return_value=True):
            assert extract_trace_id(response) == "dict-id"

    def test_extract_trace_id_returns_none_when_metadata_access_raises(self):
        class Exploding:
            @property
            def response_metadata(self):
                raise RuntimeError("boom")

        with patch("tools.llm_provider._ensure_langsmith_enabled", return_value=True):
            assert extract_trace_id(Exploding()) is None

    def test_base_supports_quality_context_false_when_signature_unavailable(self):
        provider = _LegacySignatureProvider()

        with patch("tools.llm_provider.inspect.signature", side_effect=ValueError("no sig")):
            assert provider.supports_quality_context() is False

    def test_supports_quality_context_error_falls_back_to_legacy_signature(self):
        class ErroringLegacy(_LegacySignatureProvider):
            def supports_quality_context(self) -> bool:
                raise RuntimeError("boom")

        assert supports_quality_context(ErroringLegacy()) is False

    def test_supports_quality_context_without_helper_uses_signature(self):
        def accepts(session_output, tasks, context=None, quality_context=None):
            return None

        def legacy(session_output, tasks, context=None):
            return None

        with_qc = SimpleNamespace(supports_quality_context=None, analyze_completion=accepts)
        without_qc = SimpleNamespace(supports_quality_context=None, analyze_completion=legacy)
        unsigned = SimpleNamespace(supports_quality_context=None, analyze_completion=legacy)

        assert supports_quality_context(with_qc) is True
        assert supports_quality_context(without_qc) is False
        with patch("tools.llm_provider.inspect.signature", side_effect=TypeError("no sig")):
            assert supports_quality_context(unsigned) is False

    def test_github_client_none_when_langchain_openai_missing(self):
        with patch.dict(sys.modules, {"langchain_openai": None}):
            assert GitHubModelsProvider()._get_client() is None

    def test_github_client_none_without_reviewed_model(self):
        fake = SimpleNamespace(ChatOpenAI=MagicMock())
        with (
            patch.dict(sys.modules, {"langchain_openai": fake}),
            patch("tools.llm_provider._configured_langchain_model", return_value=""),
        ):
            assert GitHubModelsProvider()._get_client() is None
        fake.ChatOpenAI.assert_not_called()

    def test_github_client_targets_github_models_endpoint(self):
        fake = SimpleNamespace(ChatOpenAI=MagicMock(return_value="client"))
        provider = GitHubModelsProvider()
        with (
            patch.dict(sys.modules, {"langchain_openai": fake}),
            patch.dict(os.environ, {"GITHUB_TOKEN": "gh-token"}, clear=True),
            patch("tools.llm_provider._configured_langchain_model", return_value="gm-model"),
        ):
            assert provider._get_client() == "client"

        fake.ChatOpenAI.assert_called_once_with(
            model="gm-model",
            base_url="https://models.github.ai/inference",
            api_key="gh-token",
            temperature=0.1,
        )
        assert provider._model_name == "gm-model"

    def test_github_analyze_requires_client(self):
        provider = GitHubModelsProvider()
        with (
            patch.object(provider, "_get_client", return_value=None),
            pytest.raises(RuntimeError, match="GitHub Models client unavailable"),
        ):
            provider.analyze_completion("output", ["task1"])

    def test_github_analyze_reraises_api_error(self):
        provider = GitHubModelsProvider()
        client = MagicMock()
        client.invoke.side_effect = ConnectionError("down")
        with (
            patch.object(provider, "_get_client", return_value=client),
            pytest.raises(ConnectionError, match="down"),
        ):
            provider.analyze_completion("output", ["task1"])

    @pytest.mark.parametrize("provider_class", [OpenAIProvider, AnthropicProvider])
    def test_langchain_client_none_when_helper_missing(self, provider_class):
        with (
            patch.dict(sys.modules, {"tools.langchain_client": None}),
            patch("tools.llm_provider._configured_langchain_model", return_value="model"),
        ):
            assert provider_class()._get_client() is None

    @pytest.mark.parametrize("provider_class", [OpenAIProvider, AnthropicProvider])
    def test_langchain_client_none_when_build_returns_nothing(self, provider_class):
        provider = provider_class()
        with (
            patch("tools.langchain_client.build_chat_client", return_value=None),
            patch("tools.llm_provider._configured_langchain_model", return_value="model"),
        ):
            assert provider._get_client() is None
        assert not hasattr(provider, "_model_name")

    def test_openai_analyze_reraises_api_error(self):
        provider = OpenAIProvider()
        client = MagicMock()
        client.invoke.side_effect = ConnectionError("down")
        with (
            patch.object(provider, "_get_client", return_value=client),
            pytest.raises(ConnectionError, match="down"),
        ):
            provider.analyze_completion("output", ["task1"])

    def test_anthropic_does_not_retry_unrelated_type_error(self):
        provider = AnthropicProvider()
        client = MagicMock()
        client.invoke.side_effect = TypeError("unsupported operand")
        with (
            patch.object(provider, "_get_client", return_value=client),
            pytest.raises(TypeError, match="unsupported operand"),
        ):
            provider.analyze_completion(
                "output", ["task1"], quality_context=SessionQualityContext()
            )
        assert client.invoke.call_count == 1

    def test_fallback_chain_name_before_any_attempt(self):
        assert FallbackChainProvider([RegexFallbackProvider()]).name == "fallback-chain"

    def test_fallback_chain_reports_no_available_providers(self):
        unavailable = MagicMock()
        unavailable.is_available.return_value = False
        with pytest.raises(RuntimeError, match="^No providers available$"):
            FallbackChainProvider([unavailable]).analyze_completion("output", ["task1"])
        unavailable.analyze_completion.assert_not_called()

    def test_fallback_chain_does_not_retry_unrelated_type_error(self):
        provider = MagicMock()
        provider.name = "qc-aware"
        provider.supports_quality_context.return_value = True
        provider.analyze_completion.side_effect = TypeError("bad operand type")
        chain = FallbackChainProvider([provider])

        with pytest.raises(TypeError, match="bad operand type"):
            chain._analyze_with_provider(
                provider,
                session_output="output",
                tasks=["task1"],
                context=None,
                quality_context=SessionQualityContext(),
            )
        assert provider.analyze_completion.call_count == 1

    def test_subscription_provider_unavailable_paths(self):
        with patch("tools.subscription_llm.build_subscription_client", return_value=None):
            provider = SubscriptionCLIProvider()
            assert provider.name == "subscription-unavailable"
            assert provider.is_available() is False
            with pytest.raises(RuntimeError, match="Subscription analysis CLI unavailable"):
                provider.analyze_completion("output", ["task1"])
            with (
                patch.dict(os.environ, {"WORKFLOWS_ANALYSIS_CLI": "codex"}, clear=True),
                pytest.raises(RuntimeError, match="no API fallback"),
            ):
                get_llm_provider()

    def test_subscription_provider_available_analyze_completion_uses_resolved_transport(self):
        client = MagicMock()
        client.invoke.return_value = SimpleNamespace(
            content=json.dumps(
                {
                    "completed": ["Add subscription test"],
                    "in_progress": [],
                    "blocked": [],
                    "confidence": 0.9,
                    "reasoning": "Verified in subscription CLI transcript",
                }
            )
        )
        resolved = SimpleNamespace(
            client=client,
            provider="codex",
            provider_label="codex",
            model="gpt-5.4-mini",
        )
        quality_context = SessionQualityContext(
            has_agent_messages=True,
            has_work_evidence=True,
            file_change_count=1,
            successful_command_count=1,
            estimated_effort_score=5,
            data_quality="minimal",
        )

        with patch("tools.subscription_llm.build_subscription_client", return_value=resolved):
            provider = SubscriptionCLIProvider()
            assert provider.name == "codex"
            assert provider.is_available() is True

            result = provider.analyze_completion(
                "Ran pytest and edited tests/tools/test_llm_provider.py",
                ["Add subscription test"],
                context="PR #6301",
                quality_context=quality_context,
            )

        assert client.invoke.call_count == 1
        prompt = client.invoke.call_args.args[0]
        assert "- [ ] Add subscription test" in prompt
        assert "Ran pytest and edited tests/tools/test_llm_provider.py" in prompt
        assert result.completed_tasks == ["Add subscription test"]
        assert result.provider_used == "codex"
        assert result.model_name == "gpt-5.4-mini"
        assert result.reasoning == "Verified in subscription CLI transcript"
        # Minimal data quality caps raw confidence 0.9 down to 0.4, proving
        # quality_context was forwarded to _parse_response.
        assert result.confidence == pytest.approx(0.4)
        assert result.raw_confidence == pytest.approx(0.9)
        assert result.confidence_adjusted is True

    def test_get_llm_provider_returns_subscription_provider_when_env_set_and_available(self):
        resolved = SimpleNamespace(
            client=MagicMock(),
            provider="codex",
            provider_label="codex",
            model="gpt-5.4-mini",
        )
        with (
            patch.dict(os.environ, {"WORKFLOWS_ANALYSIS_CLI": "codex"}, clear=True),
            patch("tools.subscription_llm.build_subscription_client", return_value=resolved),
        ):
            provider = get_llm_provider(force_provider="regex-fallback")

        assert type(provider) is SubscriptionCLIProvider
        assert provider.name == "codex"
        assert provider.is_available() is True

    @pytest.mark.parametrize(
        ("message", "expected"),
        [
            ("ERROR CODE: 413 - TOKENS_LIMIT_REACHED", True),
            ("Status Code 413: Request body too large for model", True),
            ("error code 413 request body too large", True),
            ("status code: 413 tokens_limit_reached", True),
            ("error code: 429 - tokens_limit_reached", False),
            ("413 - tokens_limit_reached", False),
            ("error code: 413 - payload rejected", False),
            ("status code: 500 - internal server error", False),
        ],
    )
    def test_is_token_limit_error_requires_413_code_label_and_token_message(
        self, message: str, expected: bool
    ):
        assert _is_token_limit_error(RuntimeError(message)) is expected

    def test_forced_available_provider_is_returned_directly(self, monkeypatch):
        monkeypatch.setenv("WORKFLOWS_ANALYSIS_CLI", "codex")
        monkeypatch.delenv("WORKFLOWS_ANALYSIS_CLI", raising=False)
        provider = get_llm_provider(force_provider="regex-fallback")

        assert type(provider) is RegexFallbackProvider

    def test_setup_langsmith_tracing_disabled_explicitly(self, monkeypatch):
        from tools import llm_provider

        monkeypatch.setenv("LANGSMITH_API_KEY", "test-key")
        monkeypatch.setenv("LANGCHAIN_TRACING_V2", "false")
        monkeypatch.setenv("LANGCHAIN_PROJECT", "test-project")

        assert llm_provider._setup_langsmith_tracing() is False

    def test_setup_langsmith_tracing_enabled(self, monkeypatch):
        from tools import llm_provider

        monkeypatch.setenv("LANGSMITH_API_KEY", "test-key")
        monkeypatch.setenv("LANGCHAIN_TRACING_V2", "true")
        monkeypatch.setenv("LANGCHAIN_PROJECT", "test-project")

        assert llm_provider._setup_langsmith_tracing() is True

    def test_setup_langsmith_tracing_missing_api_key(self, monkeypatch):
        from tools import llm_provider

        monkeypatch.delenv("LANGSMITH_API_KEY", raising=False)

        assert llm_provider._setup_langsmith_tracing() is False
