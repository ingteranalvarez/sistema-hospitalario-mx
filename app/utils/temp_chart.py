"""
Generador de gráfica SVG para el "Análisis Mensual de Registro Electrónico de
Temperatura (y Humedad)" — Sistema Hospitalario MX.

Sin dependencias externas (no matplotlib): WeasyPrint renderiza el SVG inline en
el PDF y el navegador lo muestra en la vista de detalle. Reproduce el formato de
los reportes oficiales: línea(s) de la serie del mes, líneas de límite punteadas,
ejes con etiquetas y leyenda.

Entrada: serie de tuplas (datetime, temp:float, hum:float|None) ya filtrada al mes
y ordenada por fecha.
"""
import math
import re
from html import escape


def parse_rango(texto):
    """'≤ 7°C' -> (None,7.0) · '15°C - 30°C' -> (15.0,30.0) · '>65%' -> (65.0,None)."""
    if not texto:
        return (None, None)
    nums = [float(x) for x in re.findall(r'-?\d+\.?\d*', str(texto))]
    if len(nums) >= 2:
        return (min(nums[0], nums[1]), max(nums[0], nums[1]))
    if len(nums) == 1:
        v = nums[0]
        if any(s in texto for s in ('≤', '<', 'máx', 'max', 'menor')):
            return (None, v)
        if any(s in texto for s in ('≥', '>', 'mín', 'min', 'mayor')):
            return (v, None)
        return (None, v)
    return (None, None)


def _nice_step(span, target_ticks=5):
    if span <= 0:
        return 1.0
    raw = span / float(target_ticks)
    mag = 10 ** math.floor(math.log10(raw)) if raw > 0 else 1
    for m in (1, 2, 2.5, 5, 10):
        if raw <= m * mag:
            return m * mag
    return 10 * mag


def _fmt(v):
    if v is None:
        return ''
    if abs(v - round(v)) < 1e-9:
        return str(int(round(v)))
    return '{:.1f}'.format(v)


def _r(v):
    return round(v, 1)


def _downsample(pts, maxn=720):
    n = len(pts)
    if n <= maxn:
        return pts
    stride = int(math.ceil(n / float(maxn)))
    out = pts[::stride]
    if out[-1] is not pts[-1]:
        out.append(pts[-1])
    return out


def _placeholder(width, msg):
    return ('<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="60" '
            'viewBox="0 0 {w} 60"><text x="12" y="34" font-family="Arial" '
            'font-size="11" fill="#888">{m}</text></svg>').format(w=int(width), m=escape(msg))


