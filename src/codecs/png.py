from pathlib import Path

from PIL import Image, PngImagePlugin

from .base import CandidateConfig, PillowCodec


class PNG(PillowCodec):
    format_id = "png"
    extension = ".png"

    def save(
        self, image: Image.Image, dest: Path, meta: dict, config: CandidateConfig
    ) -> None:
        if "xmp" in meta:
            info = PngImagePlugin.PngInfo()
            info.add_itxt("XML:com.adobe.xmp", meta.pop("xmp").decode("utf8"))
            meta["pnginfo"] = info
        super().save(image, dest, meta, config)
