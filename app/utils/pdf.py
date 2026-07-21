import os
from flask import current_app, render_template, Response
from weasyprint import HTML as WeasyprintHTML


def pdf_response(template, filename, **kwargs):
    """Renderiza un template Jinja a PDF con el logo institucional inyectado.

    El template debe usar `{{ logo_path }}` en el header (ver expediente/pdf_base.html).
    """
    kwargs['logo_path'] = 'file://' + os.path.join(
        current_app.root_path, 'static', 'img', 'Full_Logo.svg')
    html = render_template(template, **kwargs)
    pdf = WeasyprintHTML(
        string=html,
        base_url='file://' + current_app.root_path + '/'
    ).write_pdf()
    return Response(
        pdf,
        mimetype='application/pdf',
        headers={'Content-Disposition': f'inline; filename="{filename}"'},
    )
