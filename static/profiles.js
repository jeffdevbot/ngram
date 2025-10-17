(function () {
  const supabaseClient = window.sb ?? (typeof sb !== "undefined" ? sb : null);
  if (!supabaseClient) {
    console.error("Supabase client not found");
    return;
  }

  const client = supabaseClient;

  const state = {
    session: null,
    profiles: [],
    selectedId: null,
    selectedProfile: null,
    loadingList: false,
    saving: false,
  };

  const el = {
    list: document.getElementById("profiles-list"),
    listEmpty: document.getElementById("profiles-empty"),
    listError: document.getElementById("profiles-error"),
    search: document.getElementById("profiles-search"),
    main: document.getElementById("main-content"),
    brand: document.getElementById("brand-name"),
    notes: document.getElementById("notes"),
    meta: document.getElementById("profile-meta"),
    form: document.getElementById("profile-form"),
    btnSave: document.getElementById("btn-save"),
    btnNew: document.getElementById("btn-new"),
    btnDelete: document.getElementById("btn-delete"),
    toast: document.getElementById("toast"),
  };

  function showToast(message, variant = "info") {
    if (!el.toast) {
      alert(message);
      return;
    }
    el.toast.textContent = message;
    el.toast.dataset.variant = variant;
    el.toast.classList.add("show");
    clearTimeout(showToast._timer);
    showToast._timer = setTimeout(() => {
      el.toast.classList.remove("show");
      el.toast.removeAttribute("data-variant");
    }, 3200);
  }

  function formatDate(iso) {
    if (!iso) return "";
    try {
      return new Date(iso).toLocaleString();
    } catch (err) {
      return iso;
    }
  }

  class TagInput {
    constructor({ listEl, inputEl, addBtn, hiddenEl }) {
      this.listEl = listEl;
      this.inputEl = inputEl;
      this.addBtn = addBtn;
      this.hiddenEl = hiddenEl;
      this.values = [];

      this.addBtn?.addEventListener("click", () => this.commit());
      this.inputEl?.addEventListener("keydown", (evt) => {
        if (evt.key === "Enter" || evt.key === ",") {
          evt.preventDefault();
          this.commit();
        } else if (evt.key === "Backspace" && !this.inputEl.value && this.values.length) {
          evt.preventDefault();
          this.values.pop();
          this.render();
        }
      });

      this.listEl?.addEventListener("click", (evt) => {
        const btn = evt.target.closest("button[data-index]");
        if (!btn) return;
        const idx = Number.parseInt(btn.dataset.index, 10);
        if (Number.isNaN(idx)) return;
        this.values.splice(idx, 1);
        this.render();
      });

      this.render();
    }

    commit() {
      if (!this.inputEl) return;
      const raw = this.inputEl.value.trim();
      if (!raw) return;
      const segments = raw.split(",").map((s) => s.trim()).filter(Boolean);
      let changed = false;
      for (const segment of segments) {
        if (!segment) continue;
        if (!this.values.includes(segment)) {
          this.values.push(segment);
          changed = true;
        }
      }
      if (changed) {
        this.render();
      }
      this.inputEl.value = "";
    }

    setValues(values) {
      if (!Array.isArray(values)) {
        this.values = [];
      } else {
        this.values = values.filter((value) => typeof value === "string" && value.trim()).map((value) => value.trim());
      }
      this.render();
    }

    getValues() {
      return [...this.values];
    }

    clear() {
      this.values = [];
      if (this.inputEl) this.inputEl.value = "";
      this.render();
    }

    render() {
      if (this.hiddenEl) {
        this.hiddenEl.value = JSON.stringify(this.values);
      }
      if (!this.listEl) return;
      this.listEl.innerHTML = "";
      if (!this.values.length) {
        this.listEl.classList.add("is-empty");
        return;
      }
      this.listEl.classList.remove("is-empty");
      this.values.forEach((value, index) => {
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = "tag-chip";
        btn.dataset.index = String(index);
        btn.innerHTML = `<span>${escapeHtml(value)}</span><span aria-hidden="true">&times;</span>`;
        btn.setAttribute("aria-label", `Remove ${value}`);
        this.listEl.appendChild(btn);
      });
    }
  }

  function escapeHtml(str) {
    return str
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  const tagInputs = {
    competitor_brands: new TagInput({
      listEl: document.getElementById("competitor-tags"),
      inputEl: document.getElementById("competitor-input"),
      addBtn: document.querySelector('[data-target="competitor_brands"]'),
      hiddenEl: document.getElementById("competitor-hidden"),
    }),
    product_uses: new TagInput({
      listEl: document.getElementById("uses-tags"),
      inputEl: document.getElementById("uses-input"),
      addBtn: document.querySelector('[data-target="product_uses"]'),
      hiddenEl: document.getElementById("uses-hidden"),
    }),
    auto_negate_terms: new TagInput({
      listEl: document.getElementById("negate-tags"),
      inputEl: document.getElementById("negate-input"),
      addBtn: document.querySelector('[data-target="auto_negate_terms"]'),
      hiddenEl: document.getElementById("negate-hidden"),
    }),
  };

  function resetForm() {
    state.selectedId = null;
    state.selectedProfile = null;
    el.form?.reset();
    Object.values(tagInputs).forEach((tag) => tag.clear());
    el.meta.textContent = "";
    el.btnDelete.disabled = true;
    el.brand?.focus();
  }

  function setFormDisabled(disabled) {
    [el.btnSave, el.btnNew, el.btnDelete].forEach((btn) => {
      if (!btn) return;
      btn.disabled = disabled || (btn === el.btnDelete && !state.selectedId);
    });
    if (el.btnSave) {
      el.btnSave.setAttribute("aria-busy", disabled ? "true" : "false");
    }
  }

  function renderProfilesList() {
    if (!el.list) return;
    el.list.innerHTML = "";

    const term = (el.search?.value || "").toLowerCase().trim();
    const items = !term
      ? state.profiles
      : state.profiles.filter((item) => item.brand_name.toLowerCase().includes(term));

    if (!items.length) {
      el.listEmpty.hidden = false;
      el.listEmpty.textContent = state.loadingList ? "Loading…" : term ? "No brands match your search." : "No client profiles yet.";
      return;
    }

    el.listEmpty.hidden = true;
    items.forEach((item) => {
      const button = document.createElement("button");
      button.type = "button";
      button.className = "profiles-list-item";
      if (item.id === state.selectedId) {
        button.classList.add("is-selected");
      }
      button.dataset.id = item.id;
      button.innerHTML = `<span class="profiles-list-brand">${escapeHtml(item.brand_name)}</span>`;
      if (item.updated_at) {
        const subtitle = document.createElement("span");
        subtitle.className = "profiles-list-updated";
        subtitle.textContent = formatDate(item.updated_at);
        button.appendChild(subtitle);
      }
      button.addEventListener("click", () => loadProfile(item.id));
      el.list.appendChild(button);
    });
  }

  function setListError(message) {
    if (!el.listError) return;
    if (message) {
      el.listError.hidden = false;
      el.listError.textContent = message;
    } else {
      el.listError.hidden = true;
      el.listError.textContent = "";
    }
  }

  async function fetchProfiles() {
    if (!state.session) {
      state.profiles = [];
      renderProfilesList();
      return;
    }
    state.loadingList = true;
    renderProfilesList();
    setListError("");
    const { data, error } = await client
      .from("client_profiles")
      .select("id, brand_name, updated_at")
      .order("brand_name");
    state.loadingList = false;

    if (error) {
      console.error("Failed to load profiles", error);
      state.profiles = [];
      renderProfilesList();
      setListError(error.message || "Failed to load client profiles.");
      if (error.message?.toLowerCase().includes("anonymous")) {
        showToast("Authentication required", "error");
      }
      return;
    }

    state.profiles = data || [];
    renderProfilesList();
    if (state.selectedId) {
      const exists = state.profiles.some((profile) => profile.id === state.selectedId);
      if (!exists) {
        resetForm();
      }
    }
  }

  async function loadProfile(id) {
    if (!id || !state.session) return;
    if (state.saving) return;
    setFormDisabled(true);
    try {
      const { data, error } = await client
        .from("client_profiles")
        .select("id, brand_name, competitor_brands, product_uses, auto_negate_terms, notes, updated_by, updated_at")
        .eq("id", id)
        .maybeSingle();

      if (error) {
        throw error;
      }
      if (!data) {
        showToast("Profile not found", "error");
        await fetchProfiles();
        resetForm();
        return;
      }

      state.selectedId = data.id;
      state.selectedProfile = data;
      if (el.brand) el.brand.value = data.brand_name || "";
      if (el.notes) el.notes.value = data.notes || "";
      tagInputs.competitor_brands.setValues(data.competitor_brands || []);
      tagInputs.product_uses.setValues(data.product_uses || []);
      tagInputs.auto_negate_terms.setValues(data.auto_negate_terms || []);
      el.meta.textContent = data.updated_at
        ? `Last updated by ${data.updated_by || "unknown"} on ${formatDate(data.updated_at)}`
        : "";
      el.btnDelete.disabled = false;
      state.profiles = state.profiles.map((profile) => (profile.id === data.id ? { ...profile, ...data } : profile));
      renderProfilesList();
    } catch (error) {
      console.error("Failed to load profile", error);
      showToast(error.message || "Failed to load profile", "error");
    } finally {
      setFormDisabled(false);
    }
  }

  function getPayload() {
    const brandName = el.brand?.value?.trim() || "";
    if (!brandName) {
      throw new Error("Brand name is required.");
    }

    return {
      brand_name: brandName,
      competitor_brands: tagInputs.competitor_brands.getValues(),
      product_uses: tagInputs.product_uses.getValues(),
      auto_negate_terms: tagInputs.auto_negate_terms.getValues(),
      notes: el.notes?.value?.trim() || null,
      updated_by: state.session?.user?.email || null,
    };
  }

  async function saveProfile() {
    if (!state.session) {
      showToast("Please sign in", "error");
      return;
    }

    let payload;
    try {
      payload = getPayload();
    } catch (err) {
      showToast(err.message, "error");
      if (el.brand) el.brand.focus();
      return;
    }

    setFormDisabled(true);
    state.saving = true;

    try {
      let targetId = state.selectedId;
      let result;

      if (targetId) {
        const response = await client
          .from("client_profiles")
          .update(payload)
          .eq("id", targetId)
          .select()
          .single();
        if (response.error) throw response.error;
        result = response.data;
      } else {
        const lookup = await client
          .from("client_profiles")
          .select("id")
          .eq("brand_name", payload.brand_name)
          .maybeSingle();
        if (lookup.error && lookup.error.code !== "PGRST116") {
          throw lookup.error;
        }
        if (lookup.data?.id) {
          targetId = lookup.data.id;
          const response = await client
            .from("client_profiles")
            .update(payload)
            .eq("id", targetId)
            .select()
            .single();
          if (response.error) throw response.error;
          result = response.data;
        } else {
          const response = await client
            .from("client_profiles")
            .insert(payload)
            .select()
            .single();
          if (response.error) throw response.error;
          result = response.data;
          targetId = result.id;
        }
      }

      state.selectedId = targetId;
      state.selectedProfile = result;
      showToast("Saved", "success");
      await fetchProfiles();
      if (targetId) {
        await loadProfile(targetId);
      }
    } catch (error) {
      console.error("Failed to save profile", error);
      if (error?.message?.toLowerCase().includes("duplicate")) {
        showToast("Brand already exists. Use a different name.", "error");
      } else {
        showToast(error.message || "Failed to save profile", "error");
      }
    } finally {
      state.saving = false;
      setFormDisabled(false);
    }
  }

  async function deleteProfile() {
    if (!state.session || !state.selectedId) return;
    const confirmed = window.confirm("Delete this client profile? This cannot be undone.");
    if (!confirmed) return;

    setFormDisabled(true);
    try {
      const { error } = await client
        .from("client_profiles")
        .delete()
        .eq("id", state.selectedId);
      if (error) throw error;
      showToast("Profile deleted", "success");
      resetForm();
      await fetchProfiles();
    } catch (error) {
      console.error("Failed to delete profile", error);
      showToast(error.message || "Failed to delete profile", "error");
    } finally {
      setFormDisabled(false);
    }
  }

  function handleSessionChange(session) {
    state.session = session || null;
    if (el.main) {
      el.main.style.display = state.session ? "grid" : "none";
    }
    if (!state.session) {
      resetForm();
      setListError("");
      state.profiles = [];
      renderProfilesList();
      return;
    }
    fetchProfiles();
  }

  if (el.btnSave) {
    el.btnSave.addEventListener("click", () => {
      if (el.btnSave.disabled) return;
      saveProfile();
    });
  }
  if (el.btnNew) {
    el.btnNew.addEventListener("click", () => {
      if (el.btnNew.disabled) return;
      resetForm();
      renderProfilesList();
    });
  }
  if (el.btnDelete) {
    el.btnDelete.addEventListener("click", () => {
      if (el.btnDelete.disabled) return;
      deleteProfile();
    });
  }
  if (el.search) {
    el.search.addEventListener("input", () => {
      renderProfilesList();
    });
  }

  document.addEventListener("auth-state-change", (event) => {
    handleSessionChange(event.detail?.session || null);
  });

  client.auth
    .getSession()
    .then(({ data: { session } }) => {
      handleSessionChange(session || null);
    })
    .catch((error) => {
      console.error("Failed to check auth session", error);
      handleSessionChange(null);
    });
})();
