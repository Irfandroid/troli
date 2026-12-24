(function () {
  'use strict';

  var API = { chat: '/api/chat', metrics: '/api/metrics' };
  var REQUEST_TIMEOUT_MS = 30000;
  var STATUS_LABELS = { answered: 'Dijawab', clarify: 'Klarifikasi', handoff: 'Handoff' };

  var log = document.getElementById('chat-log');
  var form = document.getElementById('chat-form');
  var messageInput = document.getElementById('message-input');
  var cityInput = document.getElementById('city-input');
  var sendButton = document.getElementById('send-button');
  var formStatus = document.getElementById('form-status');
  var metricsEl = document.getElementById('metrics');
  var metricsStatus = document.getElementById('metrics-status');
  var chips = Array.prototype.slice.call(document.querySelectorAll('[data-prompt]'));

  if (!log || !form || !messageInput || !cityInput || !sendButton) {
    return;
  }

  var busy = false;
  var metricsSeq = 0;
  var sessionId = newSessionId();

  var intFormatter = makeFormatter('id-ID', { maximumFractionDigits: 0 });
  var decimalFormatter = makeFormatter('id-ID', { maximumFractionDigits: 1 });
  var usdFormatter = makeFormatter('en-US', {
    style: 'currency',
    currency: 'USD',
    minimumFractionDigits: 2,
    maximumFractionDigits: 2
  });

  function makeFormatter(locale, options) {
    try {
      return new Intl.NumberFormat(locale, options);
    } catch (err) {
      return null;
    }
  }

  function newSessionId() {
    try {
      if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
        return crypto.randomUUID();
      }
    } catch (err) {
      /* fall through to manual generation */
    }
    try {
      if (typeof crypto !== 'undefined' && typeof crypto.getRandomValues === 'function') {
        var bytes = new Uint8Array(16);
        crypto.getRandomValues(bytes);
        bytes[6] = (bytes[6] & 0x0f) | 0x40;
        bytes[8] = (bytes[8] & 0x3f) | 0x80;
        var hex = Array.prototype.map.call(bytes, function (b) {
          return b.toString(16).padStart(2, '0');
        }).join('');
        return 'sess-' + hex.slice(0, 8) + '-' + hex.slice(8, 12) + '-' + hex.slice(12, 16) + '-' + hex.slice(16, 20) + '-' + hex.slice(20);
      }
    } catch (err) {
      /* fall through to Math.random */
    }
    return 'sess-' + Date.now().toString(36) + '-' + Math.random().toString(36).slice(2, 10);
  }

  function el(tag, className, text) {
    var node = document.createElement(tag);
    if (className) {
      node.className = className;
    }
    if (text !== undefined && text !== null) {
      node.textContent = String(text);
    }
    return node;
  }

  function numeric(value) {
    if (value === null || value === undefined || value === '' || typeof value === 'boolean') {
      return null;
    }
    var n = typeof value === 'number' ? value : Number(value);
    return Number.isFinite(n) ? n : null;
  }

  function formatCount(value) {
    var n = numeric(value);
    if (n === null) {
      return '—';
    }
    return intFormatter ? intFormatter.format(n) : String(n);
  }

  function formatUsd(cents) {
    var n = numeric(cents);
    if (n === null) {
      return null;
    }
    if (usdFormatter) {
      return usdFormatter.format(n / 100);
    }
    var sign = n < 0 ? '-' : '';
    var abs = Math.abs(n);
    var whole = String(Math.floor(abs / 100)).replace(/\B(?=(\d{3})+(?!\d))/g, ',');
    var frac = String(Math.round(abs % 100)).padStart(2, '0');
    return sign + '$' + whole + '.' + frac;
  }

  function formatRate(value) {
    var n = numeric(value);
    if (n === null) {
      return '—';
    }
    var pct = n >= 0 && n <= 1 ? n * 100 : n;
    var text = decimalFormatter ? decimalFormatter.format(pct) : String(Math.round(pct * 10) / 10).replace('.', ',');
    return text + '%';
  }

  function setStatus(text) {
    if (formStatus) {
      formStatus.textContent = text || '';
    }
  }

  function setBusyUI(isBusy) {
    sendButton.disabled = isBusy;
    sendButton.textContent = isBusy ? 'Mengirim…' : 'Kirim';
    form.setAttribute('aria-busy', isBusy ? 'true' : 'false');
    chips.forEach(function (chip) {
      chip.disabled = isBusy;
    });
  }

  function scrollLogToEnd() {
    log.scrollTop = log.scrollHeight;
  }

  function appendToLog(node) {
    log.append(node);
    scrollLogToEnd();
  }

  function statusBadge(status) {
    var key = Object.prototype.hasOwnProperty.call(STATUS_LABELS, status) ? status : 'other';
    var label = STATUS_LABELS[status] || status;
    return el('span', 'status status--' + key, label);
  }

  function safeCheckoutUrl(value) {
    if (typeof value !== 'string') {
      return null;
    }
    var raw = value.trim();
    if (!raw) {
      return null;
    }
    try {
      var url = new URL(raw, window.location.origin);
      if (url.protocol !== 'http:' && url.protocol !== 'https:') {
        return null;
      }
      return url.href;
    } catch (err) {
      return null;
    }
  }

  function variantOptionLabel(variant) {
    if (typeof variant.option_value === 'string') {
      var value = variant.option_value.trim();
      if (value === 'Default Title') {
        return 'Default';
      }
      if (value) {
        return value;
      }
    }
    if (typeof variant.id === 'string' && variant.id.trim()) {
      return 'varian ' + variant.id.trim();
    }
    return 'varian';
  }

  function renderProduct(product) {
    if (!product || typeof product !== 'object') {
      return null;
    }
    var title = typeof product.title === 'string' && product.title.trim() ? product.title.trim() : '';
    if (!title && typeof product.id === 'string' && product.id.trim()) {
      title = product.id.trim();
    }
    if (!title) {
      return null;
    }

    var variants = Array.isArray(product.variants)
      ? product.variants.filter(function (v) { return v && typeof v === 'object'; })
      : [];

    var startingCents = numeric(product.price_cents);
    if (startingCents === null) {
      for (var i = 0; i < variants.length; i += 1) {
        startingCents = numeric(variants[i].price_cents);
        if (startingCents !== null) {
          break;
        }
      }
    }

    var price = formatUsd(startingCents);

    var card = el('article', 'product');
    card.append(el('h3', 'product__title', title));
    if (price) {
      card.append(el('p', 'product__price', price));
    }

    if (!variants.length) {
      return card;
    }

    var list = el('ul', 'variants');
    variants.forEach(function (variant) {
      var stock = numeric(variant.stock);
      var out = stock !== null && stock <= 0;

      var li = el('li', 'variant' + (out ? ' variant--out' : ''));
      li.append(el('span', 'variant__spec', variantOptionLabel(variant)));

      var right = el('span', 'variant__stock');
      var rightText = stock === null ? 'stok —' : (out ? 'habis' : 'stok ' + formatCount(stock));

      var variantCents = numeric(variant.price_cents);
      var variantPrice = formatUsd(variantCents);
      if (variantPrice && variantCents !== startingCents) {
        rightText += ' · ' + variantPrice;
      }
      right.append(document.createTextNode(rightText));

      var compareCents = numeric(variant.compare_at_price_cents);
      if (variantCents !== null && compareCents !== null && compareCents > variantCents) {
        var comparePrice = formatUsd(compareCents);
        if (comparePrice) {
          right.append(document.createTextNode(' · '));
          var compare = el('span', 'variant__compare', comparePrice);
          compare.append(el('span', 'visually-hidden', ' harga sebelum diskon'));
          right.append(compare);
        }
      }

      li.append(right);
      list.append(li);
    });
    card.append(list);
    return card;
  }

  function appendUserMessage(text) {
    var msg = el('article', 'msg msg--user');
    msg.append(el('p', 'msg__who', 'Kamu'));
    var body = el('div', 'msg__body');
    body.append(el('p', 'msg__text', text));
    msg.append(body);
    appendToLog(msg);
  }

  function appendSystemMessage(text) {
    var msg = el('article', 'msg msg--system');
    msg.append(el('p', 'msg__text', text));
    appendToLog(msg);
  }

  function appendAssistantMessage(data) {
    var status = typeof data.status === 'string' ? data.status.trim().toLowerCase() : '';
    var msg = el('article', 'msg msg--assistant' + (status === 'handoff' ? ' msg--handoff' : ''));

    var row = el('div', 'msg__row');
    row.append(el('span', 'msg__who', 'Pandu'));
    if (status) {
      row.append(statusBadge(status));
    }
    msg.append(row);

    var body = el('div', 'msg__body');
    var reply = typeof data.reply === 'string' ? data.reply : '';
    if (reply.trim()) {
      body.append(el('p', 'msg__text', reply));
    } else {
      body.append(el('p', 'msg__text msg__text--missing', 'Server tidak mengirim teks balasan.'));
    }

    var products = Array.isArray(data.products) ? data.products : [];
    var productNodes = products.map(renderProduct).filter(Boolean);
    if (productNodes.length) {
      var wrap = el('div', 'products');
      wrap.setAttribute('role', 'group');
      wrap.setAttribute('aria-label', 'Produk terkait');
      productNodes.forEach(function (node) {
        wrap.append(node);
      });
      body.append(wrap);
    }

    var url = safeCheckoutUrl(data.checkout_url);
    if (url) {
      var checkout = el('div', 'checkout');
      var cta = el('a', 'cta');
      cta.href = url;
      cta.target = '_blank';
      cta.rel = 'noopener noreferrer';
      cta.append(document.createTextNode('Lanjut ke checkout'));
      var arrow = el('span', 'cta__arrow', '↗');
      arrow.setAttribute('aria-hidden', 'true');
      cta.append(arrow);
      cta.append(el('span', 'visually-hidden', ' (membuka tab baru)'));
      checkout.append(cta);

      var urlLine = el('p', 'checkout__url', url);
      urlLine.title = url;
      checkout.append(urlLine);
      body.append(checkout);
    } else if (typeof data.checkout_url === 'string' && data.checkout_url.trim()) {
      body.append(el('p', 'msg__note', 'Tautan checkout dari server tidak valid dan tidak ditampilkan.'));
    }

    if (typeof data.handoff_id === 'string' && data.handoff_id.trim()) {
      body.append(el('p', 'msg__ticket', 'ID handoff: ' + data.handoff_id.trim()));
    }

    var metaParts = [];
    if (typeof data.intent === 'string' && data.intent.trim()) {
      metaParts.push('intent: ' + data.intent.trim());
    }
    var meta = data.meta && typeof data.meta === 'object' ? data.meta : null;
    var rawTools = meta && Array.isArray(meta.tool_calls) ? meta.tool_calls : (Array.isArray(data.tool_calls) ? data.tool_calls : []);
    var tools = rawTools.filter(function (t) { return typeof t === 'string' && t.trim(); }).map(function (t) { return t.trim(); });
    if (tools.length) {
      metaParts.push('tools: ' + tools.join(', '));
    }
    if (meta) {
      var latency = numeric(meta.latency_ms);
      if (latency !== null) {
        metaParts.push(Math.round(latency) + ' ms');
      }
    }
    if (metaParts.length) {
      body.append(el('p', 'msg__meta', metaParts.join(' · ')));
    }

    msg.append(body);
    appendToLog(msg);
  }

  function fetchJson(url, options) {
    var controller = typeof AbortController !== 'undefined' ? new AbortController() : null;
    var timer = null;
    var opts = Object.assign({}, options || {});
    var headers = Object.assign({ Accept: 'application/json' }, opts.headers || {});
    opts.headers = headers;
    if (controller) {
      opts.signal = controller.signal;
      timer = setTimeout(function () {
        controller.abort();
      }, REQUEST_TIMEOUT_MS);
    }

    return fetch(url, opts).then(function (res) {
      return res.json().catch(function () {
        return null;
      }).then(function (data) {
        if (!res.ok) {
          var detail = '';
          if (data && typeof data === 'object') {
            if (typeof data.detail === 'string') {
              detail = data.detail;
            } else if (typeof data.message === 'string') {
              detail = data.message;
            }
          }
          throw new Error('HTTP ' + res.status + (detail ? ': ' + detail : ''));
        }
        if (data === null || typeof data !== 'object') {
          throw new Error('balasan server bukan JSON yang valid');
        }
        return data;
      });
    }).finally(function () {
      if (timer !== null) {
        clearTimeout(timer);
      }
    });
  }

  function describeError(err) {
    if (err && err.name === 'AbortError') {
      return 'waktu permintaan habis (' + Math.round(REQUEST_TIMEOUT_MS / 1000) + ' detik)';
    }
    if (err && err.name === 'TypeError') {
      return 'tidak dapat terhubung ke server demo';
    }
    return err && err.message ? err.message : 'kesalahan tidak dikenal';
  }

  function sendMessage(text) {
    if (busy) {
      return Promise.resolve();
    }
    var trimmed = text.trim();
    if (!trimmed) {
      setStatus('Tulis pesan dulu sebelum mengirim.');
      messageInput.focus();
      return Promise.resolve();
    }

    busy = true;
    setBusyUI(true);
    setStatus('Pandu sedang menyusun jawaban…');
    log.setAttribute('aria-busy', 'true');

    var city = cityInput.value.trim();
    appendUserMessage(trimmed);
    messageInput.value = '';

    var payload = { session_id: sessionId, message: trimmed };
    if (city) {
      payload.city = city;
    }

    return fetchJson(API.chat, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload)
    }).then(function (data) {
      if (typeof data.session_id === 'string' && data.session_id.trim()) {
        sessionId = data.session_id.trim();
      }
      appendAssistantMessage(data);
      cityInput.value = '';
      setStatus('');
      refreshMetrics();
    }).catch(function (err) {
      appendSystemMessage('Pesan gagal dikirim: ' + describeError(err) + '.');
      setStatus('Gagal mengirim pesan. Coba lagi.');
      if (!messageInput.value.trim()) {
        messageInput.value = trimmed;
      }
      messageInput.focus();
    }).finally(function () {
      busy = false;
      setBusyUI(false);
      log.removeAttribute('aria-busy');
    });
  }

  function appendTile(grid, label, value, wide) {
    var tile = el('div', 'tile' + (wide ? ' tile--wide' : ''));
    tile.append(el('dt', null, label));
    tile.append(el('dd', null, value));
    grid.append(tile);
  }

  function renderMetrics(src) {
    metricsEl.textContent = '';

    var grid = el('dl', 'metrics__grid');
    appendTile(grid, 'Sesi', formatCount(src.sessions), true);
    appendTile(grid, 'Pertanyaan', formatCount(src.questions), false);
    appendTile(grid, 'Kecocokan produk', formatCount(src.product_matches), false);
    appendTile(grid, 'Tautan checkout', formatCount(src.checkout_links), false);
    appendTile(grid, 'Handoff', formatCount(src.handoffs), false);
    metricsEl.append(grid);

    var rates = el('dl', 'rates');
    [
      ['Rasio tautan checkout', formatRate(src.checkout_link_rate)],
      ['Rasio handoff', formatRate(src.handoff_rate)]
    ].forEach(function (pair) {
      var row = el('div', 'rate');
      row.append(el('dt', null, pair[0]));
      row.append(el('dd', null, pair[1]));
      rates.append(row);
    });
    metricsEl.append(rates);
  }

  function renderMetricsUnavailable() {
    metricsEl.textContent = '';
    var box = el('div', 'metrics__unavailable');
    box.append(el('p', 'metrics__alert', 'Metrics unavailable'));
    box.append(el('p', 'metrics__note', 'GET /api/metrics gagal. Angka tidak ditampilkan agar tidak menyesatkan.'));
    var retry = el('button', 'retry', 'Coba lagi');
    retry.type = 'button';
    retry.addEventListener('click', function () {
      metricsEl.textContent = '';
      metricsEl.append(el('p', 'metrics__note', 'Memuat metrik…'));
      refreshMetrics();
    });
    box.append(retry);
    metricsEl.append(box);
  }

  function refreshMetrics() {
    var seq = ++metricsSeq;
    return fetchJson(API.metrics, { method: 'GET' }).then(function (data) {
      if (seq !== metricsSeq) {
        return;
      }
      var src = data.metrics && typeof data.metrics === 'object' ? data.metrics : data;
      renderMetrics(src);
      if (metricsStatus) {
        metricsStatus.textContent = 'Metrik diperbarui.';
      }
    }).catch(function () {
      if (seq !== metricsSeq) {
        return;
      }
      renderMetricsUnavailable();
      if (metricsStatus) {
        metricsStatus.textContent = 'Metrik tidak tersedia.';
      }
    });
  }

  form.addEventListener('submit', function (event) {
    event.preventDefault();
    sendMessage(messageInput.value);
  });

  chips.forEach(function (chip) {
    chip.addEventListener('click', function () {
      var prompt = chip.getAttribute('data-prompt') || chip.textContent || '';
      sendMessage(prompt);
    });
  });

  messageInput.addEventListener('input', function () {
    if (!busy && formStatus && formStatus.textContent && formStatus.textContent !== 'Pandu sedang menyusun jawaban…') {
      setStatus('');
    }
  });

  refreshMetrics();
})();
