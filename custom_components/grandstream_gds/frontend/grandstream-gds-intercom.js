window.grandstreamGdsFrontendVersion = "54";

async function loadGrandstreamCardHelpers() {
  if (typeof window.loadCardHelpers === "function") return window.loadCardHelpers();
  if (!window.grandstreamGdsCardHelpersLoading) {
    window.grandstreamGdsCardHelpersLoading = (async () => {
      await customElements.whenDefined("partial-panel-resolver");
      const resolver = document.createElement("partial-panel-resolver");
      const routeName = "grandstream-gds-lovelace-loader";
      const routes = resolver._getRoutes?.([
        { component_name: "lovelace", url_path: routeName },
      ]);
      await routes?.routes?.[routeName]?.load?.();
      for (let attempt = 0; attempt < 100; attempt += 1) {
        if (typeof window.loadCardHelpers === "function") return window.loadCardHelpers();
        await new Promise((resolve) => window.setTimeout(resolve, 50));
      }
      throw new Error("Home Assistant card helpers did not become available");
    })().catch((error) => {
      window.grandstreamGdsCardHelpersLoading = null;
      throw error;
    });
  }
  return window.grandstreamGdsCardHelpersLoading;
}

class GrandstreamGdsIncomingCallPresenter {
  constructor() {
    this._cards = new Map();
    this._visibleCards = new Map();
    this._ownedCalls = new Set();
    this._unsubscribe = null;
    this._subscribing = false;
    this._connection = null;
    this._userId = null;
    this._hass = null;
    this._states = new Map();
    this._popup = null;
    this._popupCard = null;
    this._popupConfig = null;
    this._configuredConnection = null;
    this._configuredAt = 0;
    this._dashboardScanConnection = null;
    this._dashboardScanAt = 0;
    this._dashboardScanPromise = null;
    this._dashboardDiagnostics = { panels: [], loaded: [], errors: [], cards: [] };
    this._unsubscribeLovelace = null;
    this._routeSubscriptions = new Map();
    this._routeSignatures = new Map();
    this._presentationTimers = new Map();
    this._bootstrapTimer = window.setInterval(() => this._bootstrap(), 2000);
    this._bootstrap();
  }

  register(hass, config) {
    if (!hass?.connection || !config?.config_entry_id || !config?.ringing_entity) return;
    this._connect(hass);
    const path = this._safeViewPath(config.incoming_view_path || location.pathname);
    const key = config._integration_managed
      ? `integration:${config.config_entry_id}`
      : `card:${config.config_entry_id}:${path}`;
    this._cards.set(key, this._storedConfig(config, path));
    this._save();
    this._scheduleRouteSync();
  }

  registerVisible(element, config) {
    if (!element || !config || config._presentation_instance) return;
    this._visibleCards.set(element, config);
    this._scheduleRouteSync();
  }

  unregisterVisible(element) {
    this._visibleCards.delete(element);
    this._scheduleRouteSync();
  }

  setCallOwned(configEntryId, owned) {
    const changed = owned !== this._ownedCalls.has(configEntryId);
    if (!changed) return;
    if (owned) this._ownedCalls.add(configEntryId);
    else this._ownedCalls.delete(configEntryId);
    if (owned && this._popupConfig?.config_entry_id === configEntryId) {
      window.clearTimeout(this._popupTakenCloseTimer);
    }
    queueMicrotask(() => {
      for (const [element, config] of this._visibleCards) {
        if (element.isConnected && config.config_entry_id === configEntryId) element._updateState?.();
      }
      if (this._popupCard && this._popupConfig?.config_entry_id === configEntryId) this._popupCard._updateState?.();
    });
  }

  ownsCall(configEntryId) {
    return this._ownedCalls.has(configEntryId);
  }

  _bootstrap() {
    const hass = document.querySelector("home-assistant")?.hass;
    if (hass?.connection) this._connect(hass);
  }

  _connect(hass) {
    this._hass = hass;
    if (this._popupCard) this._popupCard.hass = hass;
    const userId = hass.user?.id || "anonymous";
    if (this._userId !== userId) {
      this._userId = userId;
      this._cards.clear();
      this._load();
    }
    if (this._connection === hass.connection && (this._unsubscribe || this._subscribing)) {
      this._loadIntegrationConfig(hass);
      this._discoverDashboardCards(hass);
      return;
    }
    if (this._unsubscribe) {
      try { this._unsubscribe(); } catch (_) {}
    }
    this._unsubscribe = null;
    this._connection = hass.connection;
    for (const unsubscribe of this._routeSubscriptions.values()) unsubscribe();
    this._routeSubscriptions.clear();
    this._routeSignatures.clear();
    this._subscribe(hass.connection);
    this._subscribeLovelace(hass.connection);
    this._loadIntegrationConfig(hass);
    this._discoverDashboardCards(hass, true);
  }

  _subscribeLovelace(connection) {
    if (this._unsubscribeLovelace) {
      try { this._unsubscribeLovelace(); } catch (_) {}
      this._unsubscribeLovelace = null;
    }
    connection.subscribeEvents(
      () => this._discoverDashboardCards(this._hass, true),
      "lovelace_updated",
    ).then((unsubscribe) => {
      if (this._connection === connection) this._unsubscribeLovelace = unsubscribe;
      else unsubscribe();
    }).catch(() => {});
  }

  async _discoverDashboardCards(hass, force = false) {
    if (!hass?.connection) return;
    if (!force && this._dashboardScanConnection === hass.connection && Date.now() - this._dashboardScanAt < 30000) return;
    if (this._dashboardScanPromise) return this._dashboardScanPromise;
    const connection = hass.connection;
    this._dashboardScanConnection = connection;
    this._dashboardScanAt = Date.now();
    this._dashboardScanPromise = (async () => {
      let websocketPanels = {};
      try {
        websocketPanels = await connection.sendMessagePromise({ type: "get_panels" }) || {};
      } catch (_) {}
      const panelCandidates = new Map();
      for (const [key, panel] of [
        ...Object.entries(hass.panels || {}),
        ...Object.entries(websocketPanels || {}),
      ]) {
        const urlPath = panel?.url_path || key;
        if (panel?.component_name === "lovelace" && urlPath) panelCandidates.set(urlPath, panel);
      }
      const panels = [...panelCandidates.entries()].map(([urlPath, panel]) => ({ ...panel, url_path: urlPath }));
      const discovered = new Map();
      const diagnostics = { panels: panels.map((panel) => panel.url_path), loaded: [], errors: [], cards: [] };
      await Promise.all(panels.map(async (panel) => {
        try {
          const dashboard = await connection.sendMessagePromise({
            type: "lovelace/config",
            url_path: panel.url_path,
            force: false,
          });
          diagnostics.loaded.push(panel.url_path);
          for (const [viewIndex, view] of (dashboard?.views || []).entries()) {
            const viewPath = view?.path || String(viewIndex);
            const path = this._safeViewPath(`/${panel.url_path}/${viewPath}`);
            this._findIntercomCards(view, (card, cardIndex) => {
              if (!card.config_entry_id) return;
              const config = this._storedConfig(
                { ...card, _dashboard_discovered: true },
                path,
              );
              discovered.set(
                `dashboard:${panel.url_path}:${viewPath}:${card.config_entry_id}:${cardIndex}`,
                config,
              );
              diagnostics.cards.push({
                dashboard: panel.url_path,
                view: viewPath,
                config_entry_id: card.config_entry_id,
                presentation: card.incoming_presentation || "none",
              });
            });
          }
        } catch (error) {
          diagnostics.errors.push({ dashboard: panel.url_path, error: String(error?.message || error) });
        }
      }));
      if (this._connection !== connection) return;
      this._dashboardDiagnostics = diagnostics;
      if (!diagnostics.loaded.length) this._dashboardScanAt = 0;
      for (const [key, config] of this._cards) {
        if (config._dashboard_discovered) this._cards.delete(key);
      }
      for (const [key, config] of discovered) this._cards.set(key, config);
      this._save();
      this._scheduleRouteSync();
    })().finally(() => { this._dashboardScanPromise = null; });
    return this._dashboardScanPromise;
  }

