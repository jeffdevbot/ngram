// profiles.js
(() => {
  const sb =
    window.sb ||
    window.supabase.createClient(window.SUPABASE_URL, window.SUPABASE_ANON_KEY);

  // Elements
  const listEl = document.getElementById('profiles-list');
  const searchEl = document.getElementById('profiles-search');
  const brandEl = document.getElementById('brand_name');
  const notesEl = document.getElementById('notes');
  const formEl = document.getElementById('profile-form');

  // Tag inputs
  initTagInput('competitor', 'competitor_brands_json');
  initTagInput('product_use', 'product_uses_json');
  initTagInput('auto_term', 'auto_negate_terms_json');

  const btnSave = document.getElementById('btn-save');
  const btnNew = document.getElementById('btn-new');
  const btnDelete = document.getElementById('btn-delete');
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

  // Session + boot
  (async () => {
    const r = await sb.auth.getSession();
    session = r.data.session;
    if (!session) return;

    bindEvents();
    await refreshList();
    clearForm();
  })();

  function bindEvents() {
    if (btnSave) btnSave.onclick = onSave;
    if (btnNew) btnNew.onclick = clearForm;
    if (btnDelete) btnDelete.onclick = onDelete;
    if (formEl) formEl.addEventListener('submit', (evt) => evt.preventDefault());

    if (searchEl) {
      searchEl.addEventListener('input', renderList);
    }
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
    return {
      brand_name: (brandEl?.value || '').trim(),
      competitor_brands: getArray('competitor_brands_json'),
      product_uses: getArray('product_uses_json'),
      auto_negate_terms: getArray('auto_negate_terms_json'),
      notes: notesEl?.value || '',
      updated_by: session?.user?.email || null,
    };
  }

  function writeForm(row = {}) {
    if (brandEl) brandEl.value = row.brand_name || '';
    setArray('competitor_brands_json', row.competitor_brands || []);
    setArray('product_uses_json', row.product_uses || []);
    setArray('auto_negate_terms_json', row.auto_negate_terms || []);
    if (notesEl) notesEl.value = row.notes || '';
    if (lastUpd) {
      lastUpd.textContent =
        row.updated_at && row.updated_by
          ? `Last updated by ${row.updated_by} on ${new Date(
              row.updated_at,
            ).toLocaleString()}`
          : '';
    }
    renderChips();
  }

  async function refreshList() {
    const { data, error } = await sb
      .from('client_profiles')
      .select('id, brand_name, updated_at')
      .order('brand_name', { ascending: true });

    if (error) {
      console.error(error);
      toast('Load failed');
      return;
    }
    allProfiles = data || [];
    renderList();
  }

  function renderList() {
    if (!listEl) return;
    const q = (searchEl?.value || '').toLowerCase();
    const rows = allProfiles.filter((r) =>
      (r.brand_name || '').toLowerCase().includes(q),
    );
    listEl.innerHTML =
      rows
        .map(
          (r) => `
      <button class="list-item" data-id="${r.id}" style="display:block; width:100%; text-align:left; padding:8px 10px; border:1px solid #eee; border-radius:8px; margin-bottom:6px">
        ${r.brand_name || 'Untitled'}
      </button>
    `,
        )
        .join('') ||
      `<div style="color:#98a2b3">No client profiles yet.</div>`;

    listEl.querySelectorAll('[data-id]').forEach((btn) => {
      btn.onclick = async () => {
        const id = btn.getAttribute('data-id');
        const row = allProfiles.find((x) => String(x.id) === String(id));
        if (!row) return;
        currentId = row.id;
        if (btnDelete) btnDelete.disabled = false;
        const fresh = await fetchOne(row.id);
        writeForm(fresh);
      };
    });
  }

  async function fetchOne(id) {
    const { data, error } = await sb
      .from('client_profiles')
      .select('*')
      .eq('id', id)
      .single();
    if (error) {
      console.error(error);
      toast('Load failed');
      return {};
    }
    return data;
  }

  function clearForm() {
    currentId = null;
    if (btnDelete) btnDelete.disabled = true;
    writeForm({
      brand_name: '',
      competitor_brands: [],
      product_uses: [],
      auto_negate_terms: [],
      notes: '',
      updated_at: null,
      updated_by: null,
    });
  }

  function disableActions(disabled) {
    [btnSave, btnNew, btnDelete].forEach((b) => {
      if (!b) return;
      if (b === btnDelete) {
        b.disabled = disabled || !currentId;
      } else {
        b.disabled = !!disabled;
      }
    });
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
        currentId = existing.data.id;
      } else {
        ({ data, error } = await sb
          .from('client_profiles')
          .insert(payload)
          .select()
          .single());
        currentId = data?.id || null;
      }
    }

    if (error) {
      console.error(error);
      toast('Save failed');
      disableActions(false);
      return;
    }

    toast('Saved');
    await refreshList();
    if (currentId) {
      const fresh = await fetchOne(currentId);
      writeForm(fresh);
      if (btnDelete) btnDelete.disabled = false;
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
      console.error(error);
      toast('Delete failed');
      disableActions(false);
      return;
    }
    toast('Deleted');
    await refreshList();
    clearForm();
    disableActions(false);
  }

  // ----- Minimal tag input helpers -----
  function initTagInput(prefix, hiddenId) {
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
    }
    function remove(val) {
      const arr = getArray(hiddenId).filter((x) => x !== val);
      setArray(hiddenId, arr);
      render();
    }
    function render() {
      if (!chips) return;
      const arr = getArray(hiddenId);
      chips.innerHTML =
        arr
          .map(
            (x) => `
        <span class="chip" style="display:inline-flex; align-items:center; gap:6px; background:#eef2ff; border-radius:999px; padding:4px 8px; margin:3px">
          ${x}
          <button aria-label="remove" data-val="${x}" style="border:none;background:transparent;cursor:pointer">×</button>
        </span>`,
          )
          .join('') || `<div style="color:#98a2b3">No entries yet</div>`;
      chips.querySelectorAll('button[data-val]').forEach((b) => {
        b.onclick = () => remove(b.getAttribute('data-val'));
      });
    }
    input?.addEventListener('keydown', (e) => {
      if (e.key === 'Enter') {
        e.preventDefault();
        add();
      }
    });
    addBtn?.addEventListener('click', add);
    render();

    input?.closest('form')?.addEventListener('reset', render);
    if (chips) chips._render = render;
  }

  function renderChips() {
    ['competitor', 'product_use', 'auto_term'].forEach((p) => {
      const chips = document.getElementById(`${p}_chips`);
      if (chips && typeof chips._render === 'function') chips._render();
    });
  }
})();
