// profiles.js
(() => {
  const sb =
    window.sb ||
    window.supabase.createClient(window.SUPABASE_URL, window.SUPABASE_ANON_KEY);

  // Elements
  const selectEl = document.getElementById('profile-select');
  const brandEl = document.getElementById('brand_name');
  const notesEl = document.getElementById('notes');
  const brandVariationsField = document.getElementById('brand-variations-field');
  const formEl = document.getElementById('profile-form');

  // Tag inputs
  const tagControls = {};
  tagControls.competitor = initTagInput('competitor', 'competitor_brands_json', {
    emptyLabel: 'No competitor brands yet.',
  });
  tagControls.product_use = initTagInput('product_use', 'product_uses_json', {
    emptyLabel: 'No product uses yet.',
  });
  tagControls.auto_term = initTagInput('auto_term', 'auto_negate_terms_json', {
    emptyLabel: 'No terms yet.',
  });
  tagControls.brand_variation = initTagInput('brand_variation', 'brand_variations_json', {
    emptyLabel: 'No variations yet.',
  });

  const btnSave = document.getElementById('btn-save');
  const btnFormNew = document.getElementById('btn-new');
  const btnDelete = document.getElementById('btn-delete');
  const btnNew = document.getElementById('btn-create-empty');
  const lastUpd = document.getElementById('last-updated');

  const toast = (msg) => {
    const t = document.getElementById('toast');
    if (!t) return;
    t.textContent = msg;
    t.style.display = 'block';
    clearTimeout(toast._timer);
    toast._timer = setTimeout(() => {
      t.style.display = 'none';
    }, 1800);
  };

  let session = null;
  let currentId = null;
  let allProfiles = [];
  let isDirty = false;
  let brandVariationsKnown = false;
  let brandVariationsVisible = false;
  let brandVariationsWarned = false;
  let brandVariationsProbed = false;

  setBrandVariationsVisible(false);

  function setDirty(val) {
    isDirty = !!val;
  }

  function markDirty() {
    setDirty(true);
  }

  // ---------- BOOT ----------
  (async () => {
    try {
      const r = await sb.auth.getSession();
      session = r.data.session;
      if (!session) return;

      const emailEl = document.getElementById('user-email');
      if (emailEl) emailEl.textContent = session.user?.email || '';

      bindEvents();

      await refreshProfiles(); // <-- populate dropdown
      clearForm(); // keep blank on load
    } catch (e) {
      console.error('[profiles] boot error', e);
      toast('Init failed');
    }
  })();

  function bindEvents() {
    if (btnSave) btnSave.onclick = onSave;
    if (btnFormNew)
      btnFormNew.onclick = (evt) => {
        evt?.preventDefault?.();
        currentId = null;
        clearForm();
        if (selectEl) selectEl.value = '';
        if (btnDelete) btnDelete.disabled = true;
      };
    if (btnDelete) btnDelete.onclick = onDelete;

    if (btnNew)
      btnNew.onclick = () => {
        currentId = null;
        clearForm();
        if (selectEl) selectEl.value = '';
        if (btnDelete) btnDelete.disabled = true;
      };

    if (selectEl)
      selectEl.onchange = async () => {
        const id = selectEl.value;
        if (!id) {
          currentId = null;
          clearForm();
          if (btnDelete) btnDelete.disabled = true;
          return;
        }
        currentId = id;
        if (btnDelete) btnDelete.disabled = false;
        const row = await fetchOne(id);
        writeForm(row, { fromServer: true });
      };
    if (formEl) formEl.addEventListener('submit', (evt) => evt.preventDefault());
    if (formEl) {
      formEl.addEventListener('input', markDirty, true);
      formEl.addEventListener('change', markDirty, true);
    }

    window.addEventListener('keydown', (evt) => {
      const key = evt.key.toLowerCase();
      if ((evt.metaKey || evt.ctrlKey) && key === 's') {
        evt.preventDefault();
        onSave();
      }
      if ((evt.metaKey || evt.ctrlKey) && key === 'k') {
        evt.preventDefault();
        selectEl?.focus({ preventScroll: true });
        selectEl?.showPicker?.();
      }
    });

    window.addEventListener('beforeunload', (evt) => {
      if (!isDirty) return;
      evt.preventDefault();
      evt.returnValue = '';
    });
  }

  function getArray(id) {
    try {
      return JSON.parse(document.getElementById(id)?.value || '[]');
    } catch (err) {
      console.error('Failed to parse array for', id, err);
      return [];
    }
  }

  function setArray(id, arr) {
    const input = document.getElementById(id);
    if (input) {
      input.value = JSON.stringify(arr || []);
    }
  }

  function readForm() {
    const payload = {
      brand_name: (brandEl?.value || '').trim(),
      competitor_brands: getArray('competitor_brands_json'),
      product_uses: getArray('product_uses_json'),
      auto_negate_terms: getArray('auto_negate_terms_json'),
      notes: notesEl?.value || '',
      updated_by: session?.user?.email || null,
    };
    if (brandVariationsVisible) {
      payload.brand_variations = getArray('brand_variations_json');
    }
    return payload;
  }

  function writeForm(row = {}, options = {}) {
    const { fromServer = false } = options;
    if (brandEl) brandEl.value = row.brand_name || '';
    setArray('competitor_brands_json', row.competitor_brands || []);
    setArray('product_uses_json', row.product_uses || []);
    setArray('auto_negate_terms_json', row.auto_negate_terms || []);
    if (notesEl) notesEl.value = row.notes || '';
    handleBrandVariations(row, fromServer);
    if (lastUpd) {
      lastUpd.textContent =
        row.updated_at && row.updated_by
          ? `Last updated by ${row.updated_by} on ${new Date(
              row.updated_at,
            ).toLocaleString()}`
          : '';
    }
    renderChips();
    setDirty(false);
  }

  async function refreshProfiles() {
    console.log('[profiles] fetching dropdown options…');
    const { data, error } = await sb
      .from('client_profiles')
      .select('id, brand_name, updated_at')
      .order('brand_name', { ascending: true });

    if (error) {
      console.error('[profiles] select error', error);
      toast('Load failed');
      return;
    }

    allProfiles = data || [];
    console.log('[profiles] got', allProfiles.length, 'profiles');

    renderSelect();
    await ensureBrandVariationsProbe();
  }

  function renderSelect() {
    if (!selectEl) {
      console.warn('[profiles] selectEl not found');
      return;
    }
    const prev = currentId;
    selectEl.innerHTML =
      `<option value="">— Select a client —</option>` +
      allProfiles
        .map((r) => `<option value="${r.id}">${r.brand_name}</option>`)
        .join('');

    if (prev && allProfiles.some((r) => String(r.id) === String(prev))) {
      selectEl.value = prev;
      if (btnDelete) btnDelete.disabled = false;
    } else {
      selectEl.value = '';
      if (btnDelete) btnDelete.disabled = true;
    }
  }

  async function fetchOne(id) {
    const { data, error } = await sb
      .from('client_profiles')
      .select('*')
      .eq('id', id)
      .single();
    if (error) {
      console.error('[profiles] fetchOne error', error);
      toast('Load failed');
      return {};
    }
    return data;
  }

  function clearForm() {
    if (btnDelete) btnDelete.disabled = true;
    writeForm({
      brand_name: '',
      competitor_brands: [],
      product_uses: [],
      auto_negate_terms: [],
      notes: '',
      updated_at: null,
      updated_by: null,
      ...(brandVariationsKnown ? { brand_variations: [] } : {}),
    });
  }

  function disableActions(disabled) {
    [btnSave, btnFormNew, btnNew].forEach((b) => {
      if (!b) return;
      b.disabled = !!disabled;
    });
    if (btnDelete) {
      btnDelete.disabled = !!disabled || !currentId;
    }
  }

  async function onSave(evt) {
    evt?.preventDefault?.();
    const payload = readForm();
    if (!payload.brand_name) {
      toast('Brand name is required');
      return;
    }

    disableActions(true);
    let error;
    let data;

    if (currentId) {
      ({ data, error } = await sb
        .from('client_profiles')
        .update(payload)
        .eq('id', currentId)
        .select()
        .single());
    } else {
      const existing = await sb
        .from('client_profiles')
        .select('id')
        .eq('brand_name', payload.brand_name)
        .maybeSingle();
      if (existing?.data?.id) {
        ({ data, error } = await sb
          .from('client_profiles')
          .update(payload)
          .eq('id', existing.data.id)
          .select()
          .single());
        currentId = existing.data.id ? String(existing.data.id) : null;
      } else {
        ({ data, error } = await sb
          .from('client_profiles')
          .insert(payload)
          .select()
          .single());
        currentId = data?.id ? String(data.id) : null;
      }
    }

    if (currentId) currentId = String(currentId);

    if (error) {
      console.error('[profiles] save error', error);
      toast('Save failed');
      disableActions(false);
      return;
    }

    toast('Saved');
    await refreshProfiles();
    if (currentId && selectEl) selectEl.value = currentId;
    const fresh = currentId ? await fetchOne(currentId) : null;
    if (fresh) {
      writeForm(fresh, { fromServer: true });
      if (btnDelete) btnDelete.disabled = false;
    } else {
      currentId = null;
      if (selectEl) selectEl.value = '';
      clearForm();
    }
    disableActions(false);
  }

  async function onDelete(evt) {
    evt?.preventDefault?.();
    if (!currentId) return;
    if (!window.confirm('Delete this client profile?')) return;
    disableActions(true);
    const { error } = await sb
      .from('client_profiles')
      .delete()
      .eq('id', currentId);
    if (error) {
      console.error('[profiles] delete error', error);
      toast('Delete failed');
      disableActions(false);
      return;
    }
    toast('Deleted');
    await refreshProfiles();
    currentId = null;
    if (selectEl) selectEl.value = '';
    clearForm();
    disableActions(false);
  }

  // ----- Minimal tag input helpers -----
  function initTagInput(prefix, hiddenId, options = {}) {
    const { emptyLabel = 'No entries yet.' } = options;
    const input = document.getElementById(`${prefix}_input`);
    const addBtn = document.getElementById(`${prefix}_add`);
    const chips = document.getElementById(`${prefix}_chips`);
    setArray(hiddenId, getArray(hiddenId));

    function add() {
      const v = (input?.value || '').trim();
      if (!v) return;
      const arr = getArray(hiddenId);
      if (!arr.includes(v)) arr.push(v);
      setArray(hiddenId, arr);
      if (input) input.value = '';
      render();
      markDirty();
    }
    function remove(val) {
      const arr = getArray(hiddenId).filter((x) => x !== val);
      setArray(hiddenId, arr);
      render();
      markDirty();
    }
    function render() {
      if (!chips) return;
      const arr = getArray(hiddenId);
      if (!arr.length) {
        chips.innerHTML = `<span class="text-xs text-neutral-400">${emptyLabel}</span>`;
      } else {
        chips.innerHTML = arr
          .map((x) => {
            const safe = escapeHtml(x);
            const encoded = encodeURIComponent(x);
            return `
              <span class="inline-flex items-center rounded-full border px-2.5 py-0.5 text-xs text-neutral-700 bg-neutral-50">
                <span>${safe}</span>
                <button type="button" class="ml-1 inline-flex items-center justify-center rounded-full px-1 text-xs text-neutral-500 hover:text-neutral-900" aria-label="Remove ${safe}" data-val="${encoded}">×</button>
              </span>
            `;
          })
          .join('');
      }
      chips.querySelectorAll('button[data-val]').forEach((b) => {
        b.onclick = () => {
          const encoded = b.getAttribute('data-val');
          remove(encoded ? decodeURIComponent(encoded) : encoded);
        };
      });
    }
    input?.addEventListener('keydown', (e) => {
      if (e.key === 'Enter') {
        e.preventDefault();
        add();
      }
    });
    input?.addEventListener('input', markDirty);
    addBtn?.addEventListener('click', add);
    render();

    input?.closest('form')?.addEventListener('reset', render);
    if (chips) chips._render = render;
    return {
      setDisabled(disabled) {
        if (input) input.disabled = !!disabled;
        if (addBtn) addBtn.disabled = !!disabled;
      },
      render,
    };
  }

  function renderChips() {
    ['competitor', 'product_use', 'auto_term', 'brand_variation'].forEach((p) => {
      const chips = document.getElementById(`${p}_chips`);
      if (chips && typeof chips._render === 'function') chips._render();
    });
  }

  function handleBrandVariations(row, fromServer) {
    const hasKey = Object.prototype.hasOwnProperty.call(row, 'brand_variations');
    if (hasKey) {
      brandVariationsKnown = true;
      setBrandVariationsVisible(true);
      setArray('brand_variations_json', row.brand_variations || []);
    } else if (brandVariationsKnown) {
      setBrandVariationsVisible(true);
      setArray('brand_variations_json', row.brand_variations || []);
    } else {
      brandVariationsKnown = false;
      setBrandVariationsVisible(false);
      if (fromServer) warnBrandVariationsMissing();
    }
    if (brandVariationsVisible) {
      const chips = document.getElementById('brand_variation_chips');
      chips?._render?.();
    }
  }

  function setBrandVariationsVisible(visible) {
    brandVariationsVisible = !!visible;
    if (!brandVariationsField) return;
    brandVariationsField.classList.toggle('hidden', !visible);
    if (!visible) {
      brandVariationsField.setAttribute('aria-hidden', 'true');
      setArray('brand_variations_json', []);
    } else {
      brandVariationsField.removeAttribute('aria-hidden');
    }
    tagControls.brand_variation?.setDisabled(!visible);
  }

  async function ensureBrandVariationsProbe() {
    if (brandVariationsProbed) return;
    brandVariationsProbed = true;
    try {
      const { error } = await sb
        .from('client_profiles')
        .select('brand_variations')
        .limit(1);
      if (error) {
        console.debug('[profiles] brand_variations probe error', error);
        brandVariationsKnown = false;
        setBrandVariationsVisible(false);
        warnBrandVariationsMissing();
        return;
      }
      brandVariationsKnown = true;
      setBrandVariationsVisible(true);
      renderChips();
    } catch (err) {
      console.debug('[profiles] brand_variations probe threw', err);
    }
  }

  function warnBrandVariationsMissing() {
    if (brandVariationsWarned) return;
    console.warn('brand_variations not present; field hidden');
    brandVariationsWarned = true;
  }

  function escapeHtml(str) {
    return String(str)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#39;');
  }
})();