  diagnostics() {
    return {
      frontend_version: window.grandstreamGdsFrontendVersion,
      ...this._dashboardDiagnostics,
      stored_presentations: [...this._cards.values()].map((config) => ({
        config_entry_id: config.config_entry_id,
        path: config.incoming_view_path,
        presentation: config.incoming_presentation,
        source: config._integration_managed
          ? "integration"
          : config._dashboard_discovered ? "dashboard" : "rendered/local fallback",
      })),
    };
  }

  _findIntercomCards(value, callback, seen = new Set()) {
    if (!value || typeof value !== "object" || seen.has(value)) return;
    seen.add(value);
    if (value.type === "custom:grandstream-gds-intercom") callback(value, seen.size);
    for (const child of Object.values(value)) {
      if (child && typeof child === "object") this._findIntercomCards(child, callback, seen);
    }
  }

  async _loadIntegrationConfig(hass) {
    if (this._configuredConnection === hass.connection && Date.now() - this._configuredAt < 10000) return;
    this._configuredConnection = hass.connection;
    this._configuredAt = Date.now();
    try {
      const entries = await hass.connection.sendMessagePromise({ type: "grandstream_gds/list_entries" });
      if (this._connection !== hass.connection) return;
      const entryIds = new Set((entries || []).map((entry) => entry.config_entry_id));
      for (const [key, config] of this._cards) {
        if (config._integration_managed && entryIds.has(config.config_entry_id)) this._cards.delete(key);
      }
      for (const config of entries || []) {
        if (config.incoming_presentation === "popup") this.register(hass, { ...config, _integration_managed: true });
      }
      this._save();
      this._scheduleRouteSync();
    } catch (_) {
      if (this._configuredConnection === hass.connection) this._configuredConnection = null;
    }
  }

  _subscribe(connection) {
    if (!connection || this._subscribing) return;
    this._subscribing = true;
    connection.subscribeEvents((event) => this._stateChanged(event), "state_changed")
      .then((unsubscribe) => {
        if (this._connection === connection) this._unsubscribe = unsubscribe;
        else unsubscribe();
      })
      .catch(() => {})
      .finally(() => { this._subscribing = false; });
  }

  _storedConfig(config, path) {
    const presentation = config._integration_managed
      ? config.incoming_presentation
      : config.incoming_presentation === "navigate" ? "navigate" : "none";
    return { ...config, incoming_presentation: presentation || "none", incoming_view_path: path };
  }

  _safeViewPath(path) {
    try {
      const url = new URL(path, location.origin);
      return url.origin === location.origin ? url.pathname : location.pathname;
    } catch (_) {
      return location.pathname;
    }
  }

  _storageKey() { return `grandstream_gds_incoming_views:${this._userId}`; }

  _load() {
    try {
      const records = JSON.parse(localStorage.getItem(this._storageKey()) || "[]");
      for (const config of records) {
        if (!config?.config_entry_id || !config?.ringing_entity || !config?.incoming_view_path) continue;
        config.incoming_view_path = this._safeViewPath(config.incoming_view_path);
        if (config.incoming_presentation === "popup" && !config._integration_managed) {
          config.incoming_presentation = "none";
        }
        const key = config._integration_managed
          ? `integration:${config.config_entry_id}`
          : `card:${config.config_entry_id}:${config.incoming_view_path}`;
        this._cards.set(key, config);
      }
    } catch (_) {}
  }

  _save() {
    if (!this._userId) return;
    try { localStorage.setItem(this._storageKey(), JSON.stringify([...this._cards.values()])); }
    catch (_) {}
  }

  _scheduleRouteSync() {
    window.clearTimeout(this._routeSyncTimer);
    this._routeSyncTimer = window.setTimeout(() => this._syncClientRoutes(), 0);
  }

  async _syncClientRoutes() {
    const connection = this._connection;
    if (!connection) return;
    const routeConfigs = [
      ...[...this._cards.values()].filter(
        (config) => config._integration_managed || config.incoming_presentation === "navigate",
      ),
      ...[...this._visibleCards.entries()]
        .filter(([element]) => element.isConnected)
        .map(([, config]) => config),
    ];
    const grouped = new Map();
    for (const config of routeConfigs) {
      if (!config?.config_entry_id) continue;
      const numbers = Array.isArray(config.called_numbers)
        ? config.called_numbers.map(String).filter(Boolean)
        : String(config.called_numbers || "").split(",").map((value) => value.trim()).filter(Boolean);
      const item = grouped.get(config.config_entry_id) || { acceptsAll: false, numbers: new Set() };
      if (!numbers.length) item.acceptsAll = true;
      for (const number of numbers) item.numbers.add(number);
      grouped.set(config.config_entry_id, item);
    }
    for (const entryId of [...this._routeSubscriptions.keys()]) {
      if (grouped.has(entryId)) continue;
      this._routeSubscriptions.get(entryId)?.();
      this._routeSubscriptions.delete(entryId);
      this._routeSignatures.delete(entryId);
    }
    for (const [entryId, routes] of grouped) {
      const numbers = [...routes.numbers].sort();
      const signature = JSON.stringify([routes.acceptsAll, numbers]);
      if (this._routeSignatures.get(entryId) === signature) continue;
      this._routeSubscriptions.get(entryId)?.();
      this._routeSubscriptions.delete(entryId);
      this._routeSignatures.set(entryId, signature);
      try {
        const unsubscribe = await connection.subscribeMessage(
          () => {},
          {
            type: "grandstream_gds/register_client_routes",
            config_entry_id: entryId,
            client_id: this._getClientId(),
            accepts_all: routes.acceptsAll,
            called_numbers: numbers,
          },
        );
        if (this._connection === connection && this._routeSignatures.get(entryId) === signature) {
          this._routeSubscriptions.set(entryId, unsubscribe);
        } else {
          unsubscribe();
        }
      } catch (_) {
        if (this._routeSignatures.get(entryId) === signature) this._routeSignatures.delete(entryId);
      }
    }
  }

