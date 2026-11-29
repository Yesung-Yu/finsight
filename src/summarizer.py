"""KoBART 뉴스 요약 (FR-6)."""
from __future__ import annotations

import re

import torch
from transformers import BartForConditionalGeneration, PreTrainedTokenizerFast

MODEL_NAME = "gogamza/kobart-summarization"
MAX_INPUT_TOKENS = 1024  # KoBART 최대 입력 길이. 넘으면 앞부분만 사용
MAX_LINES = 3


class Summarizer:
    def __init__(self, model_name: str = MODEL_NAME, local_files_only: bool = False):
        self.tokenizer = PreTrainedTokenizerFast.from_pretrained(model_name, local_files_only=local_files_only)
        self.model = BartForConditionalGeneration.from_pretrained(model_name, local_files_only=local_files_only)
        # 학습이 아니라 추론 모드로 전환한다. 학습용 동작(드롭아웃)이 꺼져 결과가 일정해진다.
        self.model.eval()

    # 추론에는 기울기 계산이 필요 없으므로 꺼서 메모리와 시간을 아낀다.
    @torch.inference_mode()
    def summarize(self, text: str) -> str:
        """본문을 3줄 이내로 요약한다. 줄은 '\\n'으로 구분."""
        text = re.sub(r"\s+", " ", text or "").strip()
        if not text:
            return ""
        # 글자를 모델이 읽는 숫자(토큰)로 바꾼다. 시작·끝 표시 토큰 2개가 들어갈 자리를 남기고 자른다.
        ids = self.tokenizer.encode(text)[: MAX_INPUT_TOKENS - 2]
        ids = [self.tokenizer.bos_token_id] + ids + [self.tokenizer.eos_token_id]
        # 요약문 생성. 길이 값은 글자 수가 아니라 토큰 수다.
        out = self.model.generate(
            torch.tensor([ids]),
            max_length=160,
            min_length=20,
            # 후보 문장 4개를 동시에 이어 가며 가장 좋은 것을 고른다(빔 서치). 크면 품질이 오르지만 느려진다.
            num_beams=4,
            # 같은 3토큰 묶음이 반복되지 않게 한다.
            no_repeat_ngram_size=3,
            # 1.0이면 길이를 따로 우대하거나 불이익을 주지 않는다.
            length_penalty=1.0,
            # 후보들이 모두 문장을 끝내면 더 찾지 않고 멈춘다.
            early_stopping=True,
        )
        # 숫자를 다시 글자로 바꾼다.
        summary = self.tokenizer.decode(out[0], skip_special_tokens=True).strip()
        return "\n".join(split_lines(summary)[:MAX_LINES])


def split_lines(text: str) -> list[str]:
    """요약문을 문장 단위로 나눈다. 같은 문장이 반복되면 한 번만 남긴다."""
    text = re.sub(r"(?<!\S)(\S+)(?: \1)+(?!\S)", r"\1", text)  # "3분기 3분기" 같은 연속 반복 제거
    # 문장부호 뒤의 공백이나 "다." 바로 뒤에서 문장을 나눈다.
    sentences = re.split(r"(?<=[.?!])\s+|(?<=다\.)", text)
    lines, seen = [], set()
    for s in sentences:
        s = s.strip()
        # 5자 이하의 조각과 이미 나온 문장은 버린다.
        if len(s) > 5 and s not in seen:
            seen.add(s)
            lines.append(s)
    return lines
