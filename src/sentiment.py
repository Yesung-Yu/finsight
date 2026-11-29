"""KR-FinBERT 호재·악재 판정 (FR-7)."""
from __future__ import annotations

import torch
from transformers import AutoModelForSequenceClassification, AutoTokenizer

MODEL_NAME = "snunlp/KR-FinBert-SC"
LABELS = {"positive": "호재", "neutral": "중립", "negative": "악재"}


class SentimentAnalyzer:
    def __init__(self, model_name: str = MODEL_NAME, local_files_only: bool = False):
        self.tokenizer = AutoTokenizer.from_pretrained(model_name, local_files_only=local_files_only)
        self.model = AutoModelForSequenceClassification.from_pretrained(
            model_name, local_files_only=local_files_only
        )
        self.model.eval()
        # 모델의 출력 번호를 호재/중립/악재로 연결한다. 번호 순서는 모델 설정에 있으므로 그대로 읽어 온다.
        self.id2label = {i: LABELS[l.lower()] for i, l in self.model.config.id2label.items()}

    @torch.inference_mode()
    def predict(self, title: str, summary: str = "") -> tuple[str, float]:
        """(호재/중립/악재, 신뢰도 0~100). 입력은 제목 + 요약문."""
        text = f"{title}. {summary}".strip()
        # BERT 입력 한도인 512토큰을 넘으면 뒷부분을 자른다.
        inputs = self.tokenizer(text, return_tensors="pt", truncation=True, max_length=512)
        # 모델의 점수(logits)를 합이 1인 확률로 바꾼다.
        probs = torch.softmax(self.model(**inputs).logits[0], dim=-1)
        idx = int(probs.argmax())
        # 가장 높은 확률의 판정과 그 확률을 돌려준다. 신뢰도는 정답률이 아니라 모델이 스스로 매긴 확신의 정도다.
        return self.id2label[idx], round(float(probs[idx]) * 100, 1)
