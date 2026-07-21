"""
Generación automática de foto profesional de médico usando fal.ai (photomaker).
"""
import os
import shutil
import tempfile
import urllib.request

UPLOAD_MEDICOS = os.path.join(
    os.path.dirname(os.path.dirname(__file__)), 'static', 'uploads', 'medicos'
)


def generate_headshot(medico_id: str, foto_filename: str) -> str | None:
    """
    Toma la foto actual del médico, la envía a fal.ai photomaker y genera
    una foto profesional de busto en fondo neutro.

    Devuelve el filename de la nueva imagen (guardada en uploads/medicos/)
    o None si falla.
    """
    try:
        import fal_client
        from flask import current_app

        fal_key = current_app.config.get('FAL_KEY', '')
        if not fal_key:
            current_app.logger.warning('FAL_KEY no configurada — saltando generación de foto.')
            return None

        os.environ['FAL_KEY'] = fal_key

        src_path = os.path.join(UPLOAD_MEDICOS, foto_filename)
        if not os.path.exists(src_path):
            current_app.logger.warning(f'Foto fuente no encontrada: {src_path}')
            return None

        # Subir imagen original a fal.ai storage
        current_app.logger.info(f'Subiendo foto de médico {medico_id} a fal.ai...')
        with open(src_path, 'rb') as f:
            uploaded_url = fal_client.upload(f.read(), content_type='image/jpeg')

        current_app.logger.info(f'Foto subida: {uploaded_url}')

        # Llamar a photomaker
        result = fal_client.run(
            'fal-ai/photomaker',
            arguments={
                'image_archive_url': uploaded_url,
                'prompt': (
                    'img, professional medical doctor portrait photo, '
                    'wearing white doctor coat, neutral light gray background, '
                    'soft professional studio lighting, sharp focus, '
                    '4:3 aspect ratio, bust shot, photorealistic'
                ),
                'negative_prompt': (
                    'deformed, ugly, bad anatomy, blurry, low quality, '
                    'text, watermark, logo, multiple people'
                ),
                'num_images': 1,
                'style_name': 'Photographic (Default)',
                'num_inference_steps': 30,
                'guidance_scale': 5,
                'style_strength_ratio': 20,
            },
        )

        images = result.get('images') or []
        if not images:
            current_app.logger.error('fal.ai no devolvió imágenes.')
            return None

        image_url = images[0].get('url')
        if not image_url:
            current_app.logger.error('fal.ai: URL de imagen vacía.')
            return None

        # Descargar y guardar la imagen generada
        os.makedirs(UPLOAD_MEDICOS, exist_ok=True)
        out_filename = f'{medico_id}_ai.jpg'
        out_path = os.path.join(UPLOAD_MEDICOS, out_filename)

        with urllib.request.urlopen(image_url) as response:
            with open(out_path, 'wb') as out_file:
                out_file.write(response.read())

        current_app.logger.info(f'Foto AI generada y guardada: {out_path}')
        return out_filename

    except Exception as e:
        try:
            from flask import current_app
            current_app.logger.error(f'Error generando foto AI para médico {medico_id}: {e}')
        except Exception:
            print(f'Error generando foto AI: {e}')
        return None