  _getClientId() {
    const key = "grandstream_gds_browser_client_id";
    try {
      let value = localStorage.getItem(key);
      if (!value) {
        value = globalThis.crypto?.randomUUID?.() || `browser-${Date.now()}-${Math.random().toString(16).slice(2)}`;
        localStorage.setItem(key, value);
      }
      return value;
    } catch (_) {
      return `session-${Date.now()}-${Math.random().toString(16).slice(2)}`;
    }
  }

  _stateChanged(event) {
    const entityId = event?.data?.entity_id;
    const state = event?.data?.new_state;
    if (!entityId) return;
    this._states.set(entityId, state);
    if (this._popupCard && this._hass) {
      this._popupCard.hass = { ...this._hass, states: { ...this._hass.states, [entityId]: state } };
    }
    for (const [element, config] of this._visibleCards) {
      if (!element.isConnected) {
        this._visibleCards.delete(element);
        continue;
      }
      if (entityId !== config.ringing_entity && entityId !== config.calling_entity) continue;
      const currentHass = element._hass || this._hass;
      if (currentHass) {
        element.hass = {
          ...currentHass,
          states: { ...currentHass.states, [entityId]: state },
        };
      }
    }
    const entityConfigs = [...this._cards.values()].filter(
      (config) => config.ringing_entity === entityId,
    );
    const ringingConfigs = entityConfigs.filter((config) => this._isRoutedHere(config, state));
    if (state?.state === "on" && ringingConfigs.length) {
      this._presentIncomingCall(ringingConfigs, state);
    } else if (state?.state !== "on") {
      for (const config of entityConfigs) this._cancelPresentationTimer(config.config_entry_id);
    }
    if (this._popupConfig && (entityId === this._popupConfig.ringing_entity || entityId === this._popupConfig.calling_entity)) {
      this._schedulePopupClose();
    }
    if (
      this._popupConfig
      && entityId === this._popupConfig.calling_entity
      && state?.state === "on"
    ) {
      this._schedulePopupTakenClose();
    }
  }

  _presentIncomingCall(configs, state) {
    const navigation = configs.find((config) => config.incoming_presentation === "navigate");
    const popup = configs.find((config) => config.incoming_presentation === "popup");
    const entryId = (popup || navigation)?.config_entry_id;
    if (!entryId) return;
    this._cancelPresentationTimer(entryId);

    const answeringCardVisible = popup && this._hasAnsweringCard(popup, state);
    if (navigation && !answeringCardVisible) this._navigate(navigation.incoming_view_path);
    if (!popup) return;
    if (!popup.popup_hide_when_card_visible) {
      this._openPopup(popup);
      return;
    }
    if (answeringCardVisible) {
      if (this._popupConfig?.config_entry_id === entryId) this._closePopup();
      return;
    }
    if (!navigation) {
      this._openPopup(popup);
      return;
    }

    // Lovelace navigation is asynchronous. Only suppress the global popup after
    // the target card is connected, laid out, and able to answer this call.
    const timer = window.setTimeout(() => {
      this._presentationTimers.delete(entryId);
      const ringing = this._states.get(popup.ringing_entity)?.state
        ?? this._hass?.states?.[popup.ringing_entity]?.state;
      if (ringing !== "on") return;
      if (this._hasAnsweringCard(popup, state)) {
        if (this._popupConfig?.config_entry_id === entryId) this._closePopup();
      } else {
        this._openPopup(popup);
      }
    }, 1500);
    this._presentationTimers.set(entryId, timer);
  }

  _cancelPresentationTimer(entryId) {
    const timer = this._presentationTimers.get(entryId);
    if (timer) window.clearTimeout(timer);
    this._presentationTimers.delete(entryId);
  }

  _isRoutedHere(config, state) {
    const allowed = Array.isArray(config.called_numbers)
      ? config.called_numbers.map(String)
      : String(config.called_numbers || "").split(",").map((value) => value.trim()).filter(Boolean);
    const called = state?.attributes?.called_number;
    return state?.attributes?.broadcast === true || !allowed.length || (called && allowed.includes(String(called)));
  }

  _hasAnsweringCard(popupConfig, state) {
    for (const [element, cardConfig] of this._visibleCards) {
      if (!element.isConnected) {
        this._visibleCards.delete(element);
        continue;
      }
      const style = getComputedStyle(element);
      const visible = element.getClientRects().length > 0 && style.display !== "none" && style.visibility !== "hidden";
      if (visible && cardConfig.config_entry_id === popupConfig.config_entry_id && this._isRoutedHere(cardConfig, state)) return true;
    }
    return false;
  }

  _navigate(path) {
    const safePath = this._safeViewPath(path);
    if (!safePath || (location.pathname === safePath && !location.search && !location.hash)) return;
    history.pushState(null, "", safePath);
    window.dispatchEvent(new CustomEvent("location-changed"));
  }

  _openPopup(config) {
    if (this._popup) return;
    const overlay = document.createElement("div");
    overlay.style.cssText = "position:fixed;inset:0;z-index:10000;background:rgba(0,0,0,.68);display:grid;place-items:center;padding:16px;box-sizing:border-box";
    const panel = document.createElement("div");
    panel.style.cssText = "position:relative;width:min(520px,100%);max-height:calc(100vh - 32px);overflow:auto";
    const close = document.createElement("button");
    close.type = "button";
    close.setAttribute("aria-label", "Fermer");
    close.textContent = "×";
    close.style.cssText = "position:absolute;z-index:2;right:8px;top:8px;width:36px;height:36px;border:0;border-radius:50%;font-size:28px;line-height:30px;color:white;background:rgba(0,0,0,.65);cursor:pointer";
    close.onclick = () => this._closePopup();
    const card = document.createElement("grandstream-gds-intercom");
    card.setConfig({ ...config, incoming_presentation: "none", _presentation_instance: true });
    card.hass = this._hass;
    panel.append(close, card);
    overlay.append(panel);
    document.body.append(overlay);
    this._popup = overlay;
    this._popupCard = card;
    this._popupConfig = config;
  }

  _schedulePopupClose() {
    window.clearTimeout(this._popupCloseTimer);
    this._popupCloseTimer = window.setTimeout(() => {
      if (!this._popupConfig) return;
      const ringing = this._states.get(this._popupConfig.ringing_entity)?.state
        ?? this._hass?.states?.[this._popupConfig.ringing_entity]?.state;
      const calling = this._states.get(this._popupConfig.calling_entity)?.state
        ?? this._hass?.states?.[this._popupConfig.calling_entity]?.state;
      if (ringing !== "on" && calling !== "on") this._closePopup();
    }, 800);
  }

