"""Errors shared by direct LLM providers and the agent runtime."""


class DirectProviderError(RuntimeError):
    """Report a safe provider failure without falling back to generated content."""
