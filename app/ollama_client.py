import logging
import os
import re
import time

import requests

logger = logging.getLogger(__name__)

OLLAMA_URL = os.getenv("OLLAMA_URL", "http://localhost:11434")


def strip_thinking_blocks(text: str) -> str:
    """Remove DeepSeek-R1 reasoning blocks from output."""
    # Match ... blocks (DeepSeek-R1 via Ollama)
    text = re.sub(
        r"<\s*think\s*>.*?<\s*/\s*think\s*>",
        "",
        text,
        flags=re.DOTALL | re.IGNORECASE,
    )
    return text.strip()


def generate(prompt: str, system_prompt: str = "", model: str = "qwen3:14b", **kwargs) -> str:
    """Call the local Ollama REST API and return the model's reply."""
    logger.debug("Ollama generate() model=%s prompt_len=%d", model, len(prompt))

    payload = {
        "model": model,
        "prompt": f"{system_prompt}\n{prompt}",
        "stream": False,
        "num_predict": kwargs.get("num_predict", kwargs.get("max_tokens", 512)),
        "top_k": kwargs.get("top_k", 40),
        "top_p": kwargs.get("top_p", 0.9),
        "temperature": kwargs.get("temperature", 0.7),
        "repeat_penalty": kwargs.get("repeat_penalty", 1.1),
        "num_ctx": kwargs.get("num_ctx", 2048),
        "stop": kwargs.get("stop", ["\n\n\n"]),
    }

    for key, value in kwargs.items():
        if value is not None and key not in ("max_tokens", "timeout"):
            payload[key] = value

    timeout = kwargs.get("timeout", 120)

    try:
        start_time = time.time()
        resp = requests.post(
            f"{OLLAMA_URL}/api/generate",
            json=payload,
            timeout=timeout,
        )
        request_time = time.time() - start_time
        logger.debug("Ollama response in %.2fs status=%d", request_time, resp.status_code)

        resp.raise_for_status()

        result = strip_thinking_blocks(resp.json()["response"])
        logger.debug("Ollama output length=%d", len(result))
        return result

    except requests.exceptions.Timeout:
        raise Exception(
            f"Ollama request timed out after {timeout} seconds. Model: {model}"
        ) from None
    except requests.exceptions.ConnectionError:
        raise Exception(f"Could not connect to Ollama server at {OLLAMA_URL}") from None
    except Exception as e:
        raise Exception(f"Ollama request failed: {e}") from e