  _schedulePopupTakenClose() {
    window.clearTimeout(this._popupTakenCloseTimer);
    this._popupTakenCloseTimer = window.setTimeout(() => {
      if (!this._popupConfig) return;
      const entryId = this._popupConfig.config_entry_id;
      const calling = this._states.get(this._popupConfig.calling_entity)?.state
        ?? this._hass?.states?.[this._popupConfig.calling_entity]?.state;
      if (calling === "on" && !this.ownsCall(entryId)) this._closePopup();
    }, 5000);
  }

  _closePopup() {
    window.clearTimeout(this._popupCloseTimer);
    window.clearTimeout(this._popupTakenCloseTimer);
    this._popup?.remove();
    this._popup = null;
    this._popupCard = null;
    this._popupConfig = null;
  }
}

window.grandstreamGdsIncomingCallPresenter ||= new GrandstreamGdsIncomingCallPresenter();

class GrandstreamGdsIntercom extends HTMLElement {
  static getConfigElement() { return document.createElement("grandstream-gds-intercom-editor"); }
  static getStubConfig() { return {}; }

  setConfig(config) {
    this.config = config;
    this._clientId = this._getClientId();
    this.attachShadow({ mode: "open" });
    this._muted = false;
    this._talking = false;
    this._nextPlayTime = 0;
    this._micSamples = [];
    this._ringtoneNodes = new Set();
    this._ringtoneBlocked = false;
    this._unlockRingtone = () => this._activateRingtoneAudio();
    document.addEventListener("pointerdown", this._unlockRingtone, { once: true });
    this._render();
  }

  set hass(hass) {
    this._hass = hass;
    if (!this.config?._presentation_instance) {
      window.grandstreamGdsIncomingCallPresenter.register(hass, this.config);
      window.grandstreamGdsIncomingCallPresenter.registerVisible(this, this.config);
    }
    if (this.shadowRoot) this._updateState();
  }

  connectedCallback() {
    if (this._hass && this.config && !this.config._presentation_instance) {
      window.grandstreamGdsIncomingCallPresenter.registerVisible(this, this.config);
    }
  }

  getCardSize() { return 6; }

  disconnectedCallback() {
    window.grandstreamGdsIncomingCallPresenter.unregisterVisible(this);
    this._stopAudio();
    this._stopRingtone();
    this._ringtoneContext?.close();
    this._ringtoneContext = null;
    document.removeEventListener("pointerdown", this._unlockRingtone);
  }

  _render() {
    this.shadowRoot.innerHTML = `
      <style>
        ha-card { overflow: hidden; }
        .camera { min-height: 220px; background: #111; }
        .camera.hidden { display:none; }
        .camera > * { display:block; width:100%; min-height:220px; }
        .status { padding: 12px 16px 4px; font-weight: 600; }
        .sound-unlock { margin:8px 16px 0; width:calc(100% - 32px); background:var(--warning-color,#f0a000); color:#111; }
        .controls { display:grid; grid-template-columns:repeat(3,1fr); gap:8px; padding:12px 16px 16px; }
        button { border:0; border-radius:18px; padding:11px 8px; color:var(--primary-text-color); background:var(--secondary-background-color); cursor:pointer; display:flex;align-items:center;justify-content:center;gap:7px; }
        button ha-icon { --mdc-icon-size:20px; }
        button.primary { background:var(--primary-color); color:var(--text-primary-color); }
        button.danger { background:var(--error-color); color:white; }
        button:disabled { opacity:.45; cursor:default; }
      </style>
      <ha-card>
        <div class="camera ${this.config?.camera_entity ? "" : "hidden"}"></div>
        <div class="status">Prêt</div>
        <button class="sound-unlock"><ha-icon icon="mdi:bell-ring"></ha-icon><span>Activer la sonnerie</span></button>
        <div class="controls">
          <button class="answer primary">${this._buttonContent("answer", "Appeler", "mdi:phone")}</button>
          <button class="hangup danger">${this._buttonContent("hangup", "Raccrocher", "mdi:phone-hangup")}</button>
          <button class="talk">${this._buttonContent("microphone", "Activer le micro", "mdi:microphone")}</button>
          <button class="mute">${this._buttonContent("mute", "Couper l’écoute", "mdi:volume-off")}</button>
          <button class="door">${this._buttonContent("door_1", this.config?.door_1_label || "Ouvrir la porte", "mdi:door-open")}</button>
          <button class="door2">${this._buttonContent("door_2", this.config?.door_2_label || "Ouvrir la porte 2", "mdi:door-open")}</button>
        </div>
      </ha-card>`;
    this.shadowRoot.querySelector(".answer").onclick = () => this._primaryAction();
    this.shadowRoot.querySelector(".sound-unlock").onclick = () => this._activateRingtoneAudio();
    this.shadowRoot.querySelector(".hangup").onclick = () => this._hangup();
    this.shadowRoot.querySelector(".talk").onclick = () => this._toggleMicrophone();
    this.shadowRoot.querySelector(".mute").onclick = () => this._toggleMute();
    this.shadowRoot.querySelector(".door").onclick = () => this._openDoor(this.config.door_button_entity);
    this.shadowRoot.querySelector(".door2").onclick = () => this._openDoor(this.config.door_button_entity_2);
    this._setupCamera();
    this._probeRingtoneAudio();
  }

  _buttonContent(key, label, defaultIcon) {
    const icon = this.config?.[`${key}_icon`] || defaultIcon;
    const text = this.config?.[`${key}_show_text`] === false ? "" : `<span>${this._escapeHtml(label)}</span>`;
    return `<ha-icon icon="${icon}"></ha-icon>${text}`;
  }

  _escapeHtml(value) { return String(value).replaceAll("&", "&amp;").replaceAll("<", "&lt;").replaceAll(">", "&gt;").replaceAll('"', "&quot;"); }

  _setButtonContent(selector, key, label, defaultIcon) {
    this.shadowRoot.querySelector(selector).innerHTML = this._buttonContent(key, label, defaultIcon);
  }

