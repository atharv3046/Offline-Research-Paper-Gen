"""Base class for all paper-writing agents."""

from __future__ import annotations

import logging
from abc import ABC, abstractmethod

try:
    from ..config_loader import get_agent_parameters, get_agent_prompt
    from ..ollama_client import generate
    from .prompts import agent_system_addon, refiner_system_addon
except ImportError:
    from config_loader import get_agent_parameters, get_agent_prompt
    from ollama_client import generate
    from agents.prompts import agent_system_addon, refiner_system_addon

logger = logging.getLogger(__name__)


class BaseAgent(ABC):
    agent_key: str = ""

    @classmethod
    def run(cls, prompt: str, model: str) -> str:
        addon = refiner_system_addon() if cls.agent_key == "content_refiner" else agent_system_addon()
        system_prompt = get_agent_prompt(cls.agent_key) + addon
        parameters = get_agent_parameters(cls.agent_key)
        logger.info("%s running (model=%s)", cls.agent_key, model)
        return generate(prompt, system_prompt=system_prompt, model=model, **parameters)
