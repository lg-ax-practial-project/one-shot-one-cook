from ..llm.provider import ask
from ..llm.prompts import EVIDENCE_PROMPT
from .schemas import DocumentExtraction


def extract_guidance(documents, runtime, contexts):
    return ask(runtime, "evidence", EVIDENCE_PROMPT,
               {"documents": [{"url": doc["url"], "body": doc["body"]} for doc in documents],
                "requested_contexts": contexts}, DocumentExtraction)
