import os
import tempfile
import unittest
from io import BytesIO
from unittest.mock import patch

from flask import Flask
from werkzeug.datastructures import FileStorage

from app.routes import mantenimiento as mant


class FakeUser:
    def __init__(self, user_id, permisos):
        self.id = user_id
        self.permisos = set(permisos)

    def has_permission(self, permiso):
        return permiso in self.permisos


class MantenimientoFotosTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.static_dir = os.path.join(self.tmp.name, 'static')
        os.makedirs(os.path.join(self.static_dir, 'uploads', 'mantenimiento'))
        self.app = Flask(__name__, static_folder=self.static_dir)
        self.ctx = self.app.app_context()
        self.ctx.push()

    def tearDown(self):
        self.ctx.pop()
        self.tmp.cleanup()

    def _write_foto(self, filename, data=b'foto'):
        path = os.path.join(mant._foto_dir(), filename)
        with open(path, 'wb') as fh:
            fh.write(data)
        return path

    def test_foto_path_prefiere_filename_exacto(self):
        expected = self._write_foto('mant_53db1c40_ed32ed.jpeg')
        self._write_foto('mant_53db1c40_ed32ed.jpg')

        self.assertEqual(mant._foto_path_for('mant_53db1c40_ed32ed.jpeg'), expected)

    def test_foto_path_resuelve_variante_jpg_para_bd_jpeg(self):
        expected = self._write_foto('mant_53db1c40_ed32ed.jpg')

        self.assertEqual(mant._foto_path_for('mant_53db1c40_ed32ed.jpeg'), expected)

    def test_foto_path_faltante_no_devuelve_archivo(self):
        self.assertIsNone(mant._foto_path_for('mant_faltante.jpeg'))

    def test_allowed_foto_acepta_pdf(self):
        self.assertTrue(mant._allowed_foto('servicio_extintores.pdf'))

    def test_placeholder_es_imagen_svg_controlada(self):
        response = mant._foto_placeholder_response()

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.mimetype, 'image/svg+xml')
        self.assertIn(b'Foto no disponible', response.get_data())

    def test_guardar_foto_usa_extension_del_archivo_escrito(self):
        reg = type('Registro', (), {'id': '53db1c40-0000-0000-0000-000000000000'})()
        foto = FileStorage(stream=BytesIO(b'jpeg bytes'), filename='evidencia.jpeg')

        with patch('app.utils.images.comprimir_imagen', return_value=(b'jpeg bytes', 'jpg')):
            foto_reg = mant._guardar_foto_registro(reg, foto, 'general')

        self.assertTrue(foto_reg.filename.startswith('mant_53db1c40_'))
        self.assertTrue(foto_reg.filename.endswith('.jpg'))
        path = os.path.join(mant._foto_dir(), foto_reg.filename)
        self.assertTrue(os.path.isfile(path))
        with open(path, 'rb') as fh:
            self.assertEqual(fh.read(), b'jpeg bytes')

    def test_guardar_pdf_no_intenta_comprimir_como_imagen(self):
        reg = type('Registro', (), {'id': '53db1c40-0000-0000-0000-000000000000'})()
        pdf = FileStorage(stream=BytesIO(b'%PDF-1.4 detalles'), filename='servicio.pdf')

        with patch('app.utils.images.comprimir_imagen') as comprimir:
            foto_reg = mant._guardar_foto_registro(reg, pdf, 'general')

        comprimir.assert_not_called()
        self.assertTrue(foto_reg.filename.startswith('mant_53db1c40_'))
        self.assertTrue(foto_reg.filename.endswith('.pdf'))
        path = os.path.join(mant._foto_dir(), foto_reg.filename)
        self.assertTrue(os.path.isfile(path))
        with open(path, 'rb') as fh:
            self.assertEqual(fh.read(), b'%PDF-1.4 detalles')

    def test_jefe_puede_aprobar_su_propio_registro_como_jefe(self):
        reg = type('Registro', (), {'realizado_por_id': 'user-1'})()
        user = FakeUser('user-1', {'aprobar_jefe_mant'})

        self.assertTrue(mant._puede_aprobar_registro_propio(
            reg, 'jefe_mantenimiento', user))

    def test_responsable_sanitario_no_autoaprueba_registro_propio(self):
        reg = type('Registro', (), {'realizado_por_id': 'user-1'})()
        user = FakeUser('user-1', {'aprobar_sanitario'})

        self.assertFalse(mant._puede_aprobar_registro_propio(
            reg, 'responsable_sanitario', user))


if __name__ == '__main__':
    unittest.main()
