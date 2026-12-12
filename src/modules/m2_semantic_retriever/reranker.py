"""SLM-based Layout-Aware Reranker (Qwen3-Reranker-0.6B) with Sliding Window MaxP."""

from collections.abc import Sequence

import torch
from transformers import AutoModelForCausalLM, AutoTokenizer

DEFAULT_RERANKER_MODEL = "Qwen/Qwen3-Reranker-0.6B"

DEFAULT_RERANK_INSTRUCTION = (
    "Given an information extraction field query for a Vietnamese administrative document, "
    "judge whether the Document passage contains the exact evidence needed to extract the field value."
)

# Template chuẩn theo tài liệu phát hành của Qwen3-Reranker
_PROMPT_PREFIX = (
    "<|im_start|>system\n"
    "Judge whether the Document meets the requirements based on the Query and the Instruct provided. "
    'Note that the answer can only be "yes" or "no".<|im_end|>\n'
    "<|im_start|>user\n"
)
_PROMPT_SUFFIX = "<|im_end|>\n<|im_start|>assistant\n<think>\n\n</think>\n\n"


def format_layout_header(page: int, total_pages: int, bbox: Sequence[float]) -> str:
    """Tạo thẻ vị trí không gian trung lập (độc lập hoàn toàn với tên trường trong schema)."""
    x_min, y_min, x_max, y_max = bbox
    center_x = (x_min + x_max) / 2.0
    width = x_max - x_min

    if y_min < 0.22:
        v_pos = "Đầu trang"
    elif y_max > 0.74:
        v_pos = "Cuối trang"
    else:
        v_pos = "Giữa trang"

    if width >= 0.56:
        h_pos = "toàn chiều ngang"
    elif center_x < 0.48:
        h_pos = "cột trái"
    else:
        h_pos = "cột phải"

    page_tag = f"Trang {page}/{total_pages}"
    if page == 1 and total_pages > 1:
        page_tag += " (trang đầu)"
    elif page == total_pages and total_pages > 1:
        page_tag += " (trang cuối)"

    return f"[{page_tag} | {v_pos}, {h_pos}]"


def build_maxp_windows(
    layout_header: str,
    text: str,
    *,
    max_words: int = 80,
    window_words: int = 60,
    stride_words: int = 35,
) -> list[str]:
    """Khối ngắn giữ nguyên 1 mảnh; chỉ trượt cửa sổ gối đầu (MaxP) cho khối dài."""
    cleaned = text.strip()
    if not cleaned:
        return [layout_header]

    words = cleaned.split()
    if len(words) <= max_words:
        return [f"{layout_header}\n{cleaned}"]

    windows: list[str] = []
    for start in range(0, len(words), stride_words):
        chunk = " ".join(words[start : start + window_words])
        windows.append(f"{layout_header}\n{chunk}")
        if start + window_words >= len(words):
            break
    return windows


