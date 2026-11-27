import os
import secrets
import shutil
import warnings
from contextlib import contextmanager
from io import BytesIO

from PIL import Image, ImageOps, UnidentifiedImageError

from .core import Problem, data_path, setting

Image.MAX_IMAGE_PIXELS = 24_000_000


def webp(upload, floorplan=False):
    size_limit = 2_000_000 if floorplan else 300_000
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(upload.stream) as source:
                if source.format not in {"JPEG", "PNG", "WEBP", "GIF"} or source.width * source.height > 24_000_000:
                    raise Problem("请上传有效的 JPEG、PNG、WebP 或 GIF，最大 2400 万像素。")
                image = ImageOps.exif_transpose(source).convert("RGB")
                dimension = 2560 if floorplan else 1440
                image.thumbnail((dimension, dimension), Image.Resampling.LANCZOS)
        for _ in range(6):
            for quality in (86, 72, 58, 44):
                output = BytesIO()
                image.save(output, "WEBP", quality=quality, method=3)
                if output.tell() <= size_limit:
                    return output.getvalue()
            image.thumbnail((max(1, image.width * 3 // 4), max(1, image.height * 3 // 4)), Image.Resampling.LANCZOS)
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError, Image.DecompressionBombWarning):
        raise Problem("图片损坏或尺寸超出限制。") from None
    raise Problem("图像压缩后仍超出大小限制。")


def check_image_space():
    if shutil.disk_usage(data_path("")).free < setting("IMAGE_MIN_FREE_BYTES"):
        raise Problem("服务器磁盘余量不足，图片上传已暂停。可先发布纯文字启事。", 507)


@contextmanager
def staged(content, folder, extension):
    if content is None:
        yield None, lambda: None
        return
    filename = secrets.token_hex(16) + extension
    temporary = data_path("tmp") / (filename + ".part")
    final = data_path(folder) / filename
    try:
        with temporary.open("xb") as output:
            output.write(content)
            output.flush()
            os.fsync(output.fileno())
        yield filename, lambda: os.replace(temporary, final)
    except BaseException:
        final.unlink(missing_ok=True)
        raise
    finally:
        temporary.unlink(missing_ok=True)
