"""Model adapter. The summariser needs one call: `summarise` a patient's visit notes into a short text.

OfflineModel is deterministic and keeps every visit fact in its summary, so the accuracy check measures
the pipeline. BedrockModel summarises with Bedrock Converse when CLINIC_MODEL_PROVIDER=bedrock. It is never
used in tests, and its output is not clinically validated here.
"""

from __future__ import annotations

from typing import Protocol

from app.config import Settings


class SummaryModel(Protocol):
    name: str

    def summarise(self, visits: list[dict]) -> str: ...


class OfflineModel:
    name = "offline-template-v1"

    def summarise(self, visits: list[dict]) -> str:
        lines = [f"{v['date']}: complaint: {v['complaint']}. assessment: {v['assessment']}. plan: {v['plan']}."
                 for v in sorted(visits, key=lambda v: v["date"])]
        return "\n".join(lines)


class BedrockModel:
    name = "bedrock"

    def __init__(self, settings: Settings) -> None:
        import boto3

        self._client = boto3.client("bedrock-runtime", region_name=settings.aws_region)
        self._model_id = settings.bedrock_model_id

    def summarise(self, visits: list[dict]) -> str:
        notes = "\n".join(f"{v['date']} complaint: {v['complaint']}; assessment: {v['assessment']}; plan: {v['plan']}"
                          for v in visits)
        prompt = ("Summarise these visit notes for the clinician. Keep every complaint, assessment and plan. "
                  "Do not add advice or diagnosis.\n" + notes)
        resp = self._client.converse(modelId=self._model_id, messages=[{"role": "user", "content": [{"text": prompt}]}],
                                     inferenceConfig={"maxTokens": 400, "temperature": 0})
        return resp["output"]["message"]["content"][0]["text"].strip()


def build_model(settings: Settings) -> SummaryModel:
    return BedrockModel(settings) if settings.model_provider == "bedrock" else OfflineModel()
