"""Build a tiny RANDOM-WEIGHT llama-architecture GGUF for protocol/streaming tests only.
It produces gibberish. It exists so a real Ollama server can load *a* model offline."""
import sys
import numpy as np
from gguf import GGUFWriter, GGMLQuantizationType

out = sys.argv[1]
rng = np.random.default_rng(1234)
tokens = ["<unk>", "<s>", "</s>"]
types = [2, 3, 3]            # unknown, control, control
tokens += [f"<0x{i:02X}>" for i in range(256)]; types += [6] * 256   # byte fallback
extra = ["\u2581"] + list("abcdefghijklmnopqrstuvwxyz.,") + ["\u2581the", "\u2581a", "\u2581is", "\u2581ok"]
tokens += extra; types += [1] * len(extra)
n_vocab, n_embd, n_ff, n_layer, n_head = len(tokens), 64, 128, 2, 4
w = GGUFWriter(out, "llama")
w.add_name("lg-tiny-random")
w.add_context_length(512); w.add_embedding_length(n_embd); w.add_block_count(n_layer)
w.add_feed_forward_length(n_ff); w.add_head_count(n_head); w.add_head_count_kv(n_head)
w.add_rope_dimension_count(n_embd // n_head); w.add_layer_norm_rms_eps(1e-5); w.add_vocab_size(n_vocab)
w.add_file_type(0)
w.add_tokenizer_model("llama"); w.add_token_list(tokens); w.add_token_scores([0.0] * n_vocab)
w.add_token_types(types); w.add_bos_token_id(1); w.add_eos_token_id(2); w.add_unk_token_id(0)
w.add_add_bos_token(True); w.add_add_eos_token(False)
def t(name, *shape, norm=False):
    a = np.ones(shape, np.float32) if norm else (rng.standard_normal(shape) * 0.08).astype(np.float32)
    w.add_tensor(name, a, raw_dtype=GGMLQuantizationType.F32)
t("token_embd.weight", n_vocab, n_embd); t("output_norm.weight", n_embd, norm=True); t("output.weight", n_vocab, n_embd)
for i in range(n_layer):
    p = f"blk.{i}."
    t(p + "attn_norm.weight", n_embd, norm=True)
    for n in ("attn_q", "attn_k", "attn_v", "attn_output"): t(p + n + ".weight", n_embd, n_embd)
    t(p + "ffn_norm.weight", n_embd, norm=True)
    t(p + "ffn_gate.weight", n_ff, n_embd); t(p + "ffn_up.weight", n_ff, n_embd); t(p + "ffn_down.weight", n_embd, n_ff)
w.write_header_to_file(); w.write_kv_data_to_file(); w.write_tensors_to_file(); w.close()
print("wrote", out, "vocab", n_vocab)
