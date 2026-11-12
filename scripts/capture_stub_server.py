"""Local capture server: the real app with the LLM and retrieval stubbed out.

Used only by scripts/capture_explore_b1b2.py so chat captures never call a model. The same three
patches tests/api/v1/test_chat_message_attribution.py applies are started before uvicorn imports
the app, and the OpenAI key is replaced by an invalid placeholder in this process.

    python scripts/capture_stub_server.py <port>
"""

import os
import sys
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ["OPENAI_API_KEY"] = "sk-invalid-local-capture-placeholder"

from app.services.chat_automation_orchestrator import AutomationTurnResult  # noqa: E402


async def _generate(
    self, prompt, max_tokens=800, model_name=None, system_message=None, image_urls=None
):
    return "Here is your answer (stubbed model reply).", 30, False


async def _retrieve(self, *, tenant_id, query, max_chunks, score_threshold):
    return [], []


async def _automation(self, **kwargs):
    return AutomationTurnResult(handled=False)


for target, replacement in (
    ("app.services.rag_service.RAGService.generate_ai_response", _generate),
    ("app.services.rag_service.RAGService.retrieve_relevant_chunks", _retrieve),
    (
        "app.services.chat_automation_orchestrator.ChatAutomationOrchestrator.handle_turn",
        _automation,
    ),
):
    patch(target, new=replacement).start()

import uvicorn  # noqa: E402

if __name__ == "__main__":
    uvicorn.run("app.main:app", host="127.0.0.1", port=int(sys.argv[1]))
