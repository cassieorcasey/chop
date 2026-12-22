from pathlib import Path

from PIL import Image

from .base import CandidateConfig, PillowCodec, opaque


class JPEG(PillowCodec):
    format_id = "jpeg"
    extension = ".jpg"

    def save(
        self, image: Image.Image, dest: Path, meta: dict, config: CandidateConfig
    ) -> None:
        if not opaque(image):
            raise ValueError("codec_incompatible")
        super().save(image.convert("RGB"), dest, meta, config)
