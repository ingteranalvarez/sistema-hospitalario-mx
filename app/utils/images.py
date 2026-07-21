"""Utilidades de compresión de imágenes para uploads."""
import io


def comprimir_imagen(file_obj, max_px=1600, quality=82):
    """
    Recibe un FileStorage o file-like, devuelve bytes JPEG comprimidos.
    Corrige orientación EXIF, limita dimensiones y aplica compresión.
    Retorna (bytes, 'jpg') si es imagen, o (None, None) si falla o es PDF.
    """
    try:
        import pillow_heif
        pillow_heif.register_heif_opener()
    except ImportError:
        pass

    try:
        from PIL import Image, ImageOps
        file_obj.seek(0)
        img = Image.open(file_obj)
        img = ImageOps.exif_transpose(img)
        if img.mode not in ('RGB', 'L'):
            img = img.convert('RGB')
        if img.width > max_px or img.height > max_px:
            img.thumbnail((max_px, max_px), Image.LANCZOS)
        out = io.BytesIO()
        img.save(out, format='JPEG', quality=quality, optimize=True)
        return out.getvalue(), 'jpg'
    except Exception:
        return None, None
