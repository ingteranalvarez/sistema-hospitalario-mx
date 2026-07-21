/**
 * CIE Autocomplete — Sistema Hospitalario MX
 * Uso: <input data-cie="cie9"> o <input data-cie="cie10">
 * Al seleccionar: rellena con la descripción en texto libre.
 * El usuario puede ignorar sugerencias y escribir lo que quiera.
 */
(function () {
  'use strict';

  var DELAY = 280;   // ms debounce
  var MIN   = 2;     // mínimo de caracteres

  function init(input) {
    var tipo    = input.dataset.cie;
    var timer   = null;
    var active  = -1;
    var results = [];

    var wrapper = document.createElement('div');
    wrapper.style.position = 'relative';
    input.parentNode.insertBefore(wrapper, input);
    wrapper.appendChild(input);

    var dropdown = document.createElement('ul');
    dropdown.className = 'cie-dropdown list-unstyled mb-0';
    dropdown.style.cssText = [
      'position:absolute', 'z-index:1055', 'top:100%', 'left:0', 'right:0',
      'background:#fff', 'border:1px solid #dee2e6', 'border-top:none',
      'border-radius:0 0 .375rem .375rem', 'max-height:260px',
      'overflow-y:auto', 'display:none', 'box-shadow:0 4px 12px rgba(0,0,0,.1)',
    ].join(';');
    wrapper.appendChild(dropdown);

    function close() {
      dropdown.style.display = 'none';
      dropdown.innerHTML = '';
      active = -1;
      results = [];
    }

    function highlight(idx) {
      var items = dropdown.querySelectorAll('li');
      items.forEach(function (li, i) {
        li.classList.toggle('cie-active', i === idx);
      });
    }

    function select(item) {
      input.value = item.descripcion;
      close();
      input.dispatchEvent(new Event('change'));
    }

    function render(data) {
      results = data;
      dropdown.innerHTML = '';
      if (!data.length) { close(); return; }

      data.forEach(function (item, i) {
        var li = document.createElement('li');
        li.style.cssText = 'padding:.45rem .75rem;cursor:pointer;font-size:.875rem;border-bottom:1px solid #f0f0f0;';
        li.innerHTML =
          '<span class="text-body">' + esc(item.descripcion) + '</span>' +
          '<span class="text-muted ms-2" style="font-size:.75rem;">' + esc(item.codigo) + '</span>';
        li.addEventListener('mousedown', function (e) {
          e.preventDefault();
          select(item);
        });
        li.addEventListener('mouseover', function () { active = i; highlight(active); });
        dropdown.appendChild(li);
      });

      dropdown.style.display = 'block';
      active = -1;
    }

    function fetch(q) {
      var url = '/catalogos/buscar?tipo=' + tipo + '&q=' + encodeURIComponent(q);
      window.fetch(url, { credentials: 'same-origin' })
        .then(function (r) { return r.json(); })
        .then(render)
        .catch(function () { close(); });
    }

    input.addEventListener('input', function () {
      clearTimeout(timer);
      var q = input.value.trim();
      if (q.length < MIN) { close(); return; }
      timer = setTimeout(function () { fetch(q); }, DELAY);
    });

    input.addEventListener('keydown', function (e) {
      var items = dropdown.querySelectorAll('li');
      if (!items.length) return;
      if (e.key === 'ArrowDown') {
        e.preventDefault();
        active = Math.min(active + 1, items.length - 1);
        highlight(active);
      } else if (e.key === 'ArrowUp') {
        e.preventDefault();
        active = Math.max(active - 1, 0);
        highlight(active);
      } else if (e.key === 'Enter' && active >= 0) {
        e.preventDefault();
        select(results[active]);
      } else if (e.key === 'Escape') {
        close();
      }
    });

    input.addEventListener('blur', function () {
      setTimeout(close, 150);
    });
  }

  function esc(str) {
    var d = document.createElement('div');
    d.textContent = str;
    return d.innerHTML;
  }

  document.addEventListener('DOMContentLoaded', function () {
    document.querySelectorAll('[data-cie]').forEach(init);
  });
})();