class Qwen3Reranker:
    """Wrapper suy luận theo batch cho Qwen3-Reranker trên CUDA (bfloat16/float16) hoặc CPU."""

    def __init__(
        self,
        model_name: str = DEFAULT_RERANKER_MODEL,
        *,
        max_length: int = 1024,
        batch_size: int = 8,
    ) -> None:
        self.model_name = model_name
        self.max_length = max_length
        self.batch_size = batch_size

        self.device = "cuda" if torch.cuda.is_available() else "cpu"
        if self.device == "cuda":
            self.dtype = torch.bfloat16 if torch.cuda.is_bf16_supported() else torch.float16
        else:
            self.dtype = torch.float32

        print(f"[M2] Loading reranker '{model_name}' on {self.device} ({self.dtype})...")
        self.tokenizer = AutoTokenizer.from_pretrained(model_name, padding_side="left")
        if self.tokenizer.pad_token_id is None:
            self.tokenizer.pad_token_id = self.tokenizer.eos_token_id

        self.model = AutoModelForCausalLM.from_pretrained(model_name, dtype=self.dtype)
        self.model.to(self.device)
        self.model.eval()

        self.token_false_id = self.tokenizer.convert_tokens_to_ids("no")
        self.token_true_id = self.tokenizer.convert_tokens_to_ids("yes")
        self.prefix_ids = self.tokenizer.encode(_PROMPT_PREFIX, add_special_tokens=False)
        self.suffix_ids = self.tokenizer.encode(_PROMPT_SUFFIX, add_special_tokens=False)

    def _encode_batch(self, pairs: Sequence[str]) -> dict[str, torch.Tensor]:
        max_body_len = max(64, self.max_length - len(self.prefix_ids) - len(self.suffix_ids))
        encoded = self.tokenizer(
            list(pairs),
            padding=False,
            truncation="longest_first",
            return_attention_mask=False,
            max_length=max_body_len,
            add_special_tokens=False,
        )

        full_seqs = [
            self.prefix_ids + body_ids + self.suffix_ids
            for body_ids in encoded["input_ids"]
        ]
        max_seq_len = max(len(seq) for seq in full_seqs)
        pad_id = int(self.tokenizer.pad_token_id)

        # Left-padding tường minh để token cuối cùng (index -1) luôn là vị trí dự đoán yes/no
        input_ids = torch.full((len(full_seqs), max_seq_len), pad_id, dtype=torch.long)
        attention_mask = torch.zeros((len(full_seqs), max_seq_len), dtype=torch.long)
        for row_idx, seq in enumerate(full_seqs):
            seq_len = len(seq)
            input_ids[row_idx, max_seq_len - seq_len :] = torch.tensor(seq, dtype=torch.long)
            attention_mask[row_idx, max_seq_len - seq_len :] = 1

        return {
            "input_ids": input_ids.to(self.device, non_blocking=True),
            "attention_mask": attention_mask.to(self.device, non_blocking=True),
        }

    def score_passages(
        self,
        query: str,
        passages: Sequence[str],
        *,
        instruction: str = DEFAULT_RERANK_INSTRUCTION,
    ) -> list[float]:
        """Chấm điểm danh sách đoạn văn theo batch (gom theo độ dài để tối ưu VRAM)."""
        if not passages:
            return []

        formatted = [
            f"<Instruct>: {instruction}\n<Query>: {query}\n<Document>: {doc}"
            for doc in passages
        ]
        # Sắp xếp tạm theo độ dài để tránh 1 khối dài kéo pad cả batch, rồi trả đúng thứ tự gốc
        indexed = sorted(enumerate(formatted), key=lambda item: len(item[1]))
        all_scores = [0.0] * len(formatted)

        with torch.inference_mode():
            for start in range(0, len(indexed), self.batch_size):
                batch_items = indexed[start : start + self.batch_size]
                batch_indices = [idx for idx, _ in batch_items]
                batch_texts = [text for _, text in batch_items]

                inputs = self._encode_batch(batch_texts)
                # Chỉ giữ logits của token cuối cùng và tắt KV cache để không tràn VRAM
                last_logits = self.model(
                    **inputs,
                    use_cache=False,
                    logits_to_keep=1,
                ).logits[:, -1, :]

                pair_logits = torch.stack(
                    [last_logits[:, self.token_false_id], last_logits[:, self.token_true_id]],
                    dim=-1,
                ).float()
                probs = torch.softmax(pair_logits, dim=-1)[:, 1].cpu().tolist()

                for orig_idx, p in zip(batch_indices, probs, strict=True):
                    all_scores[orig_idx] = float(p)

        return all_scores

    def score_units_maxp(
        self,
        query: str,
        units_with_headers: Sequence[tuple[str, str]],
        *,
        instruction: str = DEFAULT_RERANK_INSTRUCTION,
        max_words: int = 80,
        window_words: int = 60,
        stride_words: int = 35,
    ) -> list[float]:
        """
        Chấm điểm danh sách (layout_header, raw_text).
        Mỗi khối dài được cắt window gối đầu rồi lấy Max-Pooling theo từng khối.
        """
        if not units_with_headers:
            return []

        flat_passages: list[str] = []
        owner_indices: list[int] = []

        for unit_pos, (header, raw_text) in enumerate(units_with_headers):
            windows = build_maxp_windows(
                header,
                raw_text,
                max_words=max_words,
                window_words=window_words,
                stride_words=stride_words,
            )
            flat_passages.extend(windows)
            owner_indices.extend([unit_pos] * len(windows))

        window_scores = self.score_passages(query, flat_passages, instruction=instruction)

        unit_scores = [0.0] * len(units_with_headers)
        for unit_pos, sc in zip(owner_indices, window_scores, strict=True):
            if sc > unit_scores[unit_pos]:
                unit_scores[unit_pos] = sc

        return unit_scores


_RERANKER_CACHE: dict[str, Qwen3Reranker] = {}


def get_reranker(model_name: str = DEFAULT_RERANKER_MODEL) -> Qwen3Reranker:
    """Khởi tạo và cache model trên GPU/RAM một lần duy nhất trong tiến trình."""
    if model_name not in _RERANKER_CACHE:
        _RERANKER_CACHE[model_name] = Qwen3Reranker(model_name)
    return _RERANKER_CACHE[model_name]