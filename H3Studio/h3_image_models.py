"""Pinned official H3-Image W4A8 files for the local generation/editing profile."""

REPO = "Comfy-Org/MiniMax-H3-Image"
REVISION = "0bb149f51e3156ed4b90dd45d5620346bfe1df8f"
ORIGINAL_REPO = "MiniMaxAI/MiniMax-H3-Image"
ORIGINAL_REVISION = "5f90473023975e6271b0ed1dd84c4e88e4bbc6d3"
LICENSE_URL = f"https://huggingface.co/{ORIGINAL_REPO}/blob/{ORIGINAL_REVISION}/LICENSE"
LICENSE_NAME = "MiniMax-H3-Image Community License Agreement"
MIN_COMFY_VERSION = "0.45.0"
COMFY_REVISION = "989d93d0d968e704c589ce0146bb18c77f6b50cc"
STEPS = 6
GUIDANCE = 1.0
GENERATION_MAX_PIXELS = 2048 * 2048
REFERENCE_LIMIT = 10
REFERENCE_MAX_PIXELS = 1024 * 1024
REFERENCE_MEGAPIXELS = 1.0

DIFFUSION_MODEL_FILE = (
    "diffusion_models", "minimax_h3_image_pruned_w4a8.safetensors", 12549794530,
    "517cc19b85348386f4df7c806dce80d839d0899e7cdaa3e1dbb09de964381dbb",
)
VAE_MODEL_FILE = (
    "vae", "minimax_h3_image_vae_fp16.safetensors", 1168505312,
    "d80e9c2e5cfc9844869961ff5a58c9a9e52182df6bfb30b26018dd7f348721af",
)
# Both official encoders are shared with H3 video. Prefer the smaller NVFP4
# file; an already installed and verified INT8 encoder can be reused instead.
ENCODER_MODEL_FILES = (
    ("text_encoders", "qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors", 15687142551,
     "35a88d51044231fe332301d7a62aa81e3f2cba62febeb446e2c1e3e0ef76f2c6"),
    ("text_encoders", "qwen3vl_32b_minimax_h3_int8_convrot.safetensors", 27141342152,
     "bc2ced0fbea64757fa9acddccfc0b3f4819d1dcf1da6c124d690d368be283923"),
)
ENCODER_FILES = ENCODER_MODEL_FILES
ENCODER_NAMES = tuple(row[1] for row in ENCODER_MODEL_FILES)
MODEL_FILES = (DIFFUSION_MODEL_FILE, ENCODER_MODEL_FILES[0], VAE_MODEL_FILE)
