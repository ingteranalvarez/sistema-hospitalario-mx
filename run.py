from gevent import monkey
monkey.patch_all()

import os
# WeasyPrint necesita Pango/GObject — apuntar a las libs de Homebrew
_hb_lib = '/opt/homebrew/lib'
os.environ['DYLD_LIBRARY_PATH'] = _hb_lib + ':' + os.environ.get('DYLD_LIBRARY_PATH', '')
os.environ['DYLD_FALLBACK_LIBRARY_PATH'] = _hb_lib + ':' + os.environ.get('DYLD_FALLBACK_LIBRARY_PATH', '')

from app import create_app, socketio

app = create_app()

if __name__ == '__main__':
    socketio.run(app, host='0.0.0.0', port=5000,
                 debug=app.config.get('DEBUG', False),
                 allow_unsafe_werkzeug=True)