  _updateState() {
    const ringingState = this._hass.states[this.config.ringing_entity];
    const allowedNumbers = Array.isArray(this.config.called_numbers)
      ? this.config.called_numbers.map(String)
      : String(this.config.called_numbers || "").split(",").map((value) => value.trim()).filter(Boolean);
    const calledNumber = ringingState?.attributes?.called_number;
    const routedHere = ringingState?.attributes?.broadcast === true || !allowedNumbers.length || (calledNumber && allowedNumbers.includes(String(calledNumber)));
    const ringing = ringingState?.state === "on" && routedHere;
    this._ringingHere = ringing;
    if (ringing && this._wasRinging !== true) {
      this._answeredLocally = false;
    }
    if (ringing && this._wasRinging !== true) this._startRingtone();
    if (!ringing && this._wasRinging === true) this._stopRingtone();
    this._wasRinging = ringing;
    const calling = this._hass.states[this.config.calling_entity]?.state === "on";
    if (this._wasCalling === true && !calling) {
      this._stopAudio();
      this._answeredLocally = false;
      this._outgoingRequested = false;
      window.grandstreamGdsIncomingCallPresenter.setCallOwned(this.config.config_entry_id, false);
    }
    this._wasCalling = calling;
    this.shadowRoot.querySelector(".door").style.display = this.config.door_button_entity ? "flex" : "none";
    this.shadowRoot.querySelector(".door2").style.display = this.config.door_button_entity_2 ? "flex" : "none";
    const ownsCall = window.grandstreamGdsIncomingCallPresenter.ownsCall(this.config.config_entry_id);
    this.shadowRoot.querySelector(".status").textContent = ringing
      ? `Le portail sonne${calledNumber ? ` (${calledNumber})` : ""}`
      : calling ? (ownsCall ? "Appel en cours" : "Appel pris sur un autre appareil") : "Prêt";
    this._setButtonContent(".answer", "answer", ringing ? "Décrocher" : "Appeler", ringing ? "mdi:phone-incoming" : "mdi:phone-outgoing");
    this.shadowRoot.querySelector(".answer").disabled = calling;
    this.shadowRoot.querySelector(".hangup").disabled = calling ? !ownsCall : !ringing;
    this.shadowRoot.querySelector(".talk").disabled = !calling || !ownsCall;
    this.shadowRoot.querySelector(".mute").disabled = !calling || !ownsCall;
    this._updateSoundUnlock();
    if (this._cameraCard) this._cameraCard.hass = this._hass;
  }

  async _setupCamera() {
    const container = this.shadowRoot.querySelector(".camera");
    if (!this.config.camera_entity) {
      return;
    }
    container.textContent = "Chargement de la caméra…";
    try {
      const helpers = await loadGrandstreamCardHelpers();
      if (this._cameraCard) return;
      this._cameraCard = helpers.createCardElement({
        type: "picture-entity",
        entity: this.config.camera_entity,
        camera_view: "live",
        show_name: false,
        show_state: false,
      });
      this._cameraCard.hass = this._hass;
      container.replaceChildren(this._cameraCard);
    } catch (error) {
      container.textContent = `Caméra indisponible : ${error?.message || error}`;
    }
  }

  _service(name, data = {}) {
    const callControl = ["start_call", "answer_call", "hangup_call", "reject_call"].includes(name);
    return this._hass.callService("grandstream_gds", name, {
      config_entry_id: this.config.config_entry_id,
      ...(callControl ? { client_id: this._clientId } : {}),
      ...data,
    })
      .catch((error) => { this._showError(error); throw error; });
  }

  _getClientId() {
    const key = "grandstream_gds_browser_client_id";
    try {
      let value = localStorage.getItem(key);
      if (!value) {
        value = globalThis.crypto?.randomUUID?.() || `browser-${Date.now()}-${Math.random().toString(16).slice(2)}`;
        localStorage.setItem(key, value);
      }
      return value;
    } catch (_) {
      return `session-${Date.now()}-${Math.random().toString(16).slice(2)}`;
    }
  }

  async _startCall() {
    this._outgoingRequested = true;
    try {
      await this._service("start_call", this.config.sip_account ? { contact_user: String(this.config.sip_account) } : {});
      this._answeredLocally = true;
      window.grandstreamGdsIncomingCallPresenter.setCallOwned(this.config.config_entry_id, true);
      this._updateState();
      await this._startListening();
      await this._startMicrophone();
      this.shadowRoot.querySelector(".status").textContent = "Appel en cours";
    } catch (error) {
      this._outgoingRequested = false;
    }
  }

  _primaryAction() {
    return this._ringingHere ? this._answer() : this._startCall();
  }

  async _answer() {
    this._stopRingtone();
    await this._service("answer_call");
    this._answeredLocally = true;
    window.grandstreamGdsIncomingCallPresenter.setCallOwned(this.config.config_entry_id, true);
    this._updateState();
    await this._startListening();
    try { await this._startMicrophone(); }
    catch (error) { this._showError(error); }
  }

  async _hangup() {
    this._stopRingtone();
    const calling = this._answeredLocally || this._hass.states[this.config.calling_entity]?.state === "on";
    try { await this._service(calling ? "hangup_call" : "reject_call"); }
    finally { this._stopAudio(); }
    this._answeredLocally = false;
    this._outgoingRequested = false;
    window.grandstreamGdsIncomingCallPresenter.setCallOwned(this.config.config_entry_id, false);
  }

  _openDoor(entityId) {
    if (!entityId) return;
    return this._hass.callService("button", "press", { entity_id: entityId })
      .catch((error) => this._showError(error));
  }

  _showError(error) {
    const message = error?.message || String(error);
    this.shadowRoot.querySelector(".status").textContent = `Erreur : ${message}`;
  }

  _ensureRingtoneContext() {
    if (!this._ringtoneContext) this._ringtoneContext = new AudioContext();
    return this._ringtoneContext;
  }

  async _activateRingtoneAudio() {
    if (this.config?.ringtone_enabled === false) return;
    try { await this._ensureRingtoneContext().resume(); }
    catch (_) {}
    this._ringtoneBlocked = this._ringtoneContext?.state !== "running";
    this._updateSoundUnlock();
  }

  async _probeRingtoneAudio() {
    if (this.config?.ringtone_enabled === false) return;
    const context = this._ensureRingtoneContext();
    try {
      await Promise.race([
        context.resume(),
        new Promise((resolve) => window.setTimeout(resolve, 800)),
      ]);
    } catch (_) {}
    this._ringtoneBlocked = context.state !== "running";
    this._updateSoundUnlock();
  }

  _updateSoundUnlock() {
    const button = this.shadowRoot?.querySelector(".sound-unlock");
    if (!button) return;
    button.style.display = this.config?.ringtone_enabled !== false && this._ringtoneBlocked ? "flex" : "none";
  }

  async _startRingtone() {
    if (this.config?.ringtone_enabled === false || this._ringtoneTimer) return;
    const generation = (this._ringtoneGeneration || 0) + 1;
    this._ringtoneGeneration = generation;
    const context = this._ensureRingtoneContext();
    try { await context.resume(); }
    catch (_) {
      this._ringtoneBlocked = true;
      this._updateSoundUnlock();
      return;
    }
    this._ringtoneBlocked = context.state !== "running";
    this._updateSoundUnlock();
    if (this._ringtoneBlocked) return;
    if (generation !== this._ringtoneGeneration || !this._ringingHere) return;
    const startedAt = Date.now();
    const play = () => this._playRingtoneBurst();
    play();
    if (this.config?.ringtone_repeat !== false) {
      this._ringtoneTimer = setInterval(() => {
        if (!this._ringingHere || generation !== this._ringtoneGeneration || Date.now() - startedAt > 60000) {
          this._stopRingtone();
          return;
        }
        play();
      }, 2600);
    }
  }