def build_temp_svg(series, ref_temp=(None, None), humidity=False,
                   ref_hum=(None, None), width=920, height=300):
    """Devuelve el markup SVG (str) de la gráfica del mes."""
    pts = [(d, t, h) for (d, t, h) in series if t is not None]
    if len(pts) < 2:
        return _placeholder(width, 'Sin datos suficientes para graficar el mes seleccionado.')

    has_hum = bool(humidity) and any(h is not None for (_d, _t, h) in pts)

    # ── Geometría ──
    top, bottom, left = 26, 30, 46
    right = 46 if has_hum else 16
    plot_w = width - left - right
    plot_h = height - top - bottom
    n = len(pts)

    # ── Rango temperatura (eje izquierdo) ──
    temps = [t for (_d, t, _h) in pts]
    tlo, thi = min(temps), max(temps)
    rlo, rhi = ref_temp
    if rlo is not None:
        tlo = min(tlo, rlo)
    if rhi is not None:
        thi = max(thi, rhi)
    if thi - tlo < 1e-6:
        thi += 1
        tlo -= 1
    pad = (thi - tlo) * 0.08
    y0, y1 = tlo - pad, thi + pad

    def yT(t):
        return _r(top + plot_h * (1 - (t - y0) / (y1 - y0)))

    def xI(i):
        return _r(left + (plot_w * i / (n - 1) if n > 1 else 0))

    # ── Rango humedad (eje derecho) ──
    if has_hum:
        hums = [h for (_d, _t, h) in pts if h is not None]
        hlo, hhi = min(hums), max(hums)
        hrlo, hrhi = ref_hum
        if hrlo is not None:
            hlo = min(hlo, hrlo)
        if hrhi is not None:
            hhi = max(hhi, hrhi)
        if hhi - hlo < 1e-6:
            hhi += 1
            hlo -= 1
        hpad = (hhi - hlo) * 0.08
        hy0, hy1 = hlo - hpad, hhi + hpad

        def yH(h):
            return _r(top + plot_h * (1 - (h - hy0) / (hy1 - hy0)))

    parts = []
    parts.append(
        '<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" '
        'viewBox="0 0 {w} {h}" font-family="Arial, sans-serif">'.format(w=int(width), h=int(height)))
    # marco del área de ploteo
    parts.append('<rect x="{x}" y="{y}" width="{w}" height="{hh}" fill="#ffffff" '
                 'stroke="#999" stroke-width="0.8"/>'.format(
                     x=left, y=top, w=_r(plot_w), hh=_r(plot_h)))

    # ── Cuadrícula + etiquetas eje temperatura ──
    step = _nice_step(y1 - y0)
    tick = math.ceil(y0 / step) * step
    while tick <= y1 + 1e-6:
        yy = yT(tick)
        parts.append('<line x1="{x1}" y1="{y}" x2="{x2}" y2="{y}" stroke="#e6e6e6" '
                     'stroke-width="0.7"/>'.format(x1=left, x2=_r(left + plot_w), y=yy))
        parts.append('<text x="{x}" y="{y}" font-size="8" fill="#444" text-anchor="end">'
                     '{lbl}</text>'.format(x=left - 4, y=yy + 3, lbl=escape(_fmt(tick) + '°C')))
        tick += step

    # ── Etiquetas eje humedad (derecho) ──
    if has_hum:
        hstep = _nice_step(hy1 - hy0)
        ht = math.ceil(hy0 / hstep) * hstep
        while ht <= hy1 + 1e-6:
            yy = yH(ht)
            parts.append('<text x="{x}" y="{y}" font-size="8" fill="#2ca02c" '
                         'text-anchor="start">{lbl}</text>'.format(
                             x=_r(left + plot_w) + 4, y=yy + 3, lbl=escape(_fmt(ht) + '%')))
            ht += hstep

    # ── Etiquetas eje X (fechas) ──
    n_labels = min(8, n)
    seen_x = set()
    for k in range(n_labels):
        i = int(round(k * (n - 1) / (n_labels - 1))) if n_labels > 1 else 0
        xx = xI(i)
        if xx in seen_x:
            continue
        seen_x.add(xx)
        d = pts[i][0]
        lbl = d.strftime('%d/%m') if hasattr(d, 'strftime') else str(d)
        parts.append('<line x1="{x}" y1="{y1}" x2="{x}" y2="{y2}" stroke="#bbb" '
                     'stroke-width="0.6"/>'.format(x=xx, y1=_r(top + plot_h), y2=_r(top + plot_h + 3)))
        parts.append('<text x="{x}" y="{y}" font-size="7.5" fill="#444" '
                     'text-anchor="middle">{lbl}</text>'.format(
                         x=xx, y=_r(top + plot_h + 13), lbl=escape(lbl)))

    # ── Líneas de límite de temperatura ──
    def _limit_line(val, mapfn, color):
        yy = mapfn(val)
        parts.append('<line x1="{x1}" y1="{y}" x2="{x2}" y2="{y}" stroke="{c}" '
                     'stroke-width="1" stroke-dasharray="5,3"/>'.format(
                         x1=left, x2=_r(left + plot_w), y=yy, c=color))

    color_temp = '#111111' if has_hum else '#e23b3b'
    color_hi = '#e69500' if has_hum else '#d62728'
    color_lo = '#e69500' if has_hum else '#1f77b4'
    if rhi is not None:
        _limit_line(rhi, yT, color_hi)
    if rlo is not None:
        _limit_line(rlo, yT, color_lo)
    if has_hum:
        if ref_hum[0] is not None:
            _limit_line(ref_hum[0], yH, '#2ca02c')
        if ref_hum[1] is not None:
            _limit_line(ref_hum[1], yH, '#2ca02c')

    # Mismo muestreo y eje X para ambas series (alineación temporal correcta)
    ds = _downsample(pts)
    m = len(ds)

    def _xpos(j):
        return _r(left + (plot_w * j / (m - 1) if m > 1 else 0))

    # ── Serie de humedad (mapeada al eje X de temperatura; corta en huecos None) ──
    if has_hum:
        seg, segs = [], []
        for j, (d, t, h) in enumerate(ds):
            if h is None:
                if len(seg) > 1:
                    segs.append(seg)
                seg = []
            else:
                seg.append('{},{}'.format(_xpos(j), yH(h)))
        if len(seg) > 1:
            segs.append(seg)
        for s in segs:
            parts.append('<polyline fill="none" stroke="#2ca02c" stroke-width="0.9" '
                         'points="{p}"/>'.format(p=' '.join(s)))

    # ── Serie de temperatura ──
    coords = ' '.join('{},{}'.format(_xpos(j), yT(t)) for j, (d, t, h) in enumerate(ds))
    parts.append('<polyline fill="none" stroke="{c}" stroke-width="1" '
                 'points="{p}"/>'.format(c=color_temp, p=coords))

    # ── Leyenda ──
    lx, ly = left + 4, 16
    legend = [(color_temp, 'Temp °C' if has_hum else 'Temperatura °C', False)]
    if rhi is not None:
        legend.append((color_hi, 'Límite alto', True))
    if rlo is not None:
        legend.append((color_lo, 'Límite bajo', True))
    if has_hum:
        legend.append(('#2ca02c', 'Humedad %', False))
    cx = lx
    for color, label, dashed in legend:
        dash = ' stroke-dasharray="5,3"' if dashed else ''
        parts.append('<line x1="{x1}" y1="{y}" x2="{x2}" y2="{y}" stroke="{c}" '
                     'stroke-width="1.6"{d}/>'.format(x1=cx, x2=cx + 16, y=ly, c=color, d=dash))
        parts.append('<text x="{x}" y="{y}" font-size="8" fill="#333">{l}</text>'.format(
            x=cx + 20, y=ly + 3, l=escape(label)))
        cx += 20 + len(label) * 5.2 + 22

    parts.append('</svg>')
    return ''.join(parts)