  _playRingtoneBurst() {
    const context = this._ringtoneContext;
    if (!context || context.state !== "running") return;
    const sound = this.config?.ringtone_sound || "ding_dong";
    const volume = Math.max(0, Math.min(1, Number(this.config?.ringtone_volume ?? .6)));
    if (sound === "ding_dong") {
      const bells = [[698, 0, 1.15], [523, .6, 1.5]];
      for (const [frequency, offset, duration] of bells) {
        [[.5, .22], [1, 1], [2.01, .4], [3.98, .18], [5.43, .07]].forEach(([ratio, strength], partial) => {
          const oscillator = context.createOscillator();
          const gain = context.createGain();
          const start = context.currentTime + offset;
          oscillator.frequency.value = frequency * ratio;
          oscillator.type = partial === 2 ? "triangle" : "sine";
          gain.gain.setValueAtTime(.0001, start);
          gain.gain.exponentialRampToValueAtTime(Math.max(.0001, volume * .3 * strength), start + .004);
          gain.gain.exponentialRampToValueAtTime(.0001, start + duration * (partial > 1 ? .55 : 1));
          oscillator.connect(gain); gain.connect(context.destination);
          this._ringtoneNodes.add(oscillator);
          oscillator.onended = () => this._ringtoneNodes.delete(oscillator);
          oscillator.start(start);
          oscillator.stop(start + duration + .03);
        });
      }
      [[2093, .045, .38], [1568, .655, .44]].forEach(([frequency, offset, duration]) => {
        const oscillator = context.createOscillator();
        const gain = context.createGain();
        const start = context.currentTime + offset;
        oscillator.frequency.value = frequency;
        oscillator.type = "sine";
        gain.gain.setValueAtTime(.0001, start);
        gain.gain.exponentialRampToValueAtTime(Math.max(.0001, volume * .055), start + .006);
        gain.gain.exponentialRampToValueAtTime(.0001, start + duration);
        oscillator.connect(gain); gain.connect(context.destination);
        this._ringtoneNodes.add(oscillator);
        oscillator.onended = () => this._ringtoneNodes.delete(oscillator);
        oscillator.start(start);
        oscillator.stop(start + duration + .02);
      });
      return;
    }
    const styles = {
      classic: [[440, 0, .32], [480, .38, .32], [440, .76, .32]],
      chime: [[784, 0, .22], [988, .25, .38]],
      soft: [[523, 0, .45], [659, .5, .45]],
    };
    const notes = styles[sound] || styles.classic;
    for (const [frequency, offset, duration] of notes) {
      const oscillator = context.createOscillator();
      const gain = context.createGain();
      oscillator.frequency.value = frequency;
      oscillator.type = "sine";
      gain.gain.setValueAtTime(0, context.currentTime + offset);
      gain.gain.linearRampToValueAtTime(volume * .18, context.currentTime + offset + .025);
      gain.gain.linearRampToValueAtTime(0, context.currentTime + offset + duration);
      oscillator.connect(gain); gain.connect(context.destination);
      this._ringtoneNodes.add(oscillator);
      oscillator.onended = () => this._ringtoneNodes.delete(oscillator);
      oscillator.start(context.currentTime + offset);
      oscillator.stop(context.currentTime + offset + duration + .02);
    }
  }

  _stopRingtone() {
    this._ringtoneGeneration = (this._ringtoneGeneration || 0) + 1;
    if (this._ringtoneTimer) clearInterval(this._ringtoneTimer);
    this._ringtoneTimer = null;
    for (const oscillator of this._ringtoneNodes || []) {
      try { oscillator.stop(); } catch (_) {}
    }
    this._ringtoneNodes?.clear();
  }

  async _startListening() {
    if (!this._audioContext) this._audioContext = new AudioContext();
    await this._audioContext.resume();
    if (this._unsubscribeAudio) return;
    this._unsubscribeAudio = await this._hass.connection.subscribeMessage(
      (event) => this._playMulaw(this._base64Bytes(event.audio)),
      { type: "grandstream_gds/audio_subscribe", config_entry_id: this.config.config_entry_id, client_id: this._clientId }
    );
  }

  _playMulaw(bytes) {
    if (this._muted || !this._audioContext) return;
    const buffer = this._audioContext.createBuffer(1, bytes.length, 8000);
    const output = buffer.getChannelData(0);
    for (let i = 0; i < bytes.length; i++) output[i] = this._decodeMulaw(bytes[i]) / 32768;
    const source = this._audioContext.createBufferSource();
    source.buffer = buffer;
    source.connect(this._audioContext.destination);
    const now = this._audioContext.currentTime;
    if (this._nextPlayTime < now + 0.04) this._nextPlayTime = now + 0.08;
    source.start(this._nextPlayTime);
    this._nextPlayTime += bytes.length / 8000;
  }

  async _toggleMicrophone() {
    if (this._talking) { this._stopMicrophone(); return; }
    await this._startMicrophone();
  }

  async _startMicrophone() {
    if (this._talking) return;
    await this._startListening();
    this._mediaStream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation:true, noiseSuppression:true, autoGainControl:true }, video:false });
    const context = this._audioContext;
    this._micSource = context.createMediaStreamSource(this._mediaStream);
    this._processor = context.createScriptProcessor(2048, 1, 1);
    this._processor.onaudioprocess = (event) => this._capture(event.inputBuffer.getChannelData(0), context.sampleRate);
    this._micSource.connect(this._processor);
    this._processor.connect(context.destination);
    this._talking = true;
    this._setButtonContent(".talk", "microphone", "Couper le micro", "mdi:microphone-off");
  }

  _capture(input, sampleRate) {
    const ratio = sampleRate / 8000;
    for (let i = 0; i < input.length; i += ratio) this._micSamples.push(input[Math.floor(i)]);
    while (this._micSamples.length >= 160) {
      const bytes = new Uint8Array(160);
      for (let i = 0; i < 160; i++) bytes[i] = this._encodeMulaw(Math.max(-1, Math.min(1, this._micSamples.shift())) * 32767);
      this._hass.connection.sendMessagePromise({ type:"grandstream_gds/audio_send", config_entry_id:this.config.config_entry_id, client_id:this._clientId, audio:this._bytesBase64(bytes) }).catch(() => {});
    }
  }

  _toggleMute() {
    this._muted = !this._muted;
    this._setButtonContent(".mute", "mute", this._muted ? "Rétablir l’écoute" : "Couper l’écoute", this._muted ? "mdi:volume-high" : "mdi:volume-off");
  }

  _stopMicrophone() {
    this._processor?.disconnect(); this._micSource?.disconnect();
    this._mediaStream?.getTracks().forEach((track) => track.stop());
    this._processor = this._micSource = this._mediaStream = null;
    this._talking = false;
    if (this.shadowRoot) this._setButtonContent(".talk", "microphone", "Activer le micro", "mdi:microphone");
  }

  _stopAudio() {
    this._stopMicrophone();
    if (this._unsubscribeAudio) this._unsubscribeAudio();
    this._unsubscribeAudio = null;
    this._audioContext?.close(); this._audioContext = null;
    this._nextPlayTime = 0;
    this._micSamples = [];
  }

  _decodeMulaw(value) { value = ~value & 255; const sign = value & 128; const exponent = (value >> 4) & 7; const mantissa = value & 15; const sample = ((mantissa << 3) + 132) << exponent; return sign ? 132 - sample : sample - 132; }
  _encodeMulaw(sample) { const sign = sample < 0 ? 128 : 0; let value = Math.min(Math.abs(sample), 32635) + 132; const exponent = Math.max(0, Math.min(7, Math.floor(Math.log2(value)) - 7)); const mantissa = (value >> (exponent + 3)) & 15; return (~(sign | (exponent << 4) | mantissa)) & 255; }
  _base64Bytes(text) { return Uint8Array.from(atob(text), (char) => char.charCodeAt(0)); }
  _bytesBase64(bytes) { let text = ""; for (const value of bytes) text += String.fromCharCode(value); return btoa(text); }
}

if (!customElements.get("grandstream-gds-intercom")) {
  customElements.define("grandstream-gds-intercom", GrandstreamGdsIntercom);
}

class GrandstreamGdsIntercomEditor extends HTMLElement {
  setConfig(config) {
    this._config = { ...config };
    if (!this.shadowRoot) this.attachShadow({ mode: "open" });
    this._render();
  }

  set hass(hass) {
    this._hass = hass;
    if (!this._entries) this._loadEntries();
  }

  async _loadEntries() {
    try {
      this._entries = await this._hass.connection.sendMessagePromise({ type: "grandstream_gds/list_entries" });
      this._render();
    } catch (error) {
      this._error = error?.message || String(error);
      this._render();
    }
  }

  _render() {
    if (!this.shadowRoot) return;
    const entries = this._entries || [];
    const editorTab = this._editorTab || "general";
    this.shadowRoot.innerHTML = `
      <style>
        .form{display:grid;gap:14px;padding:10px 12px 18px}label{display:grid;gap:5px}select,input,ha-entity-picker,ha-icon-picker{box-sizing:border-box;width:100%}select,input{padding:10px;border:1px solid var(--divider-color);border-radius:6px;background:var(--card-background-color);color:var(--primary-text-color)}.check{display:flex;align-items:center;gap:8px}.check input{width:auto}.error{color:var(--error-color)}.hint{font-size:12px;line-height:1.4;color:var(--secondary-text-color)}.editor-tabs{display:grid;grid-template-columns:repeat(4,1fr);border-bottom:1px solid var(--divider-color);gap:2px}.editor-tab{border:0;border-bottom:3px solid transparent;padding:11px 6px;background:transparent;color:var(--secondary-text-color);cursor:pointer;font:inherit}.editor-tab.active{border-bottom-color:var(--primary-color);color:var(--primary-color);font-weight:600}[data-editor-section]{display:none}[data-editor-section].active{display:grid;gap:14px}.section,details{border:1px solid var(--divider-color);border-radius:10px;padding:14px;background:color-mix(in srgb,var(--card-background-color) 96%,var(--primary-color) 4%)}.section-title,summary{font-size:15px;font-weight:600}.section-title{margin-bottom:12px}summary{cursor:pointer}.section-body,.button-settings{display:grid;gap:12px;margin-top:12px}.section>.section-body{margin-top:0}.button-group{display:grid;gap:10px;padding-top:4px}.button-group+.button-group{border-top:1px solid var(--divider-color);padding-top:14px}.group-title{font-size:13px;font-weight:600;color:var(--secondary-text-color)}.button-row{display:grid;grid-template-columns:minmax(150px,1fr) minmax(135px,1fr);gap:12px;align-items:end}.button-row .check{padding-bottom:10px}@media(max-width:520px){.form{padding:8px}.editor-tab{font-size:12px;padding-inline:2px}.button-row{grid-template-columns:1fr}.button-row .check{padding-bottom:0}}
      </style>
      <div class="form">
        ${this._error ? `<div class="error">${this._error}</div>` : ""}
        <nav class="editor-tabs" aria-label="Rubriques de configuration">
          ${[["general","Général"],["calls","Appels"],["buttons","Boutons"],["advanced","Avancé"]].map(([value,label]) => `<button type="button" class="editor-tab ${editorTab === value ? "active" : ""}" data-tab="${value}">${label}</button>`).join("")}
        </nav>
        <div data-editor-section="general" class="${editorTab === "general" ? "active" : ""}">
        <div class="section"><div class="section-title">Interphone</div><div class="section-body">
          <label>Appareil à utiliser
            <select class="entry"><option value="">Choisir…</option>${entries.map((entry) => `<option value="${entry.config_entry_id}" ${entry.config_entry_id === this._config?.config_entry_id ? "selected" : ""}>${entry.title}</option>`).join("")}</select>
          </label>
          <span class="hint">Les entités nécessaires sont sélectionnées automatiquement à partir de cet appareil.</span>
        </div></div></div>
        <div data-editor-section="calls" class="${editorTab === "calls" ? "active" : ""}">
        <details open><summary>Réception des appels</summary><div class="button-settings">
          <label>Numéros destinataires acceptés
            <input class="numbers" placeholder="Tous — laisser vide" value="${(this._config?.called_numbers || []).join?.(", ") || this._config?.called_numbers || ""}">
            <span class="hint">Laisser vide pour recevoir tous les appels. Sinon, séparer les numéros par des virgules. Le numéro général reste toujours accepté.</span>
          </label>
          <label>À la réception d’un appel destiné à cette carte
            <select class="incoming-presentation">
              <option value="none" ${(this._config?.incoming_presentation || "none") === "none" ? "selected" : ""}>Ne pas changer de vue</option>
              <option value="navigate" ${this._config?.incoming_presentation === "navigate" ? "selected" : ""}>Aller automatiquement à cette vue</option>
            </select>
          </label>
          <span class="hint">La vue est mémorisée lorsque cette carte est affichée. Le filtre « Numéros destinataires » reste appliqué avant tout basculement.</span>
        </div></details>
        <details open><summary>Sonnerie de la carte</summary><div class="button-settings">
          <label class="check"><input class="ringtone-enabled" type="checkbox" ${this._config?.ringtone_enabled !== false ? "checked" : ""}>Activer la sonnerie sur ce navigateur</label>
          <label>Son
            <select class="ringtone-sound">
              ${[["ding_dong","Ding-dong"],["classic","Classique"],["chime","Carillon"],["soft","Douce"]].map(([value,label]) => `<option value="${value}" ${(this._config?.ringtone_sound || "ding_dong") === value ? "selected" : ""}>${label}</option>`).join("")}
            </select>
          </label>
          <label>Volume (${Math.round(Number(this._config?.ringtone_volume ?? .6) * 100)} %)
            <input class="ringtone-volume" type="range" min="0" max="1" step="0.05" value="${Number(this._config?.ringtone_volume ?? .6)}">
          </label>
          <label class="check"><input class="ringtone-repeat" type="checkbox" ${this._config?.ringtone_repeat !== false ? "checked" : ""}>Répéter jusqu’au décroché</label>
          <span class="hint">Le navigateur doit avoir reçu au moins une interaction utilisateur avant d’autoriser une sonnerie automatique.</span>
        </div></details></div>
        <div data-editor-section="buttons" class="${editorTab === "buttons" ? "active" : ""}">
        <details open><summary>Boutons et libellés</summary><div class="button-settings">
          <div class="button-group"><div class="group-title">Appel et audio</div>
            ${this._buttonSetting("answer", "Appeler / décrocher", "mdi:phone")}
            ${this._buttonSetting("hangup", "Raccrocher", "mdi:phone-hangup")}
            ${this._buttonSetting("microphone", "Microphone", "mdi:microphone")}
            ${this._buttonSetting("mute", "Écoute", "mdi:volume-off")}
          </div>
          <div class="button-group"><div class="group-title">Ouverture des portes</div>
            ${this._buttonSetting("door_1", "Porte 1", "mdi:door-open", "Ouvrir la porte")}
            ${this._buttonSetting("door_2", "Porte 2", "mdi:door-open", "Ouvrir la porte 2")}
          </div>
        </div></details></div>
        <div data-editor-section="advanced" class="${editorTab === "advanced" ? "active" : ""}">
        <div class="advanced-fields section" style="display:grid;gap:12px">
          <div class="section-title">Réglages avancés</div>
          <label>Compte SIP du GDS (surcharge facultative)
            <input class="outgoing" placeholder="Sélection automatique du compte enregistré" value="${this._escapeAttribute(this._config?.sip_account || "")}">
            <span class="hint">À laisser vide normalement. Indiquer par exemple 1000 uniquement si plusieurs comptes du GDS sont enregistrés auprès de Home Assistant.</span>
          </label>
          ${this._field("camera_entity", "Entité caméra (facultatif)")}
          ${this._field("door_button_entity", "Entité porte 1 (facultatif)")}
          ${this._field("door_button_entity_2", "Entité porte 2 (facultatif)")}
          ${this._field("ringing_entity", "Entité sonnerie (facultatif)")}
          ${this._field("calling_entity", "Entité appel (facultatif)")}
        </div></div>
      </div>`;
    this.shadowRoot.querySelectorAll(".editor-tab").forEach((button) => {
      button.onclick = () => { this._editorTab = button.dataset.tab; this._render(); };
    });
    this.shadowRoot.querySelector(".entry").onchange = (event) => this._selectEntry(event.target.value);
    this.shadowRoot.querySelector(".numbers").onchange = (event) => this._change({ called_numbers: event.target.value.split(",").map((value) => value.trim()).filter(Boolean) });
    const outgoing = this.shadowRoot.querySelector(".outgoing");
    if (outgoing) outgoing.onchange = (event) => this._change({ sip_account: event.target.value.trim() || undefined });
    this.shadowRoot.querySelector(".ringtone-enabled").onchange = (event) => this._change({ ringtone_enabled: event.target.checked });
    this.shadowRoot.querySelector(".ringtone-sound").onchange = (event) => this._change({ ringtone_sound: event.target.value });
    this.shadowRoot.querySelector(".ringtone-volume").onchange = (event) => this._change({ ringtone_volume: Number(event.target.value) });
    this.shadowRoot.querySelector(".ringtone-repeat").onchange = (event) => this._change({ ringtone_repeat: event.target.checked });
    this.shadowRoot.querySelector(".incoming-presentation").onchange = (event) => this._change({ incoming_presentation: event.target.value });
    const domains = {
      camera_entity: ["camera"],
      door_button_entity: ["button"],
      door_button_entity_2: ["button"],
      ringing_entity: ["binary_sensor"],
      calling_entity: ["binary_sensor"],
    };
    this.shadowRoot.querySelectorAll("ha-entity-picker[data-key]").forEach((picker) => {
      picker.hass = this._hass;
      picker.value = this._config?.[picker.dataset.key] || "";
      picker.includeDomains = domains[picker.dataset.key];
      picker.allowCustomEntity = true;
      picker.addEventListener("value-changed", (event) => this._change({ [picker.dataset.key]: event.detail.value || undefined }));
    });
    this.shadowRoot.querySelectorAll("ha-icon-picker[data-button]").forEach((picker) => {
      picker.hass = this._hass;
      picker.value = this._config?.[`${picker.dataset.button}_icon`] || picker.dataset.defaultIcon;
      picker.addEventListener("value-changed", (event) => this._change({ [`${picker.dataset.button}_icon`]: event.detail.value || undefined }));
    });
    this.shadowRoot.querySelectorAll("input[data-show-text]").forEach((checkbox) => {
      checkbox.onchange = () => this._change({ [`${checkbox.dataset.showText}_show_text`]: checkbox.checked });
    });
    this.shadowRoot.querySelectorAll("input[data-button-label]").forEach((input) => {
      input.onchange = () => this._change({ [`${input.dataset.buttonLabel}_label`]: input.value || undefined });
    });
  }

  _field(key, label) { return `<label>${label}<ha-entity-picker data-key="${key}"></ha-entity-picker></label>`; }

  _buttonSetting(key, label, defaultIcon, defaultLabel) {
    const showText = this._config?.[`${key}_show_text`] !== false;
    const customLabel = defaultLabel
      ? `<label>Libellé du bouton (facultatif)<input data-button-label="${key}" placeholder="${defaultLabel}" value="${this._escapeAttribute(this._config?.[`${key}_label`] || "")}"></label>`
      : "";
    return `<div class="button-row"><label>${label}<ha-icon-picker data-button="${key}" data-default-icon="${defaultIcon}"></ha-icon-picker></label><label class="check"><input type="checkbox" data-show-text="${key}" ${showText ? "checked" : ""}>Afficher le texte</label></div>${customLabel}`;
  }

  _escapeAttribute(value) { return String(value).replaceAll("&", "&amp;").replaceAll('"', "&quot;").replaceAll("<", "&lt;").replaceAll(">", "&gt;"); }

  _selectEntry(id) {
    const entry = this._entries.find((item) => item.config_entry_id === id);
    if (!entry) return;
    this._change(entry);
  }

  _change(values) {
    this._config = { ...this._config, ...values };
    this.dispatchEvent(new CustomEvent("config-changed", { detail: { config: this._config }, bubbles: true, composed: true }));
    this._render();
  }
}

if (!customElements.get("grandstream-gds-intercom-editor")) {
  customElements.define("grandstream-gds-intercom-editor", GrandstreamGdsIntercomEditor);
}
window.customCards = window.customCards || [];
if (!window.customCards.some((card) => card.type === "grandstream-gds-intercom")) {
  window.customCards.push({ type:"grandstream-gds-intercom", name:"Grandstream GDS Intercom", description:"Direct SIP audio and video intercom" });
}
