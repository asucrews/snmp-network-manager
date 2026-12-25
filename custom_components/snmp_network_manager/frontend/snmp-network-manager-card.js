function escapeHtml(str) {
  if (str === null || str === undefined) return '';
  return String(str)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

// A media converter is an in-line, pass-through device (such as a coax
// adapter) with a management IP: never a switch, router, gateway or AP.
function isMediaConverter(node) {
  return node?.attrs?.media_converter === true;
}

// Gateway words match as whole words only: the brand "Firewalla" contains
// "firewall" but is never a gateway by name.
function hasGatewayWord(name) {
  return /(^|[^a-z0-9])(gateway|router|firewall)(?![a-z0-9])/i.test(name || '');
}

// One gateway predicate for every name match: a media converter is never a
// gateway by name, an explicit is_gateway flag (SNMP or registry) still wins
// over is_ap, and only the name match loses to is_ap.
function isGatewayNode(node, id) {
  if (!node || isMediaConverter(node)) return false;
  if (node.attrs?.is_gateway) return true;
  if (node.attrs?.is_ap) return false;
  const name = node.attrs?.name || String(id ?? node.id ?? '').split(':').pop();
  return hasGatewayWord(name);
}

// D8c: layout roots keep their pre-0.1.16 membership. An access point the old
// substring name rule would have rooted (its name contains gateway, router or
// firewall, e.g. a Firewalla AP) stays a layout root, as the 0.1.15 card placed
// it — without becoming a gateway: Q1=A still owns identity (icons, counts,
// isGatewayNode). APs that never matched the old rule ("Access Point Wifi …")
// are unaffected, so stand-in layouts do not move.
function isLegacyRootedAP(node, id) {
  if (!node || node.kind !== 'device' || isMediaConverter(node)) return false;
  const name = node.attrs?.name || String(id ?? '').split(':').pop();
  // 0.1.15 rooted any device whose name contains a gateway word, including a
  // name-only access point ("Access Point Router…") with no is_ap flag. Q1=A
  // still owns identity, so the prefix test lives here, in layout only.
  const isAP = node.attrs?.is_ap || name.startsWith('AP') ||
    /^ap([ -]|$)/i.test(name) || /^access points?(?![a-z0-9])/i.test(name) ||
    String(id ?? '').includes(':ap:');
  if (!isAP) return false;
  const lower = name.toLowerCase();
  return lower.includes('gateway') || lower.includes('router') || lower.includes('firewall');
}

// D8c: the layout-root predicate. Gateways as Q1=A defines them, plus APs that
// keep their pre-0.1.16 root spot.
function isLayoutRoot(node, id) {
  return isGatewayNode(node, id) || isLegacyRootedAP(node, id);
}

// BFS visit order: infrastructure devices first, then media converters,
// then ordinary endpoints, so a converter path reads outward from the root.
function bfsNodeRank(node) {
  if (!node) return 2;
  if (node.kind === 'device') return 0;
  if (isMediaConverter(node)) return 1;
  return 2;
}

// Card config values are interpolated into <style>/style= templates, so validate them first.
function safeColor(value, fallback) {
  return (typeof value === 'string' && CSS.supports('color', value)) ? value : fallback;
}

function safeDimension(value, fallback) {
  const num = Number(value);
  return (Number.isFinite(num) && num > 0) ? num : fallback;
}

class SnmpNetworkManagerCard extends HTMLElement {
  constructor() {
    super();
    console.log("%c[SNMP Network Map] %cInitializing card bundle - Version 0.1.16", "color: #ff9800; font-weight: bold;", "color: default;");
    this.attachShadow({ mode: "open" });
    this._hass = null;
    this._config = null;
    this._nodes = null;
    this._edges = [];
    this._width = 1000;
    this._height = 600;
    
    // Zoom and Pan state
    this._zoom = 0.95;
    this._panX = 0;
    this._panY = 0;
    this._isDragging = false;
    this._startX = 0;
    this._startY = 0;
    
    // Drag node state
    this._isDraggingNode = false;
    this._draggedNodeId = null;
    this._dragOffsetX = 0;
    this._dragOffsetY = 0;
    
    // Resize Observer for dynamic aspect-ratio sizing
    this._isObservingSvg = false;
    this._resizeObserver = new ResizeObserver(entries => {
      for (let entry of entries) {
        const { width, height } = entry.contentRect;
        if (width > 0 && height > 0) {
          if (Math.abs(this._width - width) > 15 || Math.abs(this._height - height) > 15) {
            console.log("[SNMP Network Map] Resize observed:", width, "x", height);
            const oldWidth = this._width;
            const oldHeight = this._height;
            this._width = width;
            this._height = height;
            if (this._rawNodes && this._rawEdges) {
              // Scale current node positions
              if (this._nodes && Object.keys(this._nodes).length > 0) {
                Object.values(this._nodes).forEach(node => {
                  if (node.x !== undefined && node.y !== undefined) {
                    node.x = node.x * (width / (oldWidth || 1000));
                    node.y = node.y * (height / (oldHeight || 600));
                  }
                });
              }
              this._calculateLayout(this._rawNodes, this._rawEdges, true);
              
              // Dynamically sync viewBox to measured element bounds
              const svgEl = this.shadowRoot.querySelector('svg');
              if (svgEl) {
                svgEl.setAttribute('viewBox', `0 0 ${this._width} ${this._height}`);
              }
              
              // Recalculate default pan centered positions if not overridden by user drag
              if (localStorage.getItem('snmp_map_panX') === null) {
                this._panX = (this._width - this._width * this._zoom) / 2;
              }
              if (localStorage.getItem('snmp_map_panY') === null) {
                this._panY = (this._height - this._height * this._zoom) / 2;
              }
              this._updateTransform();
              
              this._renderGraph();
            }
          }
        }
      }
    });
    
    // Layout mode
    this._layoutMode = 'clustered';
    this._simulationRunning = false;
    this._lastSnapshotId = null;
    this._hasMovedNodes = false;
    this._customLayouts = {};
    
    // List search & sorting state
    this._searchQuery = '';
    this._sortKey = 'name';
    this._sortOrder = 'asc';
    
    this._handleMouseMove = this._handleMouseMove.bind(this);
    this._handleMouseUp = this._handleMouseUp.bind(this);
    this._fetching = false;
  }

  static getConfigElement() {
    return document.createElement("snmp-network-manager-card-editor");
  }

  static getStubConfig() {
    return {
      layout_mode: "clustered",
      fill: true
    };
  }

  setConfig(config) {
    this._config = config;
    this._layoutMode = config.layout_mode || localStorage.getItem('snmp_map_active_layout') || 'clustered';
    this._cardView = config.view || 'map';
    this._updateColors();
    this._renderGraph();
  }

  _updateColors() {
    if (!this.shadowRoot || !this._config) return;
    const cardEl = this.shadowRoot.querySelector('ha-card');
    if (cardEl) {
      const gatewayColor = safeColor(this._config.gateway_color, '#d500f9');
      const switchColor = safeColor(this._config.switch_color, '#00e5ff');
      const apColor = safeColor(this._config.ap_color, '#00e5ff');
      const endpointColor = safeColor(this._config.endpoint_color, '#00e676');
      const downColor = safeColor(this._config.down_color, '#ff0000');
      const asleepColor = safeColor(this._config.asleep_color, '#ffb300');
      const awayColor = safeColor(this._config.away_color, '#b388ff');
      
      cardEl.style.setProperty('--gateway-color', gatewayColor);
      cardEl.style.setProperty('--switch-color', switchColor);
      cardEl.style.setProperty('--ap-color', apColor);
      cardEl.style.setProperty('--endpoint-color', endpointColor);
      cardEl.style.setProperty('--down-color', downColor);
      cardEl.style.setProperty('--asleep-color', asleepColor);
      cardEl.style.setProperty('--away-color', awayColor);
    }
  }

  connectedCallback() {
    console.log("[SNMP Network Map] connectedCallback() called. hasHass:", !!this._hass);
    if (this._config) {
      this._cardView = this._config.view || 'map';
    }
    if (this._hass && !this._nodes) {
      console.log("[SNMP Network Map] Triggering _fetchGraphData() from connectedCallback().");
      this._fetchGraphData();
    } else {
      if (this._layoutMode === 'force' && this._nodes && Object.keys(this._nodes).length > 0) {
        this._startForceSimulation(this._width, this._height);
      }
      this._renderGraph();
    }
  }

  disconnectedCallback() {
    this._simulationRunning = false;
    window.removeEventListener('mousemove', this._handleMouseMove);
    window.removeEventListener('mouseup', this._handleMouseUp);
    if (this._retryTimeout) clearTimeout(this._retryTimeout);
    if (this._resizeObserver) {
      this._resizeObserver.disconnect();
      this._isObservingSvg = false;
    }
  }

  set hass(hass) {
    const oldHass = this._hass;
    this._hass = hass;
    
    // Check if user navigated back to this view/tab
    const currentPath = window.location.pathname + window.location.search;
    if (this._lastPath && this._lastPath !== currentPath) {
      if (this._config) {
        this._cardView = this._config.view || 'map';
        this._renderGraph();
      }
    }
    this._lastPath = currentPath;
    
    const entityId = 'sensor.snmp_network_topology';
    const entity = this._hass ? this._hass.states[entityId] : null;
    
    let shouldFetch = false;
    if (entity && entity.attributes && entity.attributes.snapshot_id) {
      const snapshotId = entity.attributes.snapshot_id;
      if (snapshotId !== this._lastSnapshotId) {
        this._lastSnapshotId = snapshotId;
        shouldFetch = true;
      }
    }
    
    // Only fetch if connected to the DOM!
    if (this.isConnected) {
      if (!this._nodes || shouldFetch) {
        if (!this._hasMovedNodes) {
          this._fetchGraphData();
        }
      }
    }
    
    // Live update dynamic states, friendly names, and roaming movements without full re-render
    if (this.isConnected && this._nodes && this._domCache && this._domCache.nodes && oldHass) {
      let topologyNeedsRefetch = false;
      Object.entries(this._nodes).forEach(([id, node]) => {
        const entId = node.attrs?.entity_id;
        if (!entId) return;
        const newState = this._hass.states[entId];
        const oldState = oldHass.states[entId];
        if (!newState) return;
        
        // Detect if parent AP / switch connection changed on the entity (client roamed)
        const newAp = newState.attributes?.ap_mac || newState.attributes?.access_point || newState.attributes?.bssid;
        const oldAp = oldState?.attributes?.ap_mac || oldState?.attributes?.access_point || oldState?.attributes?.bssid;
        if (newAp && oldAp && newAp !== oldAp) {
          topologyNeedsRefetch = true;
        }

        // Detect if state changed on the linked entity
        if (oldState && newState.state !== oldState.state) {
          topologyNeedsRefetch = true;
        }

        const nodeEl = this._domCache.nodes[id];
        if (nodeEl) {
          // Update display name if friendly_name changed and node is not an infrastructure device and current name is MAC/IP
          if (node.kind !== 'device') {
            const currentName = node.attrs?.name || '';
            const isMacOrIp = !currentName || /^([0-9A-Fa-f]{2}[:-]){5}([0-9A-Fa-f]{2})$/.test(currentName) || /^\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3}$/.test(currentName);
            if (isMacOrIp) {
              const newFn = newState.attributes?.friendly_name;
              const oldFn = oldState?.attributes?.friendly_name;
              if (newFn && newFn !== oldFn) {
                let label = newFn;
                if (label.endsWith(' Restart')) label = label.substring(0, label.length - 8);
                const textEl = nodeEl.querySelector('text');
                if (textEl) {
                  textEl.textContent = label;
                }
              }
            }
          }
        }
      });

      if (topologyNeedsRefetch && !this._hasMovedNodes) {
        if (this._refetchDebounceTimer) {
          clearTimeout(this._refetchDebounceTimer);
        }
        this._refetchDebounceTimer = setTimeout(() => {
          if (!this._fetching) {
            this._fetchGraphData();
          }
        }, 300);
      }
    }

    const card = this.shadowRoot.querySelector('snmp-switch-manager-card');
    if (card) {
      card.hass = this._hass;
    }
    
    // Only call _render() if the SVG is not yet in the DOM.
    // This prevents destroying and rebuilding the DOM on every state update.
    if (!this.shadowRoot.querySelector('svg')) {
      this._render();
    }
  }

  async _fetchGraphData() {
    if (this._fetching) {
      console.log("[SNMP Network Map] _fetchGraphData: Already fetching graph data, skipping duplicate call.");
      return;
    }
    this._fetching = true;
    console.log("[SNMP Network Map] _fetchGraphData() started. isConnected:", this.isConnected);
    try {
      const topologyData = await this._hass.callWS({ type: "snmp_network_manager/get_topology" });
      console.log("[SNMP Network Map] WebSocket response received:", topologyData);
      
      if (!this.isConnected) {
        console.warn("[SNMP Network Map] Element not connected to DOM. Aborting graph data processing.");
        return;
      }
      if (!topologyData || !topologyData.graph) {
        console.warn("[SNMP Network Map] Topology data or graph is missing!");
        return;
      }

      const newNodes = {};
      const newEdges = [];

      // 1. Populate nodes from topology data (already enriched by the server!)
      if (topologyData.graph.nodes) {
        console.log("[SNMP Network Map] Server nodes count:", Object.keys(topologyData.graph.nodes).length);
        Object.entries(topologyData.graph.nodes).forEach(([nodeId, node]) => {
          if (!node) return;
          const attrs = node.attrs || {};
          
          newNodes[nodeId] = {
            kind: node.kind,
            attrs: {
              mac: attrs.mac || '',
              ip: attrs.ip || 'Unknown',
              name: attrs.name || nodeId.split(':').pop(),
              device_id: attrs.device_id || null,
              entity_id: attrs.entity_id || null,
              state: attrs.state || 'up',
              is_ap: attrs.is_ap || false,
              is_gateway: attrs.is_gateway || false,
              integration: attrs.integration || null,
              device_slug: attrs.device_slug || null,
              state_history: attrs.state_history || [],
              last_seen: attrs.last_seen || null,
              media_converter: attrs.media_converter === true,
              path_note: attrs.path_note || null
            }
          };
        });

        // Prune any endpoint nodes that duplicate known infrastructure devices
        const infraMacs = new Set();
        Object.entries(newNodes).forEach(([id, n]) => {
          const isAP = n.attrs?.is_ap || (n.attrs?.name || '').startsWith('AP') || id.includes(':ap:');
          const isDevice = n.kind === 'device' || isAP || n.attrs?.is_gateway;
          if (isDevice && n.attrs?.mac) {
            infraMacs.add(n.attrs.mac.replace(/[:-]/g, '').toUpperCase());
          }
        });
        Object.entries(newNodes).forEach(([id, n]) => {
          if (n.kind === 'endpoint') {
            const cleanMac = (n.attrs?.mac || '').replace(/[:-]/g, '').toUpperCase();
            const name = (n.attrs?.name || '').toLowerCase().replace(/[^a-z0-9]/g, '');
            if (cleanMac && infraMacs.has(cleanMac)) {
              console.log("[SNMP Network Map] Pruning duplicate endpoint matching infrastructure MAC:", id);
              delete newNodes[id];
            } else if (name.startsWith('ap') && !id.includes(':ap:')) {
              const isExactApName = Object.values(newNodes).some(other => (other.kind === 'device' || other.attrs?.is_ap) && other.attrs?.name && other.attrs.name.toLowerCase().replace(/[^a-z0-9]/g, '') === name);
              if (isExactApName) {
                console.log("[SNMP Network Map] Pruning duplicate endpoint matching AP name:", id);
                delete newNodes[id];
              }
            }
          }
        });
      }

      // 2. Populate edges from topology data and deduplicate by signature (src, dst, kind)
      if (Array.isArray(topologyData.graph.edges)) {
        console.log("[SNMP Network Map] Server edges count:", topologyData.graph.edges.length);
        const seenEdges = new Set();
        topologyData.graph.edges.forEach(edge => {
          if (edge && edge.src && edge.dst) {
            const sig = `${edge.src}-${edge.dst}-${edge.kind || ''}`;
            if (!seenEdges.has(sig)) {
              seenEdges.add(sig);
              newEdges.push({
                kind: edge.kind,
                src: edge.src,
                dst: edge.dst,
                attrs: {
                  bridge_port: edge.attrs?.bridge_port || 'Link',
                  type: edge.attrs?.type || 'ethernet',
                  ...edge.attrs
                }
              });
            }
          }
        });
      }

      this._customLayouts = this._config.layouts || {};
      
      this._rawNodes = newNodes;
      this._rawEdges = newEdges;
      
      this._edges = newEdges;
      this._nodes = {};
      this._calculateLayout(newNodes, newEdges);
      console.log("[SNMP Network Map] Layout calculated. Final nodes in this._nodes:", Object.keys(this._nodes).length);
      this._renderGraph();
      this._updateToolbar();
    } catch (e) {
      console.error("[SNMP Network Map] Failed to build topology from WebSocket. Error Details:", e, "Code:", e ? e.code : "none", "Message:", e ? e.message : "none", "JSON:", JSON.stringify(e));
      this._lastSnapshotId = null;
      if (this.isConnected) {
        if (this._retryTimeout) clearTimeout(this._retryTimeout);
        this._retryTimeout = setTimeout(() => {
          console.log("[SNMP Network Map] Retrying fetch after WebSocket failure...");
          this._fetchGraphData();
        }, 3000);
      }
    } finally {
      this._fetching = false;
    }
  }

  // Apply saved positions for a custom layout; returns the placed saved ids.
  _applySavedPositions(savedLayout) {
    const savedIds = new Set();
    Object.entries(savedLayout).forEach(([id, pos]) => {
      if (this._nodes[id] && pos && typeof pos === 'object') {
        const hasX = pos.x !== null && pos.x !== undefined && pos.x !== '';
        const hasY = pos.y !== null && pos.y !== undefined && pos.y !== '';
        const x = hasX ? Number(pos.x) : NaN;
        const y = hasY ? Number(pos.y) : NaN;
        if (Number.isFinite(x) && Number.isFinite(y)) {
          this._nodes[id].x = x;
          this._nodes[id].y = y;
          delete this._nodes[id].labelSide;
          savedIds.add(id);
        }
      }
    });
    return savedIds;
  }

  _calculateLayout(newNodes, newEdges, isResize = false) {
    const allLayouts = { ...this._config?.layouts, ...this._customLayouts };
    const savedLayoutObj = allLayouts[this._layoutMode] || {};
    
    // Support base layout property
    const savedLayout = savedLayoutObj.positions || savedLayoutObj;
    const baseLayout = savedLayoutObj.base || 'clustered';
    
    const fill = this._config.fill !== false;
    const width = fill ? this._width : safeDimension(this._config.width, 1000);
    const height = fill ? this._height : safeDimension(this._config.height, 600);

    // Phone labels follow the current map width in every mode (the placer used
    // to be the only writer, so concentric/grid/force kept the last clustered
    // run's width); the placer only reads it.
    this._narrowMap = width < 420;

    const isCustom = !['clustered', 'concentric', 'force', 'grid'].includes(this._layoutMode);
    const layoutToRun = isCustom ? baseLayout : this._layoutMode;
    
    if (layoutToRun !== 'force' || !isResize) {
      this._snapshotPrevSeg();
      this._nodes = {};
    }

    if (layoutToRun === 'concentric') {
      this._calculateConcentricLayout(newNodes, width, height);
      this._placeChainOverHeld(newNodes, newEdges, width, height);
    } else if (layoutToRun === 'force') {
      if (!isResize) {
        this._calculateClusteredLayout(newNodes, newEdges, width, height);
        this._pinChain();
      }
      this._startForceSimulation(width, height);
    } else if (layoutToRun === 'grid') {
      this._calculateGridLayout(newNodes, newEdges, width, height);
      this._placeChainOverHeld(newNodes, newEdges, width, height);
    } else {
      this._calculateClusteredLayout(newNodes, newEdges, width, height);
    }
    
    // Apply saved positions
    if (isCustom) {
      const savedIds = this._applySavedPositions(savedLayout);
      const ctx = layoutToRun === 'clustered' ? this._segCtx : null;
      if (ctx && savedIds.size > 0) {
        const inSeg = new Set();
        const walk = (id) => { if (inSeg.has(id)) return; inSeg.add(id); (ctx.adj[id] || []).forEach(walk); };
        ctx.roots.forEach(walk);
        if ([...inSeg].some(id => this._nodes[id] && !savedIds.has(id))) {
          if (!this._placeSegmentsOrFallback(ctx.roots, ctx.adj, ctx.width, ctx.height, ctx.rawNodes, savedIds)) {
            // The placer failed: plain clustered layout, then saved positions again.
            this._calculateClusteredLayout(newNodes, newEdges, ctx.width, ctx.height, true);
            this._segCtx = null;
            this._applySavedPositions(savedLayout);
          }
        }
      }
    }
  }

  // Remember the previous poll's placed converter path before this._nodes is reset,
  // so a fresh search (area rename, growth) can try its exact placement as one
  // more candidate. Only the chain nodes and S: the rest is re-laid every poll anyway.
  _snapshotPrevSeg() {
    const ctx = this._segCtx;
    this._prevSeg = null;
    this._prevParams = null;
    if (!ctx || !ctx.roots || !ctx.roots.length || !this._nodes || !Object.keys(this._nodes).length) return;
    const prev = {};
    const seen = new Set();
    const walk = (id) => { if (seen.has(id)) return; seen.add(id); (ctx.adj[id] || []).forEach(walk); };
    ctx.roots.forEach(walk);
    ctx.roots.forEach(a0 => {
      const s = ctx.rawNodes && ctx.rawNodes[a0] && ctx.rawNodes[a0].parentId;
      if (s) seen.add(s);
    });
    seen.forEach(id => {
      const n = this._nodes[id];
      if (n && Number.isFinite(n.x) && Number.isFinite(n.y)) prev[id] = [n.x, n.y];
    });
    if (Object.keys(prev).length) this._prevSeg = prev;
    if (ctx.params) this._prevParams = ctx.params;
  }

  // D17: concentric and grid draw the converter path as one chain too. Their own
  // layout holds every non-segment node fixed; the shared placer draws the chain
  // from the held S around the held obstacles. On failure the plain mode layout
  // stays (as D9 [1] for clustered).
  _placeChainOverHeld(newNodes, newEdges, width, height) {
    const { adj, segRoots } = this._treePass(newNodes, newEdges);
    if (segRoots.size === 0) { this._segCtx = null; return; }
    const inSeg = new Set();
    const walk = (id) => { if (inSeg.has(id)) return; inSeg.add(id); (adj[id] || []).forEach(walk); };
    [...segRoots].forEach(walk);
    // The AP's client fan would blanket the held map with lines through any chain
    // corridor (Q1=A fallout). Seat a device with a large all-leaf clientele (the
    // access point) up and right of its held parent with its clients in two rows,
    // the clustered rule (T10). Only with a path on the map; without one (and the
    // option-off F' comparison) the mode layouts stay exactly as before.
    const isLeafEp = (id) => (adj[id] || []).length === 0 && newNodes[id] &&
      newNodes[id].kind === 'endpoint' && !isMediaConverter(newNodes[id]);
    const byName = (a, b) => {
      const nameA = newNodes[a]?.attrs?.name || a.split(':').pop();
      const nameB = newNodes[b]?.attrs?.name || b.split(':').pop();
      return nameA.localeCompare(nameB);
    };
    const lim2 = width < 420 ? 5 : 8;
    Object.keys(newNodes).forEach(id => {
      const n = newNodes[id];
      if (!n || n.kind !== 'device' || inSeg.has(id)) return;
      const kids = (adj[id] || []).filter(isLeafEp);
      if (!(kids.length > 30 && (adj[id] || []).every(isLeafEp))) return;
      const pId = n.parentId;
      const p = pId && this._nodes[pId];
      if (!p || !Number.isFinite(p.x)) return;
      const HR = 145;
      const seated = { ...n, id, x: p.x + HR * Math.SQRT1_2, y: p.y - HR * Math.SQRT1_2 };
      seated.x = Math.max(50, Math.min(width - 50, seated.x));
      seated.y = Math.max(50, Math.min(height - 50, seated.y));
      this._nodes[id] = seated;
      this._placeClusterNodes(seated, kids.slice().sort(byName), true, newNodes, width, height);
      // The ring must clear S itself (a shifted ring can land on it): push the
      // seated unit (AP plus ring) out along the smallest on-map translation,
      // else the smallest one. Trigger-based: maps with room never take this branch.
      const e = 14 + 6 + lim2;
      let rx0 = Infinity, rx1 = -Infinity, ry0 = Infinity, ry1 = -Infinity;
      kids.forEach(k => {
        const n = this._nodes[k];
        if (!n || !Number.isFinite(n.x)) return;
        if (n.x - 6 < rx0) rx0 = n.x - 6;
        if (n.x + 6 > rx1) rx1 = n.x + 6;
        if (n.y - 6 < ry0) ry0 = n.y - 6;
        if (n.y + 6 > ry1) ry1 = n.y + 6;
      });
      if (rx0 !== Infinity && p.x > rx0 - e && p.x < rx1 + e && p.y > ry0 - e && p.y < ry1 + e) {
        const opts = [
          { dx: (rx0 - e) - p.x, dy: 0 }, { dx: (rx1 + e) - p.x, dy: 0 },
          { dx: 0, dy: (ry0 - e) - p.y }, { dx: 0, dy: (ry1 + e) - p.y },
        ];
        const inMap = (dx, dy) => rx0 + dx >= 30 && rx1 + dx <= width - 30 && ry0 + dy >= 30 && ry1 + dy <= height - 30;
        opts.sort((a, b) => (Math.hypot(a.dx, a.dy) + (inMap(a.dx, a.dy) ? 0 : 1e9)) -
          (Math.hypot(b.dx, b.dy) + (inMap(b.dx, b.dy) ? 0 : 1e9)));
        const push = opts[0];
        if (push.dx || push.dy) {
          seated.x += push.dx; seated.y += push.dy;
          this._nodes[id] = seated;
          kids.forEach(k => {
            const n = this._nodes[k];
            if (n && Number.isFinite(n.x)) { n.x += push.dx; n.y += push.dy; }
          });
        }
      }
    });
    // S is the path's anchor and stays held; a held neighbour sitting on it (the
    // grid's adjacent gateway column) would fail the path clearance by itself.
    // Push such a neighbour out to the clearance the harness allows, along the
    // S axis. Trigger-based: maps with room never take this branch.
    [...segRoots].forEach(a0 => {
      const sId = newNodes[a0]?.parentId;
      const S = this._nodes[sId];
      if (!S) return;
      Object.keys(this._nodes).forEach(id => {
        if (inSeg.has(id) || id === sId) return;
        const o = this._nodes[id];
        if (!o || o.kind !== 'device' || !Number.isFinite(o.x)) return;
        const dist = Math.hypot(o.x - S.x, o.y - S.y) || 1;
        const need = 14 + 14 + lim2 + 2 - dist;
        if (need <= 0) return;
        const a = Math.atan2(o.y - S.y, o.x - S.x);
        o.x = S.x + (dist + need) * Math.cos(a);
        o.y = S.y + (dist + need) * Math.sin(a);
      });
    });
    const fixed = new Set(Object.keys(this._nodes).filter(id => !inSeg.has(id)));
    this._segCtx = { roots: [...segRoots], adj, rawNodes: newNodes, width, height, params: {} };
    if (!this._placeSegmentsOrFallback([...segRoots], adj, width, height, newNodes, fixed, false)) {
      this._segCtx = null;
    }
  }

  // D17: in force the clustered run already placed the chain; pin the placed group
  // (S, the chain, S's leaves) so the simulation settles the rest around it. The
  // placer chose their label sides, and the sim keeps them (it clears the others).
  _pinChain() {
    const ctx = this._segCtx;
    if (!ctx) return;
    const isLeaf = (id) => (ctx.adj[id] || []).length === 0 && ctx.rawNodes[id] &&
      ctx.rawNodes[id].kind === 'endpoint' && !isMediaConverter(ctx.rawNodes[id]);
    const pinned = new Set();
    const walk = (id) => { if (pinned.has(id)) return; pinned.add(id); (ctx.adj[id] || []).forEach(walk); };
    ctx.roots.forEach(walk);
    ctx.roots.forEach(a0 => {
      const s = ctx.rawNodes[a0] && ctx.rawNodes[a0].parentId;
      if (s && this._nodes[s]) {
        pinned.add(s);
        (ctx.adj[s] || []).filter(c => ctx.roots.indexOf(c) < 0 && isLeaf(c)).forEach(c => pinned.add(c));
      }
    });
    pinned.forEach(id => { if (this._nodes[id]) this._nodes[id].fixed = true; });
  }

  _calculateGridLayout(newNodes, newEdges, width, height) {
    // 1. BFS to determine parentId of each node based on newEdges
    const visited = new Set();
    const roots = [];
    
    // Identify gateways/routers/firewalls as primary roots (D8c: plus APs that
    // keep their pre-0.1.16 root spot)
    Object.keys(newNodes).forEach(id => {
      const node = newNodes[id];
      if (node.kind === 'device' && isLayoutRoot(node, id)) {
        roots.push(id);
        visited.add(id);
      }
    });
    
    // Build adjacency list for BFS
    const neighbors = {};
    Object.keys(newNodes).forEach(id => neighbors[id] = []);
    
    (newEdges || []).forEach(edge => {
      if (newNodes[edge.src] && newNodes[edge.dst]) {
        neighbors[edge.src].push({ to: edge.dst });
        neighbors[edge.dst].push({ to: edge.src });
      }
    });
    
    const queue = [...roots];
    while (queue.length > 0) {
      const current = queue.shift();
      const nbs = neighbors[current] || [];
      nbs.sort((a, b) => bfsNodeRank(newNodes[a.to]) - bfsNodeRank(newNodes[b.to]));
      
      nbs.forEach(nb => {
        if (!visited.has(nb.to)) {
          visited.add(nb.to);
          newNodes[nb.to].parentId = current;
          queue.push(nb.to);
        }
      });
    }
    
    // Secondary roots for disconnected devices
    Object.keys(newNodes).forEach(id => {
      const node = newNodes[id];
      if (!visited.has(id) && node.kind === 'device') {
        roots.push(id);
        visited.add(id);
        
        const subQueue = [id];
        while (subQueue.length > 0) {
          const current = subQueue.shift();
          const nbs = neighbors[current] || [];
          nbs.sort((a, b) => bfsNodeRank(newNodes[a.to]) - bfsNodeRank(newNodes[b.to]));
          
          nbs.forEach(nb => {
            if (!visited.has(nb.to)) {
              visited.add(nb.to);
              newNodes[nb.to].parentId = current;
              subQueue.push(nb.to);
            }
          });
        }
      }
    });

    // 2. Categorize devices into gateways and parents
    const gateways = [];
    const parents = [];
    const endpoints = [];
    
    Object.entries(newNodes).forEach(([id, node]) => {
      const n = { ...node, id };
      if (node.kind === 'device' || isMediaConverter(n)) {
        // CP3 r3: the gateway column holds what 0.1.15 put there — gateways by
        // the old substring rule, i.e. isGatewayNode plus legacy-rooted APs.
        const isGateway = isGatewayNode(n) || (node.kind === 'device' && isLegacyRootedAP(n, id));
        if (isGateway) {
          gateways.push(n);
        } else {
          parents.push(n);
        }
      } else {
        endpoints.push(n);
      }
    });

    parents.sort((a, b) => (a.attrs?.name || a.id).localeCompare(b.attrs?.name || b.id));
    gateways.sort((a, b) => (a.attrs?.name || a.id).localeCompare(b.attrs?.name || b.id));

    // Group endpoints by parentId
    const endpointsByParent = {};
    const orphanEndpoints = [];
    
    endpoints.forEach(ep => {
      const pId = ep.parentId;
      if (pId) {
        if (!endpointsByParent[pId]) {
          endpointsByParent[pId] = [];
        }
        endpointsByParent[pId].push(ep);
      } else {
        orphanEndpoints.push(ep);
      }
    });

    // Sort endpoints alphabetically within their parent's list
    Object.keys(endpointsByParent).forEach(pId => {
      endpointsByParent[pId].sort((a, b) => (a.attrs?.name || a.id).localeCompare(b.attrs?.name || b.id));
    });
    orphanEndpoints.sort((a, b) => (a.attrs?.name || a.id).localeCompare(b.attrs?.name || b.id));

    // Calculate dynamic rows target
    const targetRows = Math.max(1, Math.min(5, Math.ceil(Math.sqrt(endpoints.length / 2))));

    // Allocate columns horizontally
    const columnAllocations = [];
    let currentColumnStart = 1;
    
    const allocate = (device, isOrphans = false) => {
      const eps = isOrphans ? orphanEndpoints : (endpointsByParent[device.id] || []);
      let colsForDevice = 0;
      if (eps.length > 0) {
        colsForDevice = Math.ceil(eps.length / targetRows);
      } else if (!isOrphans) {
        colsForDevice = 1;
      }
      
      if (colsForDevice > 0) {
        columnAllocations.push({
          id: isOrphans ? 'orphans' : device.id,
          device: isOrphans ? null : device,
          isOrphans,
          startCol: currentColumnStart,
          endCol: currentColumnStart + colsForDevice - 1,
          eps: eps
        });
        currentColumnStart += colsForDevice;
      }
    };
    
    gateways.forEach(g => allocate(g));
    parents.forEach(p => allocate(p));
    if (orphanEndpoints.length > 0) {
      allocate(null, true);
    }
    
    const totalCols = currentColumnStart - 1;
    const colSpacing = totalCols > 0 ? (width / (totalCols + 1)) : width / 2;

    // Position each device and its endpoints
    columnAllocations.forEach((alloc, idx) => {
      const centerCol = (alloc.startCol + alloc.endCol) / 2;
      const xPos = colSpacing * centerCol;
      
      const yFactor = height / 1000;
      if (alloc.device) {
        newNodes[alloc.device.id].x = xPos;
        const isGateway = gateways.some(g => g.id === alloc.device.id);
        if (isGateway) {
          newNodes[alloc.device.id].y = 150 * yFactor;
        } else {
          // Stagger parents
          newNodes[alloc.device.id].y = ((idx % 2 === 0) ? 310 : 370) * yFactor;
        }
      }
      
      const eps = alloc.eps;
      if (eps.length > 0) {
        const localCols = alloc.endCol - alloc.startCol + 1;
        eps.forEach((ep, epIdx) => {
          const colOffset = epIdx % localCols;
          const rowIdx = Math.floor(epIdx / localCols);
          const epCol = alloc.startCol + colOffset;
          
          newNodes[ep.id].x = colSpacing * epCol;
          newNodes[ep.id].y = (550 + rowIdx * 100) * yFactor;
        });
      }
    });

    // Make sure all nodes are mapped back to this._nodes
    this._nodes = {};
    Object.entries(newNodes).forEach(([id, node]) => {
      this._nodes[id] = {
        ...node,
        id,
        x: node.x || 500,
        y: node.y || 500
      };
    });
  }

  _calculateConcentricLayout(newNodes, width, height) {
    const center_x = width / 2;
    const center_y = height / 2;
    const gateways = []; const switches = []; const converters = []; const aps = []; const endpoints = [];
    
    Object.entries(newNodes).forEach(([id, node]) => {
      const name = node.attrs?.name || id.split(':').pop();
      const n = { ...node, id };
      if (node.kind === 'device') {
        // D8c/CP3 r3: the center holds what 0.1.15 centered — gateways by the old
        // substring rule, i.e. isGatewayNode plus legacy-rooted APs. The AP ring
        // below keeps the Q1=A identity test (a name-only "Access Point …" AP
        // without a gateway word sits on the switch ring, as 0.1.15 placed it).
        const isGateway = isGatewayNode(n) || isLegacyRootedAP(n, id);
        const isAP = (n.attrs && n.attrs.is_ap) || name.startsWith('AP') || name.toLowerCase().startsWith('ap ') || name.toLowerCase().startsWith('ap-') || name.toLowerCase() === 'ap';
        if (isGateway) gateways.push(n);
        else if (isAP) aps.push(n);
        else switches.push(n);
      } else if (isMediaConverter(n)) converters.push(n);
      else if (node.kind === 'endpoint') endpoints.push(n);
    });
    
    aps.sort((a, b) => a.attrs.name.localeCompare(b.attrs.name));
    converters.sort((a, b) => (a.attrs?.name || '').localeCompare(b.attrs?.name || ''));
    endpoints.sort((a, b) => (a.attrs.name || '').localeCompare(b.attrs.name || ''));
    
    gateways.forEach((node, i) => { node.x = center_x; node.y = center_y - 50 + (i * 50); this._nodes[node.id] = node; });
    
    const switchRadius = Math.min(width, height) * 0.18;
    switches.forEach((node, i) => {
      const angle = (2 * Math.PI * i) / (switches.length || 1);
      node.x = center_x + switchRadius * Math.cos(angle);
      node.y = center_y + switchRadius * Math.sin(angle);
      this._nodes[node.id] = node;
    });
    
    const converterRadius = Math.min(width, height) * 0.26;
    converters.forEach((node, i) => {
      const angle = (2 * Math.PI * i) / (converters.length || 1);
      node.x = center_x + converterRadius * Math.cos(angle);
      node.y = center_y + converterRadius * Math.sin(angle);
      this._nodes[node.id] = node;
    });
    
    const apRadius = Math.min(width, height) * 0.33;
    aps.forEach((node, i) => {
      const angle = (2 * Math.PI * i) / (aps.length || 1);
      node.x = center_x + apRadius * Math.cos(angle);
      node.y = center_y + apRadius * Math.sin(angle);
      this._nodes[node.id] = node;
    });
    
    const endpointRadius = Math.min(width, height) * 0.47;
    endpoints.forEach((node, i) => {
      const angle = (2 * Math.PI * i) / (endpoints.length || 1);
      node.x = center_x + endpointRadius * Math.cos(angle);
      node.y = center_y + endpointRadius * Math.sin(angle);
      this._nodes[node.id] = node;
    });
  }

  // The tree pass shared by the clustered layout and the converter-path overlay in
  // concentric/grid (D17): BFS from the gateways over the edges, then the converter
  // segment roots (a converter whose tree parent is not a converter). Sets parentId
  // on newNodes. The same pass in every mode chains the same converters.
  _treePass(newNodes, newEdges, skipSegments = false) {
    const adj = {}; // parent -> list of children
    const visited = new Set();
    const roots = [];
    
    // Step 1: Identify gateways/routers/firewalls as primary roots (D8c: plus
    // APs that keep their pre-0.1.16 root spot)
    Object.keys(newNodes).forEach(id => {
      const node = newNodes[id];
      if (node.kind === 'device' && isLayoutRoot(node, id)) {
        roots.push(id);
        visited.add(id);
      }
    });

    // Step 2: Build an undirected adjacency list of connections for BFS traversal.
    // This allows us to find parent-child directions dynamically based on path distance from root.
    const neighbors = {};
    Object.keys(newNodes).forEach(id => neighbors[id] = []);
    
    newEdges.forEach(edge => {
      if (newNodes[edge.src] && newNodes[edge.dst]) {
        neighbors[edge.src].push({ to: edge.dst, kind: edge.kind });
        neighbors[edge.dst].push({ to: edge.src, kind: edge.kind });
      }
    });
    
    // BFS queue starting with primary roots
    const queue = [...roots];
    
    while (queue.length > 0) {
      const current = queue.shift();
      const nbs = neighbors[current] || [];
      
      // Sort neighbors: traverse device nodes (switches/APs), then media
      // converters, before endpoints. This helps group devices together in
      // the tree hierarchy.
      nbs.sort((a, b) => bfsNodeRank(newNodes[a.to]) - bfsNodeRank(newNodes[b.to]));
      
      nbs.forEach(nb => {
        if (!visited.has(nb.to)) {
          visited.add(nb.to);
          if (!adj[current]) adj[current] = [];
          adj[current].push(nb.to);
          newNodes[nb.to].parentId = current;
          queue.push(nb.to);
        }
      });
    }
    
    // Step 3: Find secondary roots (e.g. disconnected switches or APs)
    Object.keys(newNodes).forEach(id => {
      const node = newNodes[id];
      if (!visited.has(id) && node.kind === 'device') {
        roots.push(id);
        visited.add(id);
        
        const subQueue = [id];
        while (subQueue.length > 0) {
          const current = subQueue.shift();
          const nbs = neighbors[current] || [];
          nbs.sort((a, b) => bfsNodeRank(newNodes[a.to]) - bfsNodeRank(newNodes[b.to]));
          
          nbs.forEach(nb => {
            if (!visited.has(nb.to)) {
              visited.add(nb.to);
              if (!adj[current]) adj[current] = [];
              adj[current].push(nb.to);
              newNodes[nb.to].parentId = current;
              subQueue.push(nb.to);
            }
          });
        }
      }
    });
    
    // Converter segments: a media converter whose tree parent is not a converter starts a
    // segment. Its subtree is placed by _placeConverterSegments after the normal layout,
    // so the path reads as one chain into free space. Empty without converters (or when
    // the placer already failed for this layout: skipSegments, plain tree placement).
    const segRoots = new Set();
    if (!skipSegments) Object.keys(newNodes).forEach(id => {
      const p = newNodes[id].parentId;
      if (visited.has(id) && isMediaConverter(newNodes[id]) && p && (adj[p] || []).includes(id) &&
          !isMediaConverter(newNodes[p])) {
        segRoots.add(id);
      }
    });
    return { roots, adj, segRoots, visited };
  }

  // A parent whose children are all leaf endpoints (e.g. AP clients or switch access port
  // clients) gets them in a clean circle directly around it: one ring as in 0.1.13, or (twoRows)
  // two staggered rows 14 px apart with the dots of a row 14 px apart. Shared by the
  // clustered tree pass and the concentric/grid path overlay (D17); rawNodes carries
  // the node copies to spread (parentId rides along where the caller set it).
  _placeClusterNodes(node, children, twoRows, rawNodes, width, height, clampOnly = false) {
    const numChildren = children.length;
    const clusterRadius = twoRows ? Math.max(65, (14 * numChildren) / (4 * Math.PI))
      : Math.min(65 + numChildren * 2.5, 120);
    // An odd count in two rows would put the last and first dots side by side in
    // one row, so lay out one extra slot and leave it empty; even counts and the
    // one-row circle keep their exact positions.
    const slots = (twoRows && numChildren % 2 === 1) ? numChildren + 1 : numChildren;
    const pts = children.map((childId, idx) => {
      const angle = (2 * Math.PI * idx) / slots;
      const rr = clusterRadius + (twoRows && idx % 2 ? 14 : 0);
      return [node.x + rr * Math.cos(angle), node.y + rr * Math.sin(angle)];
    });
    // D14: where the circle would put dots outside the map, the whole cluster
    // shifts inward by the overflow (all its dots by the same offset, the parent
    // unchanged); in two-row mode the rows keep their spacing. Per-dot clamping
    // used to stack the overflowed dots on each other.
    // D8c round 2: without a converter path there is no corridor to protect, so
    // the ring keeps the 0.1.13 positions exactly (per-dot clamp, no shift) and
    // F' stays clean on option-off payloads.
    let dx = 0, dy = 0;
    if (!clampOnly && pts.length) {
      const xs = pts.map(p => p[0]), ys = pts.map(p => p[1]);
      const minX = Math.min(...xs), maxX = Math.max(...xs);
      const minY = Math.min(...ys), maxY = Math.max(...ys);
      const lo = 30, hiX = width - 30, hiY = height - 30;
      if (minX < lo || maxX > hiX) dx = (minX < lo && maxX > hiX) ? (lo + hiX) / 2 - (minX + maxX) / 2 : (minX < lo ? lo - minX : hiX - maxX);
      if (minY < lo || maxY > hiY) dy = (minY < lo && maxY > hiY) ? (lo + hiY) / 2 - (minY + maxY) / 2 : (minY < lo ? lo - minY : hiY - maxY);
    }
    children.forEach((childId, idx) => {
      const childNode = { ...rawNodes[childId], id: childId };
      if (clampOnly) {
        childNode.x = Math.max(30, Math.min(width - 30, pts[idx][0]));
        childNode.y = Math.max(30, Math.min(height - 30, pts[idx][1]));
      } else {
        childNode.x = pts[idx][0] + dx;
        childNode.y = pts[idx][1] + dy;
      }
      this._nodes[childId] = childNode;
    });
  }

  _calculateClusteredLayout(newNodes, newEdges, width, height, skipSegments = false, freezeInfra = true) {
    const center_x = width / 2;
    const center_y = height / 2;
    const aspectRatio = width / height;

    this._nodes = {};

    const { roots, adj, segRoots, visited } = this._treePass(newNodes, newEdges, skipSegments);
    const ownChildren = (id) => (adj[id] || []).filter(c => !segRoots.has(c));
    const hasSegChild = (id) => (adj[id] || []).some(c => segRoots.has(c));

    // Step 4: Track orphan/unconnected nodes
    const orphans = [];
    Object.keys(newNodes).forEach(id => {
      if (!visited.has(id)) {
        orphans.push(id);
      }
    });
    
    // Step 5: Helper function to recursively count descendants for sector weighting
    const descendantCounts = {};
    const getDescendantCount = (nodeId) => {
      if (descendantCounts[nodeId] !== undefined) {
        return descendantCounts[nodeId];
      }
      const children = adj[nodeId] || [];
      if (children.length === 0) {
        descendantCounts[nodeId] = 1;
        return 1;
      }
      let count = 0;
      children.forEach(childId => {
        count += getDescendantCount(childId);
      });
      descendantCounts[nodeId] = count;
      return count;
    };
    
    // A parent whose children are all leaf endpoints (e.g. AP clients or switch access port
    // clients) gets them in a clean circle directly around it: one ring as in 0.1.13, or (twoRows)
    // two staggered rows 14 px apart with the dots of a row 14 px apart.
    const isLeafEndpoint = (cId) => {
      const child = newNodes[cId];
      return child?.kind === 'endpoint' && !isMediaConverter(child) && (adj[cId] || []).length === 0;
    };
    const placeCluster = (node, children, twoRows = false) =>
      // D8c round 2: without a converter path the ring keeps the 0.1.13 positions
      // exactly (per-dot clamp, no shift) so option-off F' stays clean.
      this._placeClusterNodes(node, children, twoRows, newNodes, width, height, segRoots.size === 0);

    // Step 6: Recursive positioning function
    const positionSubtree = (nodeId, depth, parentX, parentY, startAngle, endAngle) => {
      const node = { ...newNodes[nodeId], id: nodeId };
      const midAngle = (startAngle + endAngle) / 2;
      // While a converter path is drawn, a device whose children are all leaf
      // endpoints and many (the access point's clients) would bury its parent and
      // the path corridor under its ring. Seat it up and right of its parent, clear
      // of both, with its clients in two staggered rows. Fixed offset and rows, no
      // jitter: client churn must not move it. Only with a path on the map, so maps
      // without one (and the option-off F' comparison) lay out exactly as before.
      const kidIds = (adj[nodeId] || []);
      if (depth > 0 && segRoots.size > 0 && node.kind === 'device' &&
          kidIds.length > 30 && kidIds.every(isLeafEndpoint)) {
        const HR = 145;
        node.x = parentX + HR * Math.SQRT1_2;
        node.y = parentY - HR * Math.SQRT1_2;
        node.x = Math.max(50, Math.min(width - 50, node.x));
        node.y = Math.max(50, Math.min(height - 50, node.y));
        this._nodes[nodeId] = node;
        const kids = kidIds.slice().sort((a, b) => {
          const nameA = newNodes[a]?.attrs?.name || a.split(':').pop();
          const nameB = newNodes[b]?.attrs?.name || b.split(':').pop();
          return nameA.localeCompare(nameB);
        });
        placeCluster(node, kids, true);
        return;
      }

      let r = 0;
      if (depth > 0) {
        const isAP = (node.attrs && node.attrs.is_ap) || nodeId.includes(':ap:') || (node.attrs?.name && (node.attrs.name.startsWith('AP') || node.attrs.name.toLowerCase().startsWith('ap ') || node.attrs.name.toLowerCase().startsWith('ap-') || node.attrs.name.toLowerCase() === 'ap'));
        const isSwitch = node.kind === 'device' && !isAP;
        
        // Dynamic radius steps scaled based on height
        const radiusStep = Math.min(width, height) * 0.16;
        const minEndpointRadius = Math.min(width, height) * 0.42;
        
        const isMC = isMediaConverter(node);
        if (isSwitch || isMC) {
          r = depth * radiusStep;
        } else if (isAP) {
          r = depth * radiusStep;
        } else {
          // Push endpoints to a larger radius to avoid overlapping switch levels
          r = Math.max(depth * radiusStep, minEndpointRadius);
        }
      }
      
      if (depth === 0) {
        node.x = parentX;
        node.y = parentY;
      } else {
        node.x = center_x + r * Math.cos(midAngle);
        node.y = center_y + r * Math.sin(midAngle);
      }
      
      // Jitter slightly to handle exact overlaps
      node.x += (Math.random() - 0.5) * 2;
      node.y += (Math.random() - 0.5) * 2;
      
      // Keep within bounds
      node.x = Math.max(50, Math.min(width - 50, node.x));
      node.y = Math.max(50, Math.min(height - 50, node.y));
      
      this._nodes[nodeId] = node;
      
      const children = ownChildren(nodeId);
      if (children.length === 0) return;
      
      // Sort children alphabetically by name/friendly name to keep layout deterministic
      children.sort((a, b) => {
        const nameA = newNodes[a]?.attrs?.name || a.split(':').pop();
        const nameB = newNodes[b]?.attrs?.name || b.split(':').pop();
        return nameA.localeCompare(nameB);
      });
      
      // If all children are endpoints (e.g. AP clients or switch access port clients),
      // arrange them in a clean circular cluster directly around this parent device node!
      // With a path on the map a large one goes in two staggered rows (D15's rule for
      // room arcs, same trigger); without one the 0.1.13 ring is kept exactly.
      if (children.every(isLeafEndpoint) && children.length > 0 && !hasSegChild(nodeId)) {
        placeCluster(node, children, segRoots.size > 0 && children.length > 30);
        return;
      }

      const weights = children.map(childId => getDescendantCount(childId));
      const totalWeight = weights.reduce((sum, w) => sum + w, 0);
      
      let currentAngle = startAngle;
      const sectorWidth = endAngle - startAngle;
      
      const nodeIsMC = isMediaConverter(node);
      children.forEach((childId, idx) => {
        const weight = weights[idx];
        const childSectorWidth = sectorWidth * (weight / totalWeight);
        const step = (nodeIsMC || isMediaConverter(newNodes[childId])) ? 0.5 : 1;
        positionSubtree(childId, depth + step, node.x, node.y, currentAngle, currentAngle + childSectorWidth);
        currentAngle += childSectorWidth;
      });
    };
    
    // Step 7: Lay out root nodes
    if (roots.length === 1) {
      positionSubtree(roots[0], 0, center_x, center_y, 0, 2 * Math.PI);
    } else if (roots.length > 1) {
      const rootRadius = 100;
      // Calculate total weights of all roots to distribute sectors proportionally
      const rootWeights = roots.map(rId => getDescendantCount(rId));
      const totalRootWeight = rootWeights.reduce((sum, w) => sum + w, 0);
      
      let currentAngle = 0;
      roots.forEach((rootId, idx) => {
        const weight = rootWeights[idx];
        const sectorWidth = 2 * Math.PI * (weight / totalRootWeight);
        const midAngle = currentAngle + sectorWidth / 2;
        
        const rx = center_x + rootRadius * Math.cos(midAngle);
        const ry = center_y + rootRadius * Math.sin(midAngle);
        
        const node = { ...newNodes[rootId], id: rootId, x: rx, y: ry };
        this._nodes[rootId] = node;
        
        const children = ownChildren(rootId);
        // With a converter path on the map, a root whose children are all leaf endpoints (an
        // access point named like a gateway) keeps them in a circle around itself, as a non-root
        // parent does, instead of a ring around the whole map: the path needs that space.
        if (segRoots.size > 0 && children.length > 0 && children.every(isLeafEndpoint) && !hasSegChild(rootId)) {
          children.sort((a, b) => {
            const nameA = newNodes[a]?.attrs?.name || a.split(':').pop();
            const nameB = newNodes[b]?.attrs?.name || b.split(':').pop();
            return nameA.localeCompare(nameB);
          });
          // Below 600 px wide a large one goes in two staggered rows, to leave the path room.
          // With a path on the map the rows apply at every width (the ring must keep
          // 12 px dot spacing); without one the 0.1.13 ring is kept exactly.
          placeCluster(node, children, (width < 600 || segRoots.size > 0) && children.length > 30);
        } else if (children.length > 0) {
          const childWeights = children.map(cId => getDescendantCount(cId));
          const totalChildWeight = childWeights.reduce((sum, w) => sum + w, 0);
          
          let childAngle = currentAngle;
          children.forEach((childId, cIdx) => {
            const cWeight = childWeights[cIdx];
            const childSectorWidth = sectorWidth * (cWeight / totalChildWeight);
            const step = (isMediaConverter(newNodes[rootId]) || isMediaConverter(newNodes[childId])) ? 0.5 : 1;
            positionSubtree(childId, step, rx, ry, childAngle, childAngle + childSectorWidth);
            childAngle += childSectorWidth;
          });
        }
        
        currentAngle += sectorWidth;
      });
    }
    
    // Step 8: Lay out orphan/unconnected nodes in a neat grid at the bottom
    if (orphans.length > 0) {
      orphans.sort((a, b) => {
        const nameA = newNodes[a]?.attrs?.name || a.split(':').pop();
        const nameB = newNodes[b]?.attrs?.name || b.split(':').pop();
        return nameA.localeCompare(nameB);
      });
      
      const colWidth = 70;
      const rowHeight = 40;
      const margin = 50;
      const usableWidth = width - 2 * margin;
      const cols = Math.max(1, Math.floor(usableWidth / colWidth));
      
      orphans.forEach((id, idx) => {
        const col = idx % cols;
        const row = Math.floor(idx / cols);
        const node = { ...newNodes[id], id };
        
        node.x = margin + col * colWidth + (colWidth / 2);
        node.y = height - margin - row * rowHeight;
        node.isOrphan = true;
        node.fixed = true;
        
        this._nodes[id] = node;
      });
    }

    // D16: while a converter path is drawn, the shared infrastructure (S, access
    // points and gateways with their subtrees) keeps its map positions across polls
    // at the same size. Client churn otherwise reshuffles sectors and jitter, and the
    // path would re-place over pixel noise. Only with a path on the map, so maps
    // without one (and the option-off F-prime comparison) lay out exactly as before.
    // (T12's concentric/grid pass uses its own held positions and bypasses this.)
    if (segRoots.size > 0 && freezeInfra !== false) {
      if (!this._infraPos) this._infraPos = new Map();
      const infra = new Set();
      segRoots.forEach(a0 => { const s = newNodes[a0]?.parentId; if (s && this._nodes[s]) infra.add(s); });
      Object.keys(newNodes).forEach(id => {
        const n = newNodes[id];
        if (!n || infra.has(id) || segRoots.has(id)) return;
        if ((n.attrs && n.attrs.is_ap) || (n.kind === 'device' && isGatewayNode(n, id))) {
          const walk = (x) => {
            if (infra.has(x) || segRoots.has(x) || !this._nodes[x]) return;
            infra.add(x);
            (adj[x] || []).forEach(walk);
          };
          walk(id);
        }
      });
      const ikey = [...infra].sort().join(',') + '|' + Math.round(width) + 'x' + Math.round(height);
      const kept = this._infraPos.get(ikey);
      if (kept) {
        kept.forEach((p, id) => { if (this._nodes[id]) { this._nodes[id].x = p[0]; this._nodes[id].y = p[1]; } });
        // The access-point ring is deterministic from its parent: recompute it around
        // the restored parent (same two-row rule as the tree pass).
        infra.forEach(id => {
          const n = this._nodes[id];
          if (!n || !(n.attrs && n.attrs.is_ap)) return;
          const kids = (adj[id] || []).slice().sort((a, b) => {
            const nameA = newNodes[a]?.attrs?.name || a.split(':').pop();
            const nameB = newNodes[b]?.attrs?.name || b.split(':').pop();
            return nameA.localeCompare(nameB);
          });
          if (kids.length > 30 && kids.every(isLeafEndpoint)) placeCluster(n, kids, true);
        });
      } else {
        this._infraPos.set(ikey, new Map([...infra].map(id => [id, [this._nodes[id].x, this._nodes[id].y]])));
      }
      // Continuity (H6/D16): the same node set at the same size re-lays to the same
      // tree. Restore every non-chain node to its previous map position, so a rename
      // or a repeated poll searches from identical geometry (only the chain re-places
      // around the new labels). A changed node set (churn, growth, first path) keeps
      // the tree positions, as before; the chain itself is always placed fresh.
      const inSeg = new Set();
      {
        const walk = (id) => { if (inSeg.has(id)) return; inSeg.add(id); (adj[id] || []).forEach(walk); };
        segRoots.forEach(walk);
      }
      const tkey = Object.keys(newNodes).sort().join(',') + '|' + Math.round(width) + 'x' + Math.round(height);
      const tsnap = this._treeSnap;
      if (tsnap && tsnap.key === tkey) {
        tsnap.pos.forEach((p, id) => {
          if (!inSeg.has(id) && this._nodes[id]) { this._nodes[id].x = p[0]; this._nodes[id].y = p[1]; }
        });
      }
      this._treeSnap = { key: tkey, pos: new Map(Object.keys(this._nodes).map(id => [id, [this._nodes[id].x, this._nodes[id].y]])) };
    }
    // Kept for a custom layout: segment nodes without a saved position are placed again
    // around the saved ones (see _calculateLayout).
    this._segCtx = segRoots.size > 0 ? { roots: [...segRoots], adj, rawNodes: newNodes, width, height, params: {} } : null;
    if (segRoots.size > 0 && !this._placeSegmentsOrFallback([...segRoots], adj, width, height, newNodes)) {
      // The placer failed: plain clustered layout, converters as ordinary tree nodes.
      this._segCtx = null;
      this._calculateClusteredLayout(newNodes, newEdges, width, height, true);
    }
  }

  // A converter area name longer than 14 characters wraps at the last space at or
  // before the middle (no space: no wrap), below 600 px only.
  _wrapTop(text) {
    if (text.length <= 14 || !text.includes(' ')) return [text];
    let cut = -1;
    for (let i = 0; i < text.length; i++) if (text[i] === ' ' && i <= text.length / 2) cut = i;
    if (cut < 0) return [text];
    return [text.slice(0, cut), text.slice(cut + 1)];
  }

  // Label lines for a node: a media converter with an HA area shows the area (what a
  // visitor knows) over "media converter"; everything else shows its name as before.
  _nodeLabelLines(node, displayName, suffix = '') {
    // A node cut off on a media converter path says so in words, not only in colour.
    const cut = this._isPathCut(node);
    if (isMediaConverter(node)) {
      const dev = this._hass?.devices?.[node.attrs?.device_id];
      const area = dev?.area_id ? this._hass?.areas?.[dev.area_id]?.name : null;
      if (area) {
        // Below 600 px a long area wraps (node.wrapTop); below 420 px the "media
        // converter" second line stays off (so up to 3 lines); "offline" stays last.
        const top = node.wrapTop ? this._wrapTop(area) : [area];
        if (cut) return [...top, 'offline'];
        return this._narrowMap ? [...top] : [...top, 'media converter'];
      }
      if (cut) return [displayName, 'offline'];
    }
    const lines = this._nodeNameLines(node, `${displayName}${suffix}`);
    // On a phone a cut switch has no room for a third line: its adapter says "offline" and the
    // switch keeps the dashed ring, hover and info panel.
    return cut && !this._narrowMap ? [...lines, 'offline'] : lines;
  }

  // A node's label; only a converter's second line or a trailing "offline" is the small grey line.
  _nodeLabelSvg(node, displayName, suffix, r) {
    const lines = this._nodeLabelLines(node, displayName, suffix);
    const sub = lines.length > 1 && (isMediaConverter(node) || lines[lines.length - 1] === 'offline');
    return this._labelSvg(lines, r, node.labelSide, sub);
  }

  // Down media converters, and down nodes with a path_note (cut by a converter path). Only the
  // media converter view sets these, so with the option off nothing here applies.
  _isPathCut(node) {
    return node?.attrs?.state === 'down' && (isMediaConverter(node) || !!node.attrs?.path_note);
  }

  _nodeNameLines(node, text) {
    // On a narrow map, a path switch label wraps at the space nearest its middle.
    if (node.wrapLabel && text.length > 14 && text.includes(' ')) {
      let cut = -1;
      for (let i = 0; i < text.length; i++) {
        if (text[i] === ' ' && (cut < 0 || Math.abs(i - text.length / 2) < Math.abs(cut - text.length / 2))) cut = i;
      }
      return [text.slice(0, cut), text.slice(cut + 1)];
    }
    return [text];
  }

  // Approximate label box (content px) for a side; matches _labelSvg.
  _textWidth(text, sub) {
    const key = (sub ? 's|' : 'm|') + text;
    if (!this._textWidths) this._textWidths = new Map();
    if (this._textWidths.has(key)) return this._textWidths.get(key);
    const w = this._measureText(text, sub);
    this._textWidths.set(key, w);
    return w;
  }

  _measureText(text, sub) {
    if (this._measureCtx === undefined) {
      try { this._measureCtx = document.createElement('canvas').getContext('2d') || null; } catch (e) { this._measureCtx = null; }
    }
    const ctx = this._measureCtx;
    if (ctx && typeof ctx.measureText === 'function') {
      ctx.font = sub ? '400 9px sans-serif' : '500 11px sans-serif';
      return ctx.measureText(text).width;
    }
    return text.length * (sub ? 5.2 : 6.6);
  }

  _labelBox(x, y, r, lines, side, sub = false) {
    const w = Math.max(...lines.map((t, i) => this._textWidth(t, sub && i > 0 && i === lines.length - 1))) + 2;
    const h = 13 * lines.length;
    if (side === 'left') return { x0: x - r - 5 - w, x1: x - r - 5, y0: y - h / 2, y1: y + h / 2 };
    if (side === 'below') return { x0: x - w / 2, x1: x + w / 2, y0: y + r + 2, y1: y + r + 2 + h };
    if (side === 'above') return { x0: x - w / 2, x1: x + w / 2, y0: y - r - 2 - h, y1: y - r - 2 };
    // Above or below, flush to one side (the text ends or starts 0.4 r past the node's centre);
    // left or right, raised or lowered by half the label.
    const f = r * 0.4;
    if (side === 'nnw') return { x0: x + f - w, x1: x + f, y0: y - r - 2 - h, y1: y - r - 2 };
    if (side === 'nne') return { x0: x - f, x1: x - f + w, y0: y - r - 2 - h, y1: y - r - 2 };
    if (side === 'ssw') return { x0: x + f - w, x1: x + f, y0: y + r + 2, y1: y + r + 2 + h };
    if (side === 'sse') return { x0: x - f, x1: x - f + w, y0: y + r + 2, y1: y + r + 2 + h };
    if (side === 'ene') return { x0: x + r + 5, x1: x + r + 5 + w, y0: y - h, y1: y };
    if (side === 'ese') return { x0: x + r + 5, x1: x + r + 5 + w, y0: y, y1: y + h };
    if (side === 'wnw') return { x0: x - r - 5 - w, x1: x - r - 5, y0: y - h, y1: y };
    if (side === 'wsw') return { x0: x - r - 5 - w, x1: x - r - 5, y0: y, y1: y + h };
    const d = r * 0.75 + 2;
    if (side === 'ne') return { x0: x + d, x1: x + d + w, y0: y - d - h, y1: y - d };
    if (side === 'nw') return { x0: x - d - w, x1: x - d, y0: y - d - h, y1: y - d };
    if (side === 'se') return { x0: x + d, x1: x + d + w, y0: y + d, y1: y + d + h };
    if (side === 'sw') return { x0: x - d - w, x1: x - d, y0: y + d, y1: y + d + h };
    return { x0: x + r + 5, x1: x + r + 5 + w, y0: y - h / 2, y1: y + h / 2 };
  }

  _labelSvg(lines, r, side, sub = false) {
    const esc = escapeHtml;
    if (lines.length === 1 && (!side || side === 'right')) {
      return `<text dx="${r + 5}" dy="4">${esc(lines[0])}</text>`;
    }
    const h = 13 * lines.length;
    let x = r + 5, anchor = 'start', y0 = -h / 2 + 10;
    if (side === 'left') { x = -(r + 5); anchor = 'end'; }
    if (side === 'below') { x = 0; anchor = 'middle'; y0 = r + 12; }
    if (side === 'above') { x = 0; anchor = 'middle'; y0 = -r - 2 - h + 10; }
    if (side === 'nnw' || side === 'ssw') { x = r * 0.4; anchor = 'end'; }
    if (side === 'nne' || side === 'sse') { x = -r * 0.4; anchor = 'start'; }
    if (side === 'nnw' || side === 'nne') y0 = -r - 2 - h + 10;
    if (side === 'ssw' || side === 'sse') y0 = r + 12;
    if (side === 'wnw' || side === 'wsw') { x = -(r + 5); anchor = 'end'; }
    if (side === 'ene' || side === 'wnw') y0 = -h + 10;
    if (side === 'ese' || side === 'wsw') y0 = 10;
    const d = r * 0.75 + 2;
    if (side === 'ne' || side === 'se') { x = d; anchor = 'start'; }
    if (side === 'nw' || side === 'sw') { x = -d; anchor = 'end'; }
    if (side === 'ne' || side === 'nw') y0 = -d - h + 10;
    if (side === 'se' || side === 'sw') y0 = d + 10;
    return `<text text-anchor="${anchor}">${lines.map((t, i) =>
      `<tspan x="${x}" y="${y0 + i * 13}"${sub && i > 0 && i === lines.length - 1 ? ' class="label-sub"' : ''}>${esc(t)}</tspan>`).join('')}</text>`;
  }

  // Run the converter path placer; on any error warn once per card (naming the
  // failed key) and remember the key in _segFailed (cleared on page reload), and
  // report failure so the caller falls back to the plain clustered layout. A
  // remembered key skips the placer, so a data-specific error neither loops nor
  // logs every poll.
  _placeSegmentsOrFallback(segRoots, adj, width, height, rawNodes, fixed = null, refine = true) {
    // The key deliberately omits the held-set size: any client churn changes it,
    // so keying on it would retry a remembered failure on every poll. A failure
    // is remembered per roots, dimensions and saved-mode; churn alone neither
    // retries it nor logs again.
    const key = [...segRoots].sort().join(',') + '|' + Math.round(width) + 'x' +
      Math.round(height) + (fixed && fixed.size ? '|F' : '');
    if (!this._segFailed) this._segFailed = new Set();
    if (this._segFailed.has(key)) return false;
    try {
      this._placeConverterSegments(segRoots, adj, width, height, rawNodes, fixed, refine);
      return true;
    } catch (err) {
      // One warning per card (naming the failed key); every failed key is
      // remembered, so a repeated poll neither loops nor logs again.
      const first = this._segFailed.size === 0;
      this._segFailed.add(key);
      if (first) {
        console.warn('[SNMP Network Map] converter path placement failed, using plain layout (key ' +
          key + '):', (err && err.message) || err);
      }
      return false;
    }
  }

  // Place each converter segment (a converter subtree hanging from a non-converter node S) as
  // one chain with a fork: S -> near converter -> far converters -> their switches -> their
  // clients, each hop farther from S. S's own leaf clients go on an arc around S, clear of the
  // chain; if S has nothing else below it, S may step outward a little. Candidates (direction,
  // hop length, fork width, S step, arcs) are scored against what is already placed (spacing,
  // lines through nodes, crossings, label room, map edges) in three stages; the best is kept,
  // with a label side per moved node. Only S, its leaf clients and the segment's nodes move,
  // and nodes in `fixed` (saved positions of a custom layout) keep their place.
  // A label never sits on its own node's lines: if the best placement puts one there, its
  // labels are chosen again from more sides; if that still fails, the search runs again with
  // labels on their own lines ruled out (strict).
  _placeConverterSegments(segRoots, adj, width, height, rawNodes, fixed = null, refine = true) {
    const t0 = (typeof performance !== 'undefined') ? performance.now() : 0;
    const nodes = this._nodes;
    const raw = (id) => rawNodes[id] || nodes[id];
    const rOf = (n) => (n.kind === 'device' ? 14 : (isMediaConverter(n) ? 10 : 6));
    const nameOf = (id) => raw(id)?.attrs?.name || String(id).split(':').pop();
    const byName = (a, b) => nameOf(a).localeCompare(nameOf(b));
    const isLeaf = (id) => (adj[id] || []).length === 0 && raw(id)?.kind === 'endpoint' && !isMediaConverter(raw(id));
    const epCount = Object.values(nodes).filter(n => n.kind === 'endpoint' && !isMediaConverter(n)).length;
    const epMode = this._config.show_endpoint_labels || 'auto';
    const epLabels = epMode === 'always' || (epMode === 'auto' && epCount <= 40);
    const hasLabel = (n) => n.kind === 'device' || isMediaConverter(n) || epLabels;
    const narrow = width < 600;
    // this._narrowMap is set by the layout dispatcher so every mode reads the
    // current width; the placer only reads it here.
    // The first 8 sides are the normal search's; the strict pass also uses the other 8 (above
    // or below flush to one side, left or right raised or lowered by half the label).
    const SIDES = ['right', 'left', 'below', 'above', 'ne', 'se', 'nw', 'sw',
      'nne', 'nnw', 'sse', 'ssw', 'ene', 'ese', 'wnw', 'wsw'];
    const PLAIN = 8;
    // Label room is reserved for every path state, so the placement never depends on which
    // nodes are up or down: each side's box is the union of every label the node can show
    // (with or without a client count, reserved as " (00)"; a converter's "media converter" or
    // "offline" line; a path switch's "offline" line). S (above the path, never cut) and
    // clients reserve only their name.
    const relBoxes = (id, n, isS) => {
      const name = nameOf(id);
      const variants = [];
      if (isMediaConverter(n)) {
        const dev = this._hass?.devices?.[n.attrs?.device_id];
        const area = (dev?.area_id ? this._hass?.areas?.[dev.area_id]?.name : null) || name;
        // Same wrap as the drawn label (node.wrapTop below 600 px): reserved boxes,
        // drawn lines, _labelBox and _labelSvg change together.
        const top = n.wrapTop ? this._wrapTop(area) : [area];
        variants.push([...top, 'media converter'], [...top, 'offline'], [...top]);
      } else if (n.kind === 'device') {
        [name, `${name} (00)`].forEach(t => {
          const nl = this._nodeNameLines(n, t);
          variants.push(nl);
          if (!isS && !this._narrowMap) variants.push([...nl, 'offline']);
        });
      } else {
        variants.push([name]);
      }
      const subOf = (v) => v.length > 1 && (isMediaConverter(n) || v[v.length - 1] === 'offline');
      // `parts`: one box per drawn text line of every variant (for the own-line test, which
      // must see the text, not the space between a long line and a short one).
      const end = ['left', 'nw', 'sw', 'nnw', 'ssw', 'wnw', 'wsw'];
      const partsOf = (v, side, b) => v.map((t, i) => {
        const w = this._textWidth(t, subOf(v) && i > 0 && i === v.length - 1) + 2;
        const x0 = end.includes(side) ? b.x1 - w : (side === 'above' || side === 'below') ? (b.x0 + b.x1 - w) / 2 : b.x0;
        return { x0, x1: x0 + w, y0: b.y0 + 13 * i, y1: b.y0 + 13 * (i + 1) };
      });
      return SIDES.map(side => {
        const boxes = variants.map(v => this._labelBox(0, 0, rOf(n), v, side, subOf(v)));
        return { x0: Math.min(...boxes.map(b => b.x0)), x1: Math.max(...boxes.map(b => b.x1)),
          y0: Math.min(...boxes.map(b => b.y0)), y1: Math.max(...boxes.map(b => b.y1)),
          parts: variants.flatMap((v, i) => partsOf(v, side, boxes[i])) };
      });
    };
    // Does a line from node (ax, ay) to (bx, by) enter any text line of label rb at (ax, ay)?
    // The part boxes grow by 2px: the renderer's measured text runs ~1-2px wider than the
    // card's boxes, and this test (not the corridor search) is where that disagreement bites.
    const ownHit = (ax, ay, bx, by, rb, skip) => rb.parts.some(p =>
      segInBox(ax, ay, bx, by, { x0: ax + p.x0 - 2, x1: ax + p.x1 + 2, y0: ay + p.y0 - 1, y1: ay + p.y1 + 1 }, skip));
    const ov = (ax0, ax1, ay0, ay1, bx0, bx1, by0, by1) =>
      Math.max(0, Math.min(ax1, bx1) - Math.max(ax0, bx0)) * Math.max(0, Math.min(ay1, by1) - Math.max(ay0, by0));
    const segD = (qx, qy, ax, ay, bx, by) => {
      const dx = bx - ax, dy = by - ay, L = dx * dx + dy * dy || 1;
      const t = Math.max(0, Math.min(1, ((qx - ax) * dx + (qy - ay) * dy) / L));
      const ex = qx - ax - t * dx, ey = qy - ay - t * dy;
      return Math.sqrt(ex * ex + ey * ey);
    };
    const crosses = (ax, ay, bx, by, cx, cy, dx, dy) => {
      const o = (px, py, qx, qy, rx, ry) => (qx - px) * (ry - py) - (qy - py) * (rx - px);
      return o(cx, cy, dx, dy, ax, ay) * o(cx, cy, dx, dy, bx, by) < 0 &&
        o(ax, ay, bx, by, cx, cy) * o(ax, ay, bx, by, dx, dy) < 0;
    };
    const lineInBox = (ax, ay, cx, cy, b, from) => {
      for (let t = from; t < 0.95; t += 0.05) {
        const x = ax + (cx - ax) * t, y = ay + (cy - ay) * t;
        if (x > b.x0 && x < b.x1 && y > b.y0 && y < b.y1) return true;
      }
      return false;
    };
    // Does segment a->b enter box q (grown by 1 px)? Its first `skip` px from a (inside a's
    // circle) don't count.
    const segInBox = (ax, ay, bx, by, q, skip) => {
      const dx = bx - ax, dy = by - ay, L = Math.hypot(dx, dy) || 1;
      let t0 = Math.min(1, skip / L), t1 = 1;
      const clip = (p, d) => {
        if (p === 0) return d >= 0;
        const t = d / p;
        if (p < 0) { if (t > t1) return false; if (t > t0) t0 = t; } else { if (t < t0) return false; if (t < t1) t1 = t; }
        return true;
      };
      return clip(-dx, ax - q.x0 + 1) && clip(dx, q.x1 + 1 - ax) && clip(-dy, ay - q.y0 + 1) &&
        clip(dy, q.y1 + 1 - ay) && t1 > t0;
    };
    const base = Math.max(46, Math.min(84, Math.min(width, height) * 0.16));

    segRoots.forEach(a0 => {
      const sId = raw(a0)?.parentId;
      const S = nodes[sId];
      if (!S || !Number.isFinite(S.x)) return;
      const chain = [];
      const stack = [a0];
      while (stack.length) { const id = stack.pop(); chain.push(id); (adj[id] || []).forEach(c => stack.push(c)); }
      const sLeaves = (adj[sId] || []).filter(c => !segRoots.includes(c) && isLeaf(c)).sort(byName);
      const sOther = (adj[sId] || []).filter(c => !segRoots.includes(c) && !isLeaf(c));
      const isFixed = (id) => !!(fixed && fixed.has(id));
      const sMovable = sOther.length === 0 && !isFixed(sId) && !S.isOrphan;
      const group = new Set([sId, ...chain, ...sLeaves]);
      if (narrow) {
        [sId, ...chain].forEach(id => {
          const n = nodes[id] || (nodes[id] = { ...raw(id), id });
          // D13: below 600 px a converter wraps a long area name; a device wraps its
          // switch name as before. The flag rides on the node so the drawn label and
          // the reserved boxes read the same wrap.
          if (raw(id)?.kind === 'device') n.wrapLabel = true;
          else if (isMediaConverter(raw(id))) n.wrapTop = true;
        });
      }
      const ids = [sId, ...chain, ...sLeaves];
      const idx = Object.fromEntries(ids.map((id, i) => [id, i]));
      const R = ids.map(id => rOf(raw(id)));
      const leaf = ids.map(id => id !== sId && isLeaf(id));
      const lab = ids.map(id => hasLabel(raw(id)));
      const rel = ids.map(id => (hasLabel(raw(id)) ? relBoxes(id, { ...raw(id), id, wrapLabel: nodes[id]?.wrapLabel, wrapTop: nodes[id]?.wrapTop }, id === sId) : null));
      const pathIds = ids.filter((id, k) => k === 0 || !leaf[k]);
      // The key carries the path nodes' drawn label lines (converters' area
      // names, room switches' names), so an area rename re-places the path.
      // Clients, counts and states stay out of it.
      const labelKey = pathIds.map((id) => {
        const n = raw(id);
        if (isMediaConverter(n)) {
          const dev = this._hass?.devices?.[n.attrs?.device_id];
          const area = dev?.area_id ? this._hass?.areas?.[dev.area_id]?.name : null;
          return area || nameOf(id);
        }
        return nameOf(id);
      }).join('\n');
      // Rename (H6): the path labels changed since this path was last placed (the
      // stored label key differs), so the stored label sides — chosen for the old
      // text — must not steer the new search through its obstacles. Drop them: the
      // search then runs exactly as a cold poll (same tree, same labels, default
      // sides) and lands where a cold poll lands. Positions still restore.
      const prevKey = this._prevParams && this._prevParams[a0] && this._prevParams[a0].labelKey;
      if (prevKey && prevKey !== labelKey) ids.forEach(id => { if (nodes[id]) delete nodes[id].labelSide; });

      const obs = Object.values(nodes).filter(n => !group.has(n.id) && Number.isFinite(n.x));
      let cx = 0, cy = 0;
      obs.forEach(n => { cx += n.x; cy += n.y; });
      cx /= (obs.length || 1); cy /= (obs.length || 1);
      const outward = Math.hypot(S.x - cx, S.y - cy) > 1 ? Math.atan2(S.y - cy, S.x - cx) : 0;
      const reach = base * 5.5 + 60;
      const near = obs.filter(n => Math.hypot(n.x - S.x, n.y - S.y) < reach + 200);
      const NX = near.map(n => n.x), NY = near.map(n => n.y), NR = near.map(rOf);
      // D12: the label boxes of non-path nodes that show a label (devices; endpoints
      // only when endpoint labels are on) are obstacles for the path anywhere on the
      // map, not just near S. Boxes use the widest variant the node can show (name
      // plus " (00)" for counted devices), never state.
      const labBoxOf = (n) => {
        const name = nameOf(n.id);
        const variants = n.kind === 'device'
          ? [this._nodeNameLines(n, name), this._nodeNameLines(n, `${name} (00)`)]
          : [this._nodeNameLines(n, name)];
        const k = SIDES.indexOf(n.labelSide || 'right');
        const side = SIDES[k < 0 ? 0 : k];
        const r = rOf(n);
        const boxes = variants.map(v => this._labelBox(0, 0, r, v, side, false));
        return { x0: n.x + Math.min(...boxes.map(b => b.x0)), x1: n.x + Math.max(...boxes.map(b => b.x1)),
          y0: n.y + Math.min(...boxes.map(b => b.y0)), y1: n.y + Math.max(...boxes.map(b => b.y1)) };
      };
      const labBoxes = obs.filter(hasLabel).map(labBoxOf);
      // Fixed S leaves (saved or held positions) count as obstacles so the chain
      // keeps off them. Once per segment: build() below runs thousands of times.
      sLeaves.filter(c => isFixed(c) && nodes[c] && Number.isFinite(nodes[c].x)).forEach(c => {
        NX.push(nodes[c].x); NY.push(nodes[c].y); NR.push(rOf(raw(c)));
        if (hasLabel(raw(c))) labBoxes.push(labBoxOf(nodes[c]));
      });
      const nearSet = new Set(near.map(n => n.id));
      const obsEdges = [];
      const extEdges = [];
      (this._edges || []).forEach(e => {
        const inS = group.has(e.src), inD = group.has(e.dst);
        const a = nodes[e.src], b = nodes[e.dst];
        if (!a || !b) return;
        if (!inS && !inD) {
          if (nearSet.has(e.src) || nearSet.has(e.dst)) obsEdges.push([a.x, a.y, b.x, b.y, !isLeaf(e.src) && !isLeaf(e.dst)]);
        }
        else if (inS !== inD) extEdges.push([idx[inS ? e.src : e.dst], inS ? b : a]);
      });

      const TWO_PI = 2 * Math.PI;
      const NB = 72;
      const build = (theta, U, sSide, fork, shift, rot) => {
        const X = new Array(ids.length), Y = new Array(ids.length), PID = new Array(ids.length).fill(-1);
        const sx = S.x + shift.d * Math.cos(outward + shift.a), sy = S.y + shift.d * Math.sin(outward + shift.a);
        X[0] = sx; Y[0] = sy;
        // Saved-layout (D2) and held (concentric/grid/force) runs fix S's leaves at
        // their stored positions: the arc only places the movable ones. The fixed ones
        // were already added to the obstacle lists once per segment above (never here:
        // build runs thousands of times and must not accumulate duplicates).
        const movLeaves = sLeaves.filter(c => !isFixed(c));
        // The chain is placed before the S-leaf gap search so the search sees the
        // corridor (place is a hoisted function declaration; Rc rides along so
        // the call below sees initialized bindings).
        // Wide maps have room: floor the client arcs so a switch and S keep the
        // clearance the wide gate restores (22.8 px plus the two radii) instead of
        // the U-coupled radius the search prefers. Below 600 px the floor never
        // binds (phone and section already meet their targets; tiny maps cannot
        // afford it).
        const arcFloor = width >= 600 ? 43 : 0;
        const Rc = Math.max(30, U * 0.55, arcFloor);
        place(a0, sx + U * Math.cos(theta), sy + U * Math.sin(theta), theta, 0, 0);
        // D8c round 2: no D16 phantom dots. Room arcs are centered one-row again,
        // so a joining client re-spreads its arc; core stillness comes from the
        // cache key (leaves stay out of it) and the by-id restore, as at c382756.
        const RR = R.slice(), LL = leaf.slice(), BB = lab.slice(), EE = rel.slice();
        ids.forEach((id, k) => { if (isFixed(id) && nodes[id] && X[k] !== undefined) { X[k] = nodes[id].x; Y[k] = nodes[id].y; } });
        const C = { X, Y, PID, R: RR, leaf: LL, lab: BB, rel: EE };
        if (sSide !== null && movLeaves.length) {
          // S's leaves go in the largest free gap around S: clear of the chain, S's uplink,
          // S's label (on side sSide) and nearby nodes.
          const Rs = Math.max(34, U * 0.6, arcFloor);
          const blocked = new Uint8Array(NB);
          const block = (a, half) => {
            for (let b = 0; b < NB; b++) {
              const d = Math.abs((((b * TWO_PI / NB - a) % TWO_PI) + 3 * Math.PI) % TWO_PI - Math.PI);
              if (d <= half) blocked[b] = 1;
            }
          };
          block(theta, 0.45);
          extEdges.forEach(([k, ext]) => { if (k === 0) block(Math.atan2(ext.y - sy, ext.x - sx), 0.35); });
          const lb = rel[0] ? rel[0][sSide] : null;
          // D14: keep S's own leaf arc off the corridor itself, not just off nearby
          // nodes: block bins where a dot (at the minimum radius) would sit within
          // dot radius + node radius + 10 of a placed chain node or room dot, so the
          // L2 clearance holds for every width. S itself needs no block (dots orbit
          // far outside it); fixed leaves are already obstacles in NX.
          const keep = [];
          for (let k = 1; k < X.length; k++) if (X[k] !== undefined) keep.push([X[k], Y[k], R[k] || 6]);
          for (let b = 0; b < NB; b++) {
            const lx = Rs * Math.cos(b * TWO_PI / NB), ly = Rs * Math.sin(b * TWO_PI / NB);
            if (lb && ov(lb.x0 - 2, lb.x1 + 2, lb.y0 - 2, lb.y1 + 2, lx - 7, lx + 7, ly - 7, ly + 7) > 0) blocked[b] = 1;
            for (let q = 0; q < NX.length && !blocked[b]; q++) {
              if (Math.hypot(sx + lx - NX[q], sy + ly - NY[q]) < 6 + NR[q] + 4) blocked[b] = 1;
            }
            for (let q = 0; q < keep.length && !blocked[b]; q++) {
              if (Math.hypot(sx + lx - keep[q][0], sy + ly - keep[q][1]) < 6 + keep[q][2] + 10) blocked[b] = 1;
            }
          }
          let bestStart = 0, bestLen = 0;
          for (let s0 = 0; s0 < NB; s0++) {
            if (blocked[s0] || !blocked[(s0 + NB - 1) % NB]) continue;
            let len = 0;
            while (len < NB && !blocked[(s0 + len) % NB]) len++;
            if (len > bestLen) { bestLen = len; bestStart = s0; }
          }
          if (!blocked.some(v => v)) { bestLen = NB; bestStart = 0; }
          const gap = bestLen * TWO_PI / NB;
          const phi = (bestStart + (bestLen - 1) / 2) * TWO_PI / NB;
          const n = movLeaves.length;
          // One row if it fits the gap; otherwise two staggered rows (half the angle).
          const twoRows = n > 3 && (n - 1) * 0.3 + 0.1 > gap;
          const st = n > 1 ? (twoRows ? Math.max(0.2, Math.min(0.3, (gap - 0.1) / (n - 1)))
            : Math.max(0.3, Math.min(0.5, (gap - 0.1) / (n - 1)))) : 0;
          const rs = n > 1 ? Math.max(Rs, (twoRows ? 15 / (2 * st) : 15 / st)) : Rs;
          movLeaves.forEach((c, i) => {
            const a = phi + (i - (n - 1) / 2) * st, k = idx[c], rr = rs + (twoRows && i % 2 ? 16 : 0);
            X[k] = sx + rr * Math.cos(a); Y[k] = sy + rr * Math.sin(a); PID[k] = 0;
          });
        }
        function place(id, x, y, ang, pk, side) {
          const k = idx[id];
          X[k] = x; Y[k] = y; PID[k] = pk;
          const kids = (adj[id] || []).slice().sort(byName);
          const inner = kids.filter(c => !isLeaf(c));
          const leaves = kids.filter(isLeaf);
          const step = id === a0 ? fork : 0.6;
          inner.forEach((c, i) => {
            const off = i - (inner.length - 1) / 2, a = ang + off * step;
            place(c, x + U * Math.cos(a), y + U * Math.sin(a), a, k, id === a0 ? Math.sign(off) : side);
          });
          // D8c round 2: room-switch client arcs are one centered row, as before
          // 0.1.16. The anchored two-row rule moved room clients inward (small L5)
          // and off the 0.1.13 map (F'); the AP ring keeps its own two rows.
          const ls = leaves.length > 1 ? Math.min(0.6, 3.4 / (leaves.length - 1)) : 0;
          leaves.forEach((c, i) => {
            const a = ang + side * rot + (i - (leaves.length - 1) / 2) * ls, j = idx[c];
            X[j] = x + Rc * Math.cos(a); Y[j] = y + Rc * Math.sin(a); PID[j] = k;
          });
        }
        return C;
      };

      // stage: 1 = chain only (no S leaves), 2 = + label room check, 3 = + label sides.
      // strict: labels may not touch their own lines at all and may use all 16 sides.
      const score = (C, theta, U, shift, stage, sSide = null, strict = false) => {
        // R/leaf/lab/rel ride on C: per-build copies (the shared ones below stay
        // fixed for the whole search).
        const { X, Y, PID, R, leaf, lab, rel } = C;
        const br = {};
        const add = (k, v) => { if (v) br[k] = (br[k] || 0) + v; };
        add('pref', 20 * (1 - Math.cos(theta - outward)) + (base - U) * 0.6 + shift.d * 0.8);
        const live = [];
        for (let k = 0; k < X.length; k++) if (X[k] !== undefined) live.push(k);
        const m = 22;
        live.forEach((k, i) => {
          const x = X[k], y = Y[k], r = R[k];
          add('bounds', 60 * (Math.max(0, m - x) + Math.max(0, x - (width - m)) + Math.max(0, m - y) + Math.max(0, y - (height - m))));
          // An uplink elsewhere on the map (a line between two devices, e.g. a gateway to an
          // access point) through this node: it would read as a connection.
          obsEdges.forEach(e => { if (e[4] && segD(x, y, e[0], e[1], e[2], e[3]) < r + 3) add('obsThru', 600); });
          for (let q = 0; q < NX.length; q++) {
            const dx = x - NX[q], dy = y - NY[q];
            const c = Math.sqrt(dx * dx + dy * dy) - r - NR[q];
            // The hard cliff covers the L2 limit at every width (5 px phone, 8 px
          // section/wide, each with a pixel of slack); below it no placement is
          // viable, so the price must exceed any alternative the search could
          // prefer (D2's saved dots leave the chain nowhere else to go). The cliff
          // is counted separately: refinement may trade quadratic clearance but
          // never a cliff violation or an off-map label.
          if (c < 14) add('clear', (14 - c) * (14 - c) * 3 + (c < 4 && !leaf[k] ? 400 : 0));
          if (c < (width < 600 ? 6 : 9)) add('clearHard', 5000);
          }
          for (let j = i + 1; j < live.length; j++) {
            const o = live[j], d = Math.hypot(x - X[o], y - Y[o]);
            const nl = (leaf[k] ? 1 : 0) + (leaf[o] ? 1 : 0);
            // Wide maps have room: a leaf beside a non-leaf (a room switch or an
            // adapter beside its clients) keeps the restored wide clearance (22.8 px
            // plus the two radii, want 39) instead of the tight-map 30. Below 600 px
            // the tighter want stands (phone and section already meet theirs).
            // The mini-cliff gives a close miss teeth the flat quadratic lacks.
            const want = nl === 2 ? 16 : (nl === 1 ? (width >= 600 ? 39 : 30) : 44);
            if (d < want) add('spacing', (want - d) * (want - d) * 3 + (d - R[k] - R[o] < 6 ? 1500 : 0) +
              (nl === 1 && width >= 600 && d < want ? 500 : 0));
          }
          labBoxes.forEach(b => { if (ov(b.x0, b.x1, b.y0, b.y1, x - r - 2, x + r + 2, y - r - 2, y + r + 2) > 0) add('obsLabelOnNode', 400); });
          const pk = PID[k];
          if (pk < 0) return;
          const px = X[pk], py = Y[pk];
          for (let q = 0; q < NX.length; q++) if (segD(NX[q], NY[q], px, py, x, y) < NR[q] + 4) add('lineThruObs', 600);
          // D12: a path line through a non-path node's label costs like a line through
          // a node (600; 3000 in the strict tier, as bad as a label on its own line).
          labBoxes.forEach(b => { if (segInBox(px, py, x, y, b, R[k] + 2)) add('lineThruLabel', strict ? 3000 : 600); });
          obsEdges.forEach(e => { if (crosses(px, py, x, y, e[0], e[1], e[2], e[3])) add('crossObs', leaf[k] ? 8 : 40); });
          live.forEach(o => {
            if (o === k || o === pk) return;
            if (segD(X[o], Y[o], px, py, x, y) < R[o] + 3) add('lineThruGroup', 600);
            const po = PID[o];
            if (po >= 0 && o > k && po !== pk && po !== k && pk !== o &&
                crosses(px, py, x, y, X[po], Y[po], X[o], Y[o])) add('crossGroup', 300);
          });
        });
        extEdges.forEach(([k, ext]) => {
          // (strict: as bad as a label on its own line, so the strict search never trades one for the other)
          live.forEach(o => { if (o !== k && segD(X[o], Y[o], X[k], Y[k], ext.x, ext.y) < R[o] + 3) add('extThru', strict ? 3000 : 1500); });
        });
        const sides = {};
        if (stage === 2) {
          // Every labelled node needs one side clear of icons and inside the map.
          live.forEach(k => {
            if (!lab[k]) return;
            const opts = (k === 0 && sSide !== null) ? [rel[k][sSide]] : rel[k].slice(0, strict ? SIDES.length : PLAIN);
            const free = opts.some(b => {
              const x0 = X[k] + b.x0, x1 = X[k] + b.x1, y0 = Y[k] + b.y0, y1 = Y[k] + b.y1;
              if (x0 < 4 || x1 > width - 4 || y0 < 4 || y1 > height - 4) return false;
              for (const o of live) if (o !== k && ov(x0, x1, y0, y1, X[o] - R[o] - 1, X[o] + R[o] + 1, Y[o] - R[o] - 1, Y[o] + R[o] + 1) > 0) return false;
              for (let q = 0; q < NX.length; q++) if (ov(x0, x1, y0, y1, NX[q] - NR[q] - 1, NX[q] + NR[q] + 1, NY[q] - NR[q] - 1, NY[q] + NR[q] + 1) > 0) return false;
              if (strict) {
                // ... and clear of the node's own lines.
                for (const o of live) if (o !== k && (PID[o] === k || PID[k] === o) && ownHit(X[k], Y[k], X[o], Y[o], b, R[k] + 2)) return false;
                for (const [ek, ext] of extEdges) if (ek === k && ownHit(X[k], Y[k], ext.x, ext.y, b, R[k] + 2)) return false;
              }
              return true;
            });
            if (!free) add('noFreeSide', 300);
          });
        }
        if (stage === 3) {
          const lines = [];
          live.forEach(k => { if (PID[k] >= 0) lines.push([PID[k], k, null]); });
          extEdges.forEach(([k, ext]) => lines.push([k, -1, ext]));
          const labelled = live.filter(k => lab[k]);
          // Each side's cost apart from the other path labels: side order, labels of nearby
          // nodes, icons, lines, map edges. `own`: one of the node's own lines enters the label
          // (exact test; only the part inside the node's circle is ignored).
          const opts = new Map();
          labelled.forEach(k => opts.set(k, rel[k].slice(0, strict ? SIDES.length : PLAIN).map((rb, si) => {
            const b = { x0: X[k] + rb.x0, x1: X[k] + rb.x1, y0: Y[k] + rb.y0, y1: Y[k] + rb.y1 };
            // S prefers the side its leaf arc was built around, but may take another.
            let s = (k === 0 && sSide !== null) ? (si === sSide ? 0 : 20) : si * 2;
            // hits: icons (circle against the label) and labels under this label, as the map
            // shows them; out: the label leaves the map. Only for choosing between placements,
            // the cost s is unchanged.
            let own = false, hits = 0;
            // Parts grow as in ownHit: the renderer draws text ~1-2px wider than the card measures.
            const onIcon = (x, y, r) => rb.parts.some(p => Math.hypot(Math.max(X[k] + p.x0 - 2 - x, 0, x - X[k] - p.x1 - 2),
              Math.max(Y[k] + p.y0 - 1 - y, 0, y - Y[k] - p.y1 - 1)) < r);
            // Strict only: the renderer draws text ~2px wider than the card measures, so a
            // grown-parts icon touch or a label touch inside the 2px band counts as a hit.
            // Non-strict scoring is untouched: maps that place clean never take this branch.
            labBoxes.forEach(o => {
              const g = strict ? 2 : 0;
              const a = ov(b.x0 - 2, b.x1 + 2, b.y0 - 1, b.y1 + 1,
                o.x0 - g, o.x1 + g, o.y0 - (g ? 1 : 0), o.y1 + (g ? 1 : 0));
              if (a > 0) { s += 400 + a * 3; hits++; }
            });
            for (let q = 0; q < NX.length; q++) {
              const a = ov(b.x0, b.x1, b.y0, b.y1, NX[q] - NR[q] - 1, NX[q] + NR[q] + 1, NY[q] - NR[q] - 1, NY[q] + NR[q] + 1);
              if (a > 0) { s += 400 + a * 3; if (onIcon(NX[q], NY[q], NR[q])) hits++; }
              else if (strict && onIcon(NX[q], NY[q], NR[q])) { s += 400; hits++; }
            }
            live.forEach(o => {
              if (o === k) return;
              const a = ov(b.x0, b.x1, b.y0, b.y1, X[o] - R[o] - 1, X[o] + R[o] + 1, Y[o] - R[o] - 1, Y[o] + R[o] + 1);
              if (a > 0) { s += 400 + a * 3; if (onIcon(X[o], Y[o], R[o])) hits++; }
              else if (strict && onIcon(X[o], Y[o], R[o])) { s += 400; hits++; }
            });
            lines.forEach(([u, v, ext]) => {
              const ux = X[u], uy = Y[u], vx = ext ? ext.x : X[v], vy = ext ? ext.y : Y[v];
              if (u === k || v === k) {
                const hit = u === k ? ownHit(ux, uy, vx, vy, rb, R[k] + 2) : ownHit(vx, vy, ux, uy, rb, R[k] + 2);
                own = own || hit;
                if (strict) { if (hit) s += 3000; } else if (u === k ? lineInBox(ux, uy, vx, vy, b, 0.25) : lineInBox(vx, vy, ux, uy, b, 0.25)) s += 300;
              } else if (lineInBox(ux, uy, vx, vy, b, 0.1)) s += 300;
            });
            s += 40 * (Math.max(0, 4 - b.x0) + Math.max(0, b.x1 - (width - 4)) + Math.max(0, 4 - b.y0) + Math.max(0, b.y1 - (height - 4)));
            const out = b.x0 < 0 || b.x1 > width || b.y0 < 0 || b.y1 > height;
            return { s, b, side: SIDES[si], own, hits, out };
          })));
          const clash = (b, o) => { const a = ov(b.x0 - 2, b.x1 + 2, b.y0 - 1, b.y1 + 1, o.x0, o.x1, o.y0, o.y1); return a > 0 ? 400 + a * 3 : 0; };
          // Normal: labels in path order, each against the ones before it. Strict: the node
          // with the fewest clear sides first (an easy node can't take a crowded node's only
          // clear side), then every label once more against all the others.
          const order = strict ? labelled.map(k => [k, opts.get(k).filter(o => o.s < 300).length])
            .sort((a, b) => a[1] - b[1] || a[0] - b[0]).map(([k]) => k) : labelled;
          const pick = new Map();
          const choose = (k) => {
            let best = null;
            opts.get(k).forEach(c => {
              let s = c.s;
              pick.forEach((o, j) => { if (j !== k) s += clash(c.b, o.b); });
              if (!best || s < best.s) best = c;
              if (best === c) best = { ...c, s };
            });
            pick.set(k, opts.get(k).find(o => o.side === best.side));
          };
          order.forEach(choose);
          if (strict) order.forEach(choose);
          const done = [];
          labelled.forEach(k => {
            const c = pick.get(k);
            let s = c.s, hits = c.hits;
            done.forEach(o => { const v = clash(c.b, o); s += v; if (v) hits++; });
            done.push(c.b);
            sides[ids[k]] = c.side;
            add('labels', s);
            if (s >= 150) add('label:' + nameOf(ids[k]), s);
            if (c.own) add('label:own', 1);
            add('label:hits', hits);
            if (c.out) add('label:out', 1);
          });
        }
        const pen = Object.entries(br).filter(([key]) => !key.startsWith('label:')).reduce((x, [, v]) => x + v, 0);
        return { pen, sides, br };
      };

      // Stage 1: the chain alone, best per direction. Stage 2: S's leaf arc and the room
      // switches' client arcs, with a label-room check. Stage 3: label sides for the best 30.
      // The chosen parameters and label sides are kept per path (S, converters, their switches),
      // map size, S's place and label mode; never per state or per client. The held set is
      // deliberately not keyed: any client churn changes its size, and held nodes are
      // re-pinned by id on reuse, so keying on it would re-place (and move the path) on
      // every churn. Only S's rounded position is keyed; a genuinely moved root re-scores
      // the chain and searches again through the reuse gate below. The endpoint-label bit
      // stays: it names the label-room regime, which genuinely changes placement, and its
      // flip threshold (40 endpoints) is out of churn reach on every payload. A later
      // layout reuses them while the chain alone (stage 1: spacing, clearance, lines,
      // crossings, map edges; no labels) scores within 1000 of its score when chosen. A
      // node landing on the path costs 1500+, so that searches again; jitter, client
      // churn, counts, asleep/away and outages never do.
      const cacheKey = [a0, Math.round(width), Math.round(height), epLabels ? 1 : 0, pathIds.join(','),
        labelKey, fixed && fixed.size ? `F:${Math.round(S.x)},${Math.round(S.y)}` : ''].join('|');
      if (!this._segCache) this._segCache = new Map();
      const found = this._segCache.get(cacheKey);
      const cands = Array.isArray(found) ? found : (found ? [found] : []);
      // S's step is kept as a fixed direction on the map (like theta), not relative to
      // `outward`, which turns a little whenever other nodes move: S then moves exactly as its
      // 0.1.13 position does.
      const hits = cands.map(e => ({ ...e, shift: { d: e.shift.d, a: e.shift.a - outward } }));
      let best = null;
      // Reuse compares the chain alone (stage 1: spacing, clearance, lines,
      // crossings, map edges; no labels). A joining leaf that genuinely lands on
      // something still searches again, and the L4 limit flags it if it did not.
      // D8c round 2: the reuse gate ignores the clearHard cliff. The cliff prices
      // near-misses above the L2 limit as unviable so fresh searches avoid them,
      // but a joining leaf that lands in the slack range (L2-legal) must not
      // force a full re-place that moves the path on churn; the L2 limit itself
      // still flags any real violation in every layout.
      const chainPen = (c, skipCliff) => {
        // build() sizes X/Y at exactly ids.length and place() only writes
        // idx-mapped slots, so there is nothing beyond ids to clear here.
        const C = build(c.theta, c.U, null, c.fork, c.shift, 0);
        const r = score(C, c.theta, c.U, c.shift, 1);
        return skipCliff ? r.pen - (r.br.clearHard || 0) : r.pen;
      };
      // CP3 r3: one key can hold several placements (a churned poll re-searched and
      // stored its own). Re-score each through the gate and keep the one closest
      // to the current data: first the entry stored with the same held-set size
      // (a reversed churn heals back instead of sticking with the churn-time
      // placement), then the best-scoring one. Entries only accumulate on a
      // gate-rejecting fresh search; a single entry behaves exactly as before.
      const curN = fixed && fixed.size ? fixed.size : -1;
      let hit = null, hitDn = Infinity, hitPen = Infinity;
      hits.forEach(h => {
        const p = chainPen(h, true);
        if (p > h.chainPen + 1000) return;
        const dn = Math.abs((Number.isFinite(h.n) ? h.n : -1) - curN);
        if (dn < hitDn || (dn === hitDn && p < hitPen)) { hit = h; hitDn = dn; hitPen = p; }
      });
      if (hit) {
        best = { ...hit, C: build(hit.theta, hit.U, hit.sSide, hit.fork, hit.shift, hit.rot), br: {}, cached: true };
        // A fresh search may have polished node positions past the grid (see
        // below); the cache key already pins every input, so restore those exact
        // positions instead of the unpolished rebuild. Without this the layout
        // after a cache hit would differ from the measured fresh one.
        // D8c round 2: restore by node id, not by index. A joining or leaving
        // leaf shifts later indices, which used to misassign every stored
        // position and move the path on room churn; new ids keep their
        // parametric-build slots.
        if (hit.pos) {
          const built = ids.map((id, k) => [best.C.X[k], best.C.Y[k]]);
          // CP3 r5: a joining leaf changes its arc's membership: the stored
          // arc was spread for the old count and collides with the extra dot
          // (spacing/bounds dirt on an otherwise fine chain). Leaves sharing
          // an arc with a joining leaf keep the fresh re-spread; everything
          // else restores by id, so the rigid core heals exactly and churn
          // keeps reusing.
          const changed = new Set();
          ids.forEach((id, k) => {
            const p = best.C.PID[k];
            if (!hit.pos[id] && leaf[k] && p >= 0) changed.add(p);
          });
          const skip = new Set();
          if (changed.size) ids.forEach((id, k) => { if (leaf[k] && changed.has(best.C.PID[k])) skip.add(id); });
          ids.forEach((id, k) => {
            if (skip.has(id)) return;
            const p = hit.pos[id];
            if (p && Number.isFinite(p[0]) && Number.isFinite(p[1])) { best.C.X[k] = p[0]; best.C.Y[k] = p[1]; }
          });
          // CP3 r5: when nothing is held (fixed unset) the restored positions
          // are pinned by nothing else, so re-score them — against the
          // polished pen stored with the entry (the placement as actually
          // stored, not the unpolished parametric score). A stale restore
          // falls back to the fresh parametric build above, which the reuse
          // gate already accepted; a small S shift on client churn still
          // passes and keeps reusing. Entries stored before the polished
          // pen existed skip the check, as before.
          if (!(fixed && fixed.size) && Number.isFinite(hit.chainPenPolished)) {
            const r = score(best.C, hit.theta, hit.U, hit.shift, 1);
            if (r.pen - (r.br.clearHard || 0) > hit.chainPenPolished + 1000) {
              ids.forEach((id, k) => { best.C.X[k] = built[k][0]; best.C.Y[k] = built[k][1]; });
            }
          }
        }
      }
      if (!best) {
      const shifts = [{ d: 0, a: 0 }];
      if (sMovable) {
        const dirs = [0, Math.PI / 4, -Math.PI / 4, Math.PI / 2, -Math.PI / 2];
        const dists = narrow ? [0.5, 1, 1.5, 2] : [0.5, 1];
        dirs.forEach(a => dists.forEach(f => shifts.push({ d: base * f, a })));
      }
      const NDIR = 24;
      const bestPerDir = new Array(NDIR).fill(null);
      const stage1 = [];
      for (const shift of shifts) {
        for (const f of (narrow ? [1.15, 1, 0.85] : [1, 0.85, 0.72])) {
          const U = base * f;
          for (let k = 0; k < NDIR; k++) {
            const theta = outward + (k % 2 ? 1 : -1) * Math.ceil(k / 2) * (2 * Math.PI / NDIR);
            for (const fork of (narrow ? [0.9, 1.3, 1.7] : [0.9, 1.3])) {
              const r = score(build(theta, U, null, fork, shift, 0), theta, U, shift, 1);
              const c = { pen: r.pen, theta, U, fork, shift };
              stage1.push(c);
              if (!bestPerDir[k] || r.pen < bestPerDir[k].pen) bestPerDir[k] = c;
            }
          }
        }
      }
      const seeds = [...bestPerDir.filter(Boolean), ...stage1.sort((x, y) => x.pen - y.pen).slice(0, 24)];
      const search = (strict) => {
        let cands = [], top = null;
        seeds.forEach(c => {
          const sideOpts = sLeaves.length && rel[0] ? [0, 1, 2, 3, 4, 5, 6, 7] : [null];
          sideOpts.forEach(sSide => [0, 0.7, -0.7].forEach(rot => {
            const r = score(build(c.theta, c.U, sSide, c.fork, c.shift, rot), c.theta, c.U, c.shift, 2, sSide, strict);
            cands.push({ ...c, sSide, rot, pen: r.pen });
          }));
        });
        cands = cands.sort((x, y) => x.pen - y.pen).slice(0, narrow ? 160 : 30);
        cands.forEach(c => {
          const C = build(c.theta, c.U, c.sSide, c.fork, c.shift, c.rot);
          const r = score(C, c.theta, c.U, c.shift, 3, c.sSide, strict);
          if (!top || r.pen < top.pen - 1e-9) top = { ...c, ...r, C };
        });
        return top;
      };
      best = search(false);
      // Continuity candidate (H6/D16): the previous poll's exact placement, re-scored
      // with the current labels and obstacles. It wins only if the scorer prefers it
      // over the fresh search; a stale corridor (S moved, labels grown onto it) loses.
      // A rename stores a new label key, and params tuned for the old text are never
      // reused for the new text (the fresh search then matches a cold poll exactly).
      try {
        const PP = this._prevParams && this._prevParams[a0];
        if (PP && PP.labelKey === labelKey && S && [PP.theta, PP.U, PP.fork, PP.sSide, PP.rot].every(Number.isFinite)) {
          const pshift = { d: PP.shift.d, a: PP.shift.a - outward };
          const PC = build(PP.theta, PP.U, PP.sSide, PP.fork, pshift, PP.rot);
          const pr = score(PC, PP.theta, PP.U, pshift, 3, PP.sSide, false);
          if (pr.pen < best.pen) best = { ...PP, shift: pshift, ...pr, C: PC };
        }
      } catch (e) { /* stale params: keep the fresh search */ }
      if (best.br['label:own']) {
        // A label sits on its own line: first try only new label sides for the same placement,
        // then a strict search. Placements already clear are kept exactly as they were.
        // New sides count only if they add no clash (each clash costs 300 or more; side order
        // adds at most 2 per step, so 200 allows any change of side alone) and no collision.
        const relabel = score(best.C, best.theta, best.U, best.shift, 3, best.sSide, true);
        const n = (r, key) => r.br['label:' + key] || 0;
        if (!n(relabel, 'own') && (relabel.br.labels || 0) <= (best.br.labels || 0) + 200 &&
            n(relabel, 'hits') <= n(best, 'hits') && n(relabel, 'out') <= n(best, 'out')) {
          best = { ...best, ...relabel, redo: 'labels' };
        } else {
          // The strict search wins only with fewer labels on their own lines and without
          // paying for it with collisions: fewer icons or labels under labels than before, or
          // none (on a phone-width map at most one, the touch the phone layout already allows),
          // and no more lines through nodes or crossing path lines. The map-edge guard
          // allows one extra label-edge touch: the card measures text up to a pixel
          // narrower than the renderer, so a knife-edge own-line fix can otherwise be
          // blocked by a single pixel of label edge (no harness limit measures it).
          const strict = search(true);
          const allow = this._narrowMap ? 1 : 0;
          const thru = (r) => ['lineThruObs', 'lineThruGroup', 'lineThruLabel', 'extThru', 'crossGroup'].reduce((t, key) => t + (r.br[key] || 0), 0);
          if (n(strict, 'own') < n(best, 'own') && (n(strict, 'hits') <= allow || n(strict, 'hits') < n(best, 'hits')) &&
              n(strict, 'out') <= n(best, 'out') + 1 && thru(strict) <= thru(best)) {
            best = { ...strict, redo: 'search' };
          }
        }
      }
      // Local polish (D2/quantization): the grid moves the chain in hops, so a 1-2px
      // gap to a saved dot or an edge can sit between grid points. Nudge movable
      // non-leaf segment nodes directly (at most 2px each, leaves stay on their
      // arcs), keeping moves that lower the full score. Only runs when the search
      // itself reports clearance-cliff or off-map dirt, so clean maps never take
      // this branch, and every move is re-scored, so Z and the relayout check see
      // a deterministic optimum, not drift.
      const brd = best.br || {};
      // Held modes keep the search result as placed (their labels are repaired
      // below instead); refinement is for clustered and saved layouts.
      if (refine && best.C && ((brd.clearHard || 0) > 0 || (brd['label:out'] || 0) > 0)) {
        let cur = best;
        const disp = new Map();
        const gatePen = r => (r.br.clearHard || 0) + (r.br['label:out'] || 0);
        for (let pass = 0; pass < 2; pass++) {
          let moved = false;
          for (let k = 0; k < ids.length; k++) {
            // Saved and held nodes never move; leaves stay on their arcs.
            if (cur.C.X[k] === undefined || leaf[k] || isFixed(ids[k])) continue;
            const used = disp.get(k) || 0;
            if (used >= 2) continue;
            for (const step of (used > 0 ? [1] : [2, 1])) {
              let stepped = false;
              for (const [dx, dy] of [[step, 0], [-step, 0], [0, step], [0, -step]]) {
                const C2 = { ...cur.C, X: cur.C.X.slice(), Y: cur.C.Y.slice() };
                C2.X[k] += dx; C2.Y[k] += dy;
                const r2 = score(C2, cur.theta, cur.U, cur.shift, 3, cur.sSide, false);
                // Total must improve without buying it with clearance or
                // off-map dirt (never trade one limit for another).
                if (r2.pen < cur.pen - 1e-9 && gatePen(r2) <= gatePen(cur) + 1e-9) {
                  cur = { ...cur, ...r2, C: C2 };
                  disp.set(k, used + step);
                  moved = stepped = true;
                  break;
                }
              }
              if (stepped) break;
            }
          }
          if (!moved) break;
        }
        best = cur;
      }
      // CP3 r5: score first, so a throw in the scorers cannot lose the old
      // entry: nothing is deleted until the new entry is fully built. The
      // parametric chainPen below keeps the reuse gate's unpolished-vs-
      // unpolished comparison; chainPenPolished scores the placement as
      // actually stored (post-polish), which is what the restore gate judges.
      const storePen = chainPen(best, true);
      const polR = score(best.C, best.theta, best.U, best.shift, 1);
      const polPen = polR.pen - (polR.br.clearHard || 0);
      // CP3 r4: take this key out first, so that when it is also the oldest key
      // the size cap below evicts a different key instead of dropping this
      // key's own candidate list.
      const prev = this._segCache.get(cacheKey);
      this._segCache.delete(cacheKey);
      if (this._segCache.size >= 16) this._segCache.delete(this._segCache.keys().next().value);
      // CP3 r3: keep earlier placements under the same key (at most 4, oldest
      // dropped) so the reuse above can heal back when a churn reverses.
      const entry = { theta: best.theta, U: best.U, fork: best.fork,
        shift: { d: best.shift.d, a: best.shift.a + outward },
        sSide: best.sSide, rot: best.rot, pen: best.pen, sides: best.sides, chainPen: storePen,
        chainPenPolished: polPen,
        n: fixed && fixed.size ? fixed.size : -1,
        pos: Object.fromEntries(ids.map((id, k) => [id, [best.C.X[k], best.C.Y[k]]])) };
      const list = Array.isArray(prev) ? prev.concat([entry]) : (prev ? [prev, entry] : [entry]);
      while (list.length > 4) list.shift();
      this._segCache.set(cacheKey, list);
      }
      if (this._segCtx && this._segCtx.params && best && Number.isFinite(best.theta)) {
        this._segCtx.params[a0] = {
          theta: best.theta, U: best.U, fork: best.fork,
          shift: { d: best.shift.d, a: best.shift.a + outward },
          sSide: best.sSide, rot: best.rot, sides: best.sides, labelKey,
        };
      }
      ids.forEach((id, k) => {
        if (best.C.X[k] === undefined || (k > 0 && isFixed(id))) return;
        const n = nodes[id] || { ...raw(id), id };
        n.x = best.C.X[k]; n.y = best.C.Y[k];
        if (best.sides[id]) n.labelSide = best.sides[id];
        nodes[id] = n;
      });
      // Held-mode leftover (D17): a converter label can stay on its own line when
      // every globally-clean side costs more collisions than the strict acceptance
      // allows (the held map is packed). Positions and lines are placed, so repair
      // labels only: for a media-converter node whose side is own-dirty, take the
      // own-clean side (side order) with the fewest other-label touches, no icon
      // touch and inside the map. A label the search left outside the map (D2's
      // pushed switch) gets the same treatment: first in-bounds side with no new
      // touch. Nothing else moves, so no new own-line touch and no new icon touch
      // can appear; a node with no qualifying side keeps its side.
      if (fixed && fixed.size) {
        const X = best.C.X, Y = best.C.Y, RR = best.C.R || R;
        const sIdx = id => SIDES.indexOf(best.sides[id]);
        const absBox = (k, si) => { const rb = rel[k][si]; return { x0: X[k] + rb.x0, x1: X[k] + rb.x1, y0: Y[k] + rb.y0, y1: Y[k] + rb.y1 }; };
        const oSegs = k => {
          const out = [];
          const pid = best.C.PID[k];
          if (pid >= 0) out.push([pid, k, false]);
          best.C.PID.forEach((p, j) => { if (p === k) out.push([k, j, false]); });
          extEdges.forEach(([ek, ext]) => { if (ek === k) out.push([k, ext, true]); });
          return out;
        };
        const isOwn = (k, si) => oSegs(k).some(([a, b, isExt]) => {
          const bx = isExt ? b.x : X[b], by = isExt ? b.y : Y[b];
          return a === k ? ownHit(X[a], Y[a], bx, by, rel[k][si], RR[k] + 2)
            : ownHit(bx, by, X[a], Y[a], rel[k][si], RR[k] + 2);
        });
        const lblCount = (k, si) => {
          const b = absBox(k, si);
          let n = 0;
          for (let j = 0; j < ids.length; j++) {
            if (j === k || !lab[j] || sIdx(ids[j]) < 0) continue;
            const ob = absBox(j, sIdx(ids[j]));
            if (ov(b.x0, b.x1, b.y0, b.y1, ob.x0, ob.x1, ob.y0, ob.y1) > 0) n++;
          }
          return n;
        };
        ids.forEach((id, k) => {
          if (!lab[k] || sIdx(id) < 0) return;
          // Bounds use grown boxes: the renderer draws text ~2px wider than the
          // card measures, so a card-in-bounds label can read outside on the map.
          const grownOut = b => b.x0 < 6 || b.x1 > width - 6 || b.y0 < 5 || b.y1 > height - 5;
          const out0 = grownOut(absBox(k, sIdx(id)));
          if (!out0 && (!isMediaConverter(raw(id)) || !isOwn(k, sIdx(id)))) return;
          let cand = -1, candLbl = Infinity;
          for (let si = 0; si < SIDES.length; si++) {
            if (si === sIdx(id) || isOwn(k, si)) continue;
            const b = absBox(k, si);
            if (grownOut(b)) continue;
            let icon = false;
            for (let q = 0; q < NX.length; q++)
              if (ov(b.x0, b.x1, b.y0, b.y1, NX[q] - NR[q] - 1, NX[q] + NR[q] + 1, NY[q] - NR[q] - 1, NY[q] + NR[q] + 1) > 0) { icon = true; break; }
            if (icon) continue;
            const l = lblCount(k, si);
            if (l < candLbl) { candLbl = l; cand = si; if (!l) break; }
          }
          if (cand >= 0) { best.sides[id] = SIDES[cand]; if (nodes[id]) nodes[id].labelSide = SIDES[cand]; }
        });
      }
      this._segDebug = { pen: Math.round(best.pen), shift: best.shift, cached: !!best.cached, redo: best.redo || null,
        ms: Math.round(((typeof performance !== 'undefined') ? performance.now() : 0) - t0),
        br: Object.fromEntries(Object.entries(best.br).filter(([, v]) => v > 1).map(([key, v]) => [key, Math.round(v)])) };
    });
  }

  _calculateRandomLayout(newNodes, width, height) {
    Object.entries(newNodes).forEach(([id, node]) => {
      this._nodes[id] = { ...node, id, x: Math.random() * (width - 200) + 100, y: Math.random() * (height - 200) + 100, vx: 0, vy: 0 };
    });
  }

  _startForceSimulation(width, height) {
    if (!this.isConnected) return;
    this._simulationId = (this._simulationId || 0) + 1;
    const currentSimId = this._simulationId;
    this._simulationRunning = true;
    // Pinned chain nodes keep the label sides the placer chose for them.
    Object.values(this._nodes).forEach(n => { if (!n.fixed) delete n.labelSide; });
    const center_x = width / 2;
    const center_y = height / 2;
    const k = Math.sqrt((width * height) / (Object.keys(this._nodes).length || 1)) * 1.5;
    
    this._alpha = 1.0;
    
    const step = () => {
      if (!this.isConnected || this._simulationId !== currentSimId) {
        return;
      }
      if (!this._simulationRunning) {
        return;
      }
      
      const gravity = 0.015;
      
      // 1. Repulsion force and gravity
      Object.values(this._nodes).forEach(v => {
        if (v.fixed || v.id === this._draggedNodeId) return;
        
        if (v.vx === undefined) v.vx = 0;
        if (v.vy === undefined) v.vy = 0;
        
        // Apply gravity towards center
        v.vx += (center_x - v.x) * gravity * this._alpha;
        v.vy += (center_y - v.y) * gravity * this._alpha;
        
        v.vx *= 0.8; v.vy *= 0.8;
        
        Object.values(this._nodes).forEach(u => {
          if (v !== u) {
            // Let all nodes repel each other to avoid overlapping and improve force layout organization
            let shouldRepel = true;
            if (!shouldRepel) return;
            
            const dx = v.x - u.x; const dy = v.y - u.y;
            const distSq = dx * dx + dy * dy;
            if (distSq < 0.01) return;
            
            const k2 = k * k;
            const maxDistSq = k2 * 6.25; // (2.5 * k)^2
            const minSilence = ((v.kind === 'device' || isMediaConverter(v)) ? 24 : 12) + ((u.kind === 'device' || isMediaConverter(u)) ? 24 : 12) + 15;
            const minSilenceSq = minSilence * minSilence;
            
            // Only calculate Math.sqrt if we actually need it for force or collision
            if (distSq < maxDistSq || distSq < minSilenceSq) {
              const dist = Math.sqrt(distSq);
              
              if (distSq < maxDistSq) {
                const force = k2 / distSq;
                v.vx += (dx / dist) * force * 0.5 * this._alpha;
                v.vy += (dy / dist) * force * 0.5 * this._alpha;
              }
              
              if (distSq < minSilenceSq) {
                const overlap = minSilence - dist;
                v.vx += (dx / dist) * overlap * 0.15 * this._alpha;
                v.vy += (dy / dist) * overlap * 0.15 * this._alpha;
              }
            }
          }
        });
      });
      
      // 2. Attraction force (spring force along edges)
      this._edges.forEach(edge => {
        const v = this._nodes[edge.src]; const u = this._nodes[edge.dst];
        if (v && u) {
          if (v.fixed || u.fixed) return;
          
          const dx = v.x - u.x; const dy = v.y - u.y;
          const dist = Math.sqrt(dx * dx + dy * dy) || 1;
          
          const vDev = v.kind === 'device' || isMediaConverter(v);
          const uDev = u.kind === 'device' || isMediaConverter(u);
          const targetDist = (vDev && uDev) ? 100 : 70;
          const strength = 0.04;
          const force = (dist - targetDist) * strength;
          
          v.vx -= (dx / dist) * force * this._alpha;
          v.vy -= (dy / dist) * force * this._alpha;
          u.vx += (dx / dist) * force * this._alpha;
          u.vy += (dy / dist) * force * this._alpha;
        }
      });
      
      // 3. Update coordinates and clamp within bounds
      Object.values(this._nodes).forEach(node => {
        if (node.fixed || node.id === this._draggedNodeId) return;
        
        const maxV = 20;
        const vSpeed = Math.sqrt(node.vx * node.vx + node.vy * node.vy);
        if (vSpeed > maxV) {
          node.vx = (node.vx / vSpeed) * maxV;
          node.vy = (node.vy / vSpeed) * maxV;
        }
        
        node.x += node.vx; node.y += node.vy;
        node.x = Math.max(40, Math.min(width - 40, node.x));
        node.y = Math.max(40, Math.min(height - 40, node.y));
      });
      
      // 4. Update the DOM elements in-place!
      this._updateDOMPositions();
      
      // Decay alpha
      this._alpha *= 0.97;
      
      if (this._alpha < 0.05) {
        this._simulationRunning = false;
      } else {
        requestAnimationFrame(step);
      }
    };
    requestAnimationFrame(step);
  }

  _updateDOMPositions() {
    if (!this._domCache) return;
    
    this._edges.forEach(edge => {
      const src = this._nodes[edge.src]; const dst = this._nodes[edge.dst];
      if (!src || !dst) return;
      
      const edgeKey = `edge-${edge.src.replace(/:/g, '_')}-${edge.dst.replace(/:/g, '_')}`;
      const hoverKey = `edge-hover-${edge.src.replace(/:/g, '_')}-${edge.dst.replace(/:/g, '_')}`;
      
      const line = this._domCache.edges[edgeKey];
      const hoverLine = this._domCache.edges[hoverKey];
      
      if (line) {
        line.setAttribute('x1', src.x);
        line.setAttribute('y1', src.y);
        line.setAttribute('x2', dst.x);
        line.setAttribute('y2', dst.y);
      }
      if (hoverLine) {
        hoverLine.setAttribute('x1', src.x);
        hoverLine.setAttribute('y1', src.y);
        hoverLine.setAttribute('x2', dst.x);
        hoverLine.setAttribute('y2', dst.y);
      }
    });

    Object.values(this._nodes).forEach(node => {
      const nodeEl = this._domCache.nodes[node.id];
      if (nodeEl) {
        nodeEl.setAttribute('transform', `translate(${node.x},${node.y})`);
      }
    });
  }

  _setView(view) {
    this._cardView = view;
    this._config = { ...this._config, view: view };
    
    // Fire config-changed event to save the active view mode to dashboard card configuration
    const event = new CustomEvent("config-changed", {
      detail: { config: this._config },
      bubbles: true,
      composed: true
    });
    this.dispatchEvent(event);
    
    // Update local displays instantly in the DOM
    const wrapper = this.shadowRoot.getElementById('map-wrapper');
    const list = this.shadowRoot.getElementById('list-container');
    const grouped = this.shadowRoot.getElementById('grouped-container');
    
    if (wrapper) wrapper.style.display = view === 'map' ? 'block' : 'none';
    if (list) list.style.display = view === 'list' ? 'block' : 'none';
    if (grouped) grouped.style.display = view === 'grouped' ? 'block' : 'none';
    
    // Toggle active status for view buttons
    ['map', 'list', 'grouped'].forEach(v => {
      const btn = this.shadowRoot.getElementById(`btn-view-${v}`);
      if (btn) {
        if (v === view) btn.classList.add('active');
        else btn.classList.remove('active');
      }
    });

    this._renderGraph();
  }

  _setLayout(mode) {
    this._layoutMode = mode;
    localStorage.setItem('snmp_map_active_layout', mode);
    this._simulationRunning = false;
    this._hasMovedNodes = false;
    
    if (this._rawNodes && this._rawEdges) {
      this._nodes = {};
      this._calculateLayout(this._rawNodes, this._rawEdges);
      this._renderGraph();
      this._updateToolbar();
    } else {
      const entityId = 'sensor.snmp_network_topology';
      const entity = this._hass.states[entityId];
      if (entity) {
        this._fetchGraphData();
      }
    }
    
    // Explicitly call _render to update layout mode buttons active states
    this._render();
  }

  _render() {
    if (!this._hass || !this._config) return;

    const allLayouts = { ...this._config.layouts, ...this._customLayouts };
    const customLayoutNames = Object.keys(allLayouts).filter(m => !['clustered', 'concentric', 'force', 'grid'].includes(m));
    
    const fill = this._config.fill !== false;
    const width = fill ? this._width : safeDimension(this._config.width, 1000);
    const height = fill ? this._height : safeDimension(this._config.height, 600);
    
    let svgStyle = '';
    if (fill) {
      svgStyle = 'width: 100%; height: 100%; min-height: 500px;';
    } else {
      svgStyle = `width: ${width}px; height: ${height}px;`;
    }

    const gatewayColor = safeColor(this._config.gateway_color, '#d500f9');
    const switchColor = safeColor(this._config.switch_color, '#00e5ff');
    const apColor = safeColor(this._config.ap_color, '#00e5ff');
    const endpointColor = safeColor(this._config.endpoint_color, '#00e676');
    const downColor = safeColor(this._config.down_color, '#ff0000');
    const asleepColor = safeColor(this._config.asleep_color, '#ffb300');
    const awayColor = safeColor(this._config.away_color, '#b388ff');

    if (!this.shadowRoot.querySelector('svg')) {
      this.shadowRoot.innerHTML = `
        <style>
          ha-card {
            padding: 16px;
            color: var(--primary-text-color);
            background: var(--ha-card-background, var(--card-background-color, white));
            border-radius: var(--ha-card-border-radius, 12px);
            box-shadow: var(--ha-card-box-shadow, none);
            font-family: var(--paper-font-common-base_-_font-family, sans-serif);
            overflow: hidden;
            position: relative;
            display: flex;
            flex-direction: column;
            height: 100%;
            box-sizing: border-box;
          }
          .title { font-size: 1.2rem; font-weight: bold; margin-bottom: 8px; }
          .summary-bar { display: flex; gap: 24px; padding: 12px 16px; background: rgba(255,255,255,0.02); border: 1px solid var(--divider-color); border-radius: 6px; margin-bottom: 16px; font-size: 0.9rem; flex-wrap: wrap; align-items: center; }
          .summary-item { display: flex; align-items: center; gap: 6px; }
          .summary-icon { color: var(--primary-color); --mdc-icon-size: 18px; }
          .toolbar { display: flex; gap: 8px; margin-bottom: 12px; flex-wrap: wrap; align-items: center; }
          .toolbar button {
            background: var(--primary-color); color: var(--text-primary-color);
            border: none; padding: 6px 12px; border-radius: 4px;
            cursor: pointer; font-weight: 500; transition: opacity 0.2s;
          }
          .toolbar button:hover { opacity: 0.9; }
          .toolbar button.active { background: #ff9800 !important; color: white !important; }
          .toolbar button.btn-danger { background: var(--error-color) !important; color: white !important; }
          
          #map-wrapper {
            flex-grow: 1;
            width: 100%;
            height: 100%;
            min-height: 500px;
            position: relative;
          }
          svg {
            position: absolute;
            top: 0; left: 0;
            width: 100%; height: 100%;
            border-radius: 8px;
            background: rgba(0,0,0,0.2); box-shadow: inset 0 0 20px rgba(0,0,0,0.5);
            cursor: grab;
          }
          svg:active { cursor: grabbing; }
          .node { cursor: pointer; }
          .node circle { fill: #1a1a1a; stroke-width: 2px; transition: stroke 0.3s; }
          .node.unlinked circle {
            stroke: var(--error-color, #ff5252) !important;
            stroke-dasharray: 3,2;
            stroke-width: 2px !important;
            filter: drop-shadow(0 0 4px var(--error-color, #ff5252)) !important;
          }
          
          .node.gateway circle { stroke: var(--gateway-color); filter: drop-shadow(0 0 5px var(--gateway-color)); }
          .node.switch circle { stroke: var(--switch-color); filter: drop-shadow(0 0 5px var(--switch-color)); }
          .node.ap circle { stroke: var(--ap-color); filter: drop-shadow(0 0 5px var(--ap-color)); }
          .node.endpoint circle {
            fill: var(--endpoint-color);
            stroke: var(--ha-card-background, var(--card-background-color, #1a1a1a));
            stroke-width: 1.5px;
            filter: drop-shadow(0 0 3px var(--endpoint-color));
          }
          .node.endpoint.down circle {
            fill: var(--down-color) !important;
            filter: drop-shadow(0 0 3px var(--down-color)) !important;
            opacity: 0.6;
          }
          .node.endpoint.asleep circle {
            fill: var(--asleep-color) !important;
            filter: drop-shadow(0 0 3px var(--asleep-color)) !important;
            opacity: 0.8;
          }
          .node.endpoint.away circle {
            fill: var(--away-color) !important;
            filter: drop-shadow(0 0 3px var(--away-color)) !important;
            opacity: 0.8;
          }
          
          .node.media_converter circle { stroke: #2dd4bf; }
          .node.down circle { stroke: var(--down-color) !important; opacity: 0.6; }
          .node.path-cut circle { stroke-dasharray: 4,3; opacity: 0.9; }
          .node.endpoint.path-cut circle { fill: transparent !important; stroke: var(--down-color) !important; stroke-width: 2px; stroke-dasharray: none; filter: none !important; }
          .node.down text { fill: var(--down-color); }
          
          .node.asleep circle { stroke: var(--asleep-color) !important; opacity: 0.8; }
          .node.asleep text { fill: var(--asleep-color); }
          
          .node.away circle { stroke: var(--away-color) !important; opacity: 0.8; }
          .node.away text { fill: var(--away-color); }
          
          .edge { stroke: #fff; stroke-opacity: 0.15; stroke-width: 1.5px; }
          .edge.lldp { stroke: #ff9800; stroke-dasharray: 8,4; animation: flow 1s linear infinite; stroke-opacity: 0.5; }
          .edge.fdb { stroke: #00e5ff; stroke-opacity: 0.6; stroke-width: 2px; }
          
          .edge.speed-10g { stroke: #d500f9 !important; stroke-width: 3.5px !important; stroke-opacity: 0.8 !important; }
          .edge.speed-1g { stroke: var(--primary-color, #00e5ff) !important; stroke-width: 2px !important; stroke-opacity: 0.6 !important; }
          .edge.speed-100m { stroke: #ffab00 !important; stroke-width: 1.2px !important; stroke-opacity: 0.8 !important; stroke-dasharray: 4,3 !important; }
          .edge.coax { stroke: #2dd4bf; stroke-width: 3px; stroke-dasharray: 6,3; stroke-opacity: 0.8; }
          .edge.path-down { stroke: var(--error-color, #ff5252) !important; stroke-dasharray: 4,2 !important; animation: none !important; stroke-opacity: 0.85 !important; }
          
          @keyframes flow { to { stroke-dashoffset: -12; } }
          text .label-sub { font-size: 9px; fill: var(--secondary-text-color); font-weight: 400; }
          
          text {
            font-size: 11px; pointer-events: none;
            fill: var(--primary-text-color); text-shadow: 0 1px 3px rgba(0,0,0,0.8);
            font-weight: 500;
          }
          
          .modal {
            display: none;
            position: fixed;
            top: 0; left: 0; width: 100%; height: 100%;
            background: rgba(0,0,0,0.7);
            z-index: 1000;
            justify-content: center;
            align-items: center;
          }
          .modal-content {
            background: var(--ha-card-background, var(--card-background-color, white));
            padding: 20px;
            border-radius: 8px;
            width: 90%;
            max-width: 800px;
            max-height: 90%;
            overflow-y: auto;
            position: relative;
          }
          .close {
            position: absolute;
            top: 10px; right: 15px;
            font-size: 24px;
            cursor: pointer;
            color: var(--primary-text-color);
          }
        </style>
        <ha-card>
          <div class="title">SNMP Network Topology Map</div>
          <div class="toolbar" id="toolbar">
            <button id="btn-view-map" class="${this._cardView === 'map' ? 'active' : ''}">Map</button>
            <button id="btn-view-list" class="${this._cardView === 'list' ? 'active' : ''}">List</button>
            <button id="btn-view-grouped" class="${this._cardView === 'grouped' ? 'active' : ''}">Grouped</button>
            
            <span class="layout-control">|</span>
            <button id="btn-clustered" class="layout-control ${this._layoutMode === 'clustered' ? 'active' : ''}">Clustered</button>
            <button id="btn-concentric" class="layout-control ${this._layoutMode === 'concentric' ? 'active' : ''}">Concentric</button>
            <button id="btn-grid" class="layout-control ${this._layoutMode === 'grid' ? 'active' : ''}">Grid</button>
            <button id="btn-force" class="layout-control ${this._layoutMode === 'force' ? 'active' : ''}">Force</button>
            
            <span id="custom-buttons" class="layout-control"></span>
            
            <span class="layout-control">|</span>
            <button id="btn-zoom-in" class="layout-control">Zoom +</button>
            <button id="btn-zoom-out" class="layout-control">Zoom -</button>
            <button id="btn-reset-zoom" class="layout-control">Reset</button>
            <span class="layout-control">|</span>
            <button id="btn-save" class="layout-control" disabled>Save Layout</button>
            <button id="btn-cancel" class="layout-control" style="display: none; background: var(--secondary-background-color) !important; color: var(--primary-text-color) !important;">Cancel</button>
            <button id="btn-delete" class="layout-control btn-danger" style="display: none;">Delete Layout</button>
          </div>
          <div id="map-summary-bar" class="summary-bar" style="display: none;"></div>
          <div id="map-wrapper" style="${svgStyle} display: ${this._cardView === 'map' ? 'block' : 'none'};">
            <svg viewBox="0 0 ${width} ${height}">
              <defs>
                <pattern id="grid" width="40" height="40" patternUnits="userSpaceOnUse">
                  <path d="M 40 0 L 0 0 0 40" fill="none" stroke="rgba(255,255,255,0.03)" stroke-width="1"/>
                </pattern>
              </defs>
              <rect width="100%" height="100%" fill="url(#grid)" />
              <g id="viewport">
                <g id="edges"></g>
                <g id="nodes"></g>
              </g>
            </svg>
          </div>
          <div id="list-container" style="display: ${this._cardView === 'list' ? 'block' : 'none'}; padding: 15px;"></div>
          <div id="grouped-container" style="display: ${this._cardView === 'grouped' ? 'block' : 'none'}; padding: 15px;"></div>
          
          <div id="modal" class="modal">
            <div class="modal-content" style="padding: 0;">
              <div style="display: flex; justify-content: space-between; align-items: center; padding: 10px; background: rgba(0,0,0,0.2);">
                <div id="modal-title" style="font-weight: bold; padding-left: 10px;">Switch Configuration</div>
                <div style="display: flex; align-items: center; padding-right: 10px;">
                  <ha-icon id="modal-edit" icon="mdi:cog" style="cursor: pointer; margin-right: 30px;"></ha-icon>
                  <span class="close" style="position: static; cursor: pointer; font-size: 28px; line-height: 1;">&times;</span>
                </div>
              </div>
              <div id="modal-body" style="padding: 15px;"></div>
              <div id="modal-edit-body" style="display: none; padding: 15px;">
                <div style="text-align: right; margin-bottom: 10px;">
                  <button id="modal-save" style="background: var(--accent-color); color: white; border: none; padding: 5px 15px; border-radius: 4px; cursor: pointer;">Save Settings</button>
                </div>
                <div id="modal-editor-container"></div>
              </div>
            </div>
          </div>
        </ha-card>
      `;
      
      this._setupZoomPan();
      this._setupEvents();
    }
    
    this._updateColors();
    
    const wrapper = this.shadowRoot.getElementById('map-wrapper');
    if (wrapper) {
      wrapper.setAttribute('style', `${svgStyle} display: ${this._cardView === 'map' ? 'block' : 'none'};`);
    }
    const svg = this.shadowRoot.querySelector('svg');
    if (svg) {
      svg.setAttribute('viewBox', `0 0 ${width} ${height}`);
    }
    
    // Start observing wrapper size
    setTimeout(() => {
      const wrapperEl = this.shadowRoot.getElementById('map-wrapper');
      if (wrapperEl && !this._isObservingSvg && this._resizeObserver) {
        this._resizeObserver.observe(wrapperEl);
        this._isObservingSvg = true;
      }
    }, 0);
    
    const customSpan = this.shadowRoot.getElementById('custom-buttons');
    if (customSpan) {
      customSpan.innerHTML = customLayoutNames.map(m => `
        <button class="btn-custom ${this._layoutMode === m ? 'active' : ''}" data-mode="${escapeHtml(m)}">${escapeHtml(m)}</button>
      `).join('');
      
      this.shadowRoot.querySelectorAll('.btn-custom').forEach(btn => {
        btn.addEventListener('click', () => this._setLayout(btn.dataset.mode));
      });
    }
    
    this.shadowRoot.querySelectorAll('.toolbar button').forEach(btn => {
      if (btn.id === `btn-${this._layoutMode}`) {
        btn.classList.add('active');
      } else if (!btn.classList.contains('btn-custom')) {
        btn.classList.remove('active');
      }
    });
    
    const deleteBtn = this.shadowRoot.getElementById('btn-delete');
    if (deleteBtn) {
      const isCustom = !['clustered', 'concentric', 'force', 'grid'].includes(this._layoutMode);
      deleteBtn.style.display = isCustom ? 'inline-block' : 'none';
    }
    
    if (!this._simulationRunning) {
      this._renderGraph();
    }
  }

  _updateTransform() {
    const viewport = this.shadowRoot.getElementById('viewport');
    if (viewport) {
      viewport.setAttribute('transform', `translate(${this._panX}, ${this._panY}) scale(${this._zoom})`);
    }
  }

  _handleMouseMove(e) {
    if (this._isDraggingNode) {
      const node = this._nodes[this._draggedNodeId];
      if (node) {
        const svgEl = this.shadowRoot.querySelector('svg');
        if (!svgEl) return;
        const rect = svgEl.getBoundingClientRect();
        const mouseX = (e.clientX - rect.left - this._panX) / this._zoom;
        const mouseY = (e.clientY - rect.top - this._panY) / this._zoom;
        
        node.x = mouseX - this._dragOffsetX;
        node.y = mouseY - this._dragOffsetY;
        
        this._hasMovedNodes = true;
        this._updateToolbar();
        
        // Update dragged node position in-place
        const nodeEl = this._domCache ? this._domCache.nodes[node.id] : null;
        if (nodeEl) {
          nodeEl.setAttribute('transform', `translate(${node.x},${node.y})`);
        }
        
        // Update connected edges in-place
        this._edges.forEach(edge => {
          if (edge.src === node.id || edge.dst === node.id) {
            const src = this._nodes[edge.src];
            const dst = this._nodes[edge.dst];
            if (src && dst) {
              const edgeKey = `edge-${edge.src.replace(/:/g, '_')}-${edge.dst.replace(/:/g, '_')}`;
              const hoverKey = `edge-hover-${edge.src.replace(/:/g, '_')}-${edge.dst.replace(/:/g, '_')}`;
              
              const line = this._domCache ? this._domCache.edges[edgeKey] : null;
              const hoverLine = this._domCache ? this._domCache.edges[hoverKey] : null;
              
              if (line) {
                line.setAttribute('x1', src.x);
                line.setAttribute('y1', src.y);
                line.setAttribute('x2', dst.x);
                line.setAttribute('y2', dst.y);
              }
              if (hoverLine) {
                hoverLine.setAttribute('x1', src.x);
                hoverLine.setAttribute('y1', src.y);
                hoverLine.setAttribute('x2', dst.x);
                hoverLine.setAttribute('y2', dst.y);
              }
            }
          }
        });
      }
    } else if (this._isDragging) {
      this._panX = e.clientX - this._startX;
      this._panY = e.clientY - this._startY;
      this._updateTransform();
      
      localStorage.setItem('snmp_map_panX', this._panX);
      localStorage.setItem('snmp_map_panY', this._panY);
    }
  }

  _handleMouseUp() {
    this._isDraggingNode = false;
    this._isDragging = false;
    window.removeEventListener('mousemove', this._handleMouseMove);
    window.removeEventListener('mouseup', this._handleMouseUp);
  }

  _setupZoomPan() {
    const svg = this.shadowRoot.querySelector('svg');
    
    const fill = this._config?.fill !== false;
    const width = fill ? 1000 : safeDimension(this._config?.width, 1000);
    const height = fill ? 600 : safeDimension(this._config?.height, 600);
    
    this._zoom = parseFloat(localStorage.getItem('snmp_map_zoom')) || 0.95;
    
    const defaultPanX = (width - width * this._zoom) / 2;
    const defaultPanY = (height - height * this._zoom) / 2;
    
    this._panX = localStorage.getItem('snmp_map_panX') !== null ? parseFloat(localStorage.getItem('snmp_map_panX')) : defaultPanX;
    this._panY = localStorage.getItem('snmp_map_panY') !== null ? parseFloat(localStorage.getItem('snmp_map_panY')) : defaultPanY;
    
    this._updateTransform();

    svg.addEventListener('mousedown', (e) => {
      if (e.target.closest('.node')) return;
      this._isDragging = true;
      this._startX = e.clientX - this._panX;
      this._startY = e.clientY - this._panY;
      
      window.addEventListener('mousemove', this._handleMouseMove);
      window.addEventListener('mouseup', this._handleMouseUp);
    });

    svg.addEventListener('wheel', (e) => {
      e.preventDefault();
      const zoomFactor = 1.1; const oldZoom = this._zoom;
      if (e.deltaY < 0) this._zoom *= zoomFactor;
      else this._zoom /= zoomFactor;
      this._zoom = Math.max(0.2, Math.min(this._zoom, 5));
      const rect = svg.getBoundingClientRect();
      const mouseX = e.clientX - rect.left; const mouseY = e.clientY - rect.top;
      this._panX = mouseX - (mouseX - this._panX) * (this._zoom / oldZoom);
      this._panY = mouseY - (mouseY - this._panY) * (this._zoom / oldZoom);
      this._updateTransform();
      
      localStorage.setItem('snmp_map_zoom', this._zoom);
      localStorage.setItem('snmp_map_panX', this._panX);
      localStorage.setItem('snmp_map_panY', this._panY);
    }, { passive: false });
  }

  _setupEvents() {
    this.shadowRoot.getElementById('btn-view-map').addEventListener('click', () => this._setView('map'));
    this.shadowRoot.getElementById('btn-view-list').addEventListener('click', () => this._setView('list'));
    this.shadowRoot.getElementById('btn-view-grouped').addEventListener('click', () => this._setView('grouped'));

    this.shadowRoot.getElementById('btn-clustered').addEventListener('click', () => this._setLayout('clustered'));
    this.shadowRoot.getElementById('btn-concentric').addEventListener('click', () => this._setLayout('concentric'));
    this.shadowRoot.getElementById('btn-force').addEventListener('click', () => this._setLayout('force'));
    this.shadowRoot.getElementById('btn-grid').addEventListener('click', () => this._setLayout('grid'));
    
    this.shadowRoot.getElementById('btn-zoom-in').addEventListener('click', () => { this._zoom *= 1.2; this._zoom = Math.min(this._zoom, 5); this._updateTransform(); localStorage.setItem('snmp_map_zoom', this._zoom); });
    this.shadowRoot.getElementById('btn-zoom-out').addEventListener('click', () => { this._zoom /= 1.2; this._zoom = Math.max(0.2, this._zoom); this._updateTransform(); localStorage.setItem('snmp_map_zoom', this._zoom); });
    this.shadowRoot.getElementById('btn-reset-zoom').addEventListener('click', () => { 
      this._zoom = 0.95; 
      const fill = this._config?.fill !== false;
      const width = fill ? this._width : safeDimension(this._config?.width, 1000);
      const height = fill ? this._height : safeDimension(this._config?.height, 600);
      this._panX = (width - width * 0.95) / 2; 
      this._panY = (height - height * 0.95) / 2; 
      this._updateTransform(); 
      localStorage.removeItem('snmp_map_zoom');
      localStorage.removeItem('snmp_map_panX');
      localStorage.removeItem('snmp_map_panY');
    });
    
    this.shadowRoot.getElementById('btn-save').addEventListener('click', () => this._saveLayoutToApi());
    
    this.shadowRoot.getElementById('btn-cancel').addEventListener('click', () => {
      this._hasMovedNodes = false;
      this._fetchGraphData();
    });
    
    this.shadowRoot.getElementById('btn-delete').addEventListener('click', () => this._deleteLayoutFromApi());
    
    const nodesG = this.shadowRoot.getElementById('nodes');
    
    nodesG.addEventListener('click', (e) => {
      if (this._hasMovedNodes) return;
      
      try {
        const nodeG = e.target.closest('.node');
        if (nodeG) {
          const id = nodeG.dataset.id;
          const node = this._nodes[id];
          if (node) {
            const name = (node.attrs?.name || '').toLowerCase();
            const isAP = node.attrs?.is_ap || name.startsWith('ap ') || name.startsWith('ap-') || name === 'ap' || id.includes(':ap:');
            if (node.attrs?.integration === 'snmp_switch_manager' && !isAP) {
              this._openSwitchCard(node, id);
            } else {
              this._openDeviceDetailsCard(node, id);
            }
          }
        }
      } catch (err) {
        alert("Map Node Click Error: " + err.message + "\n" + err.stack);
        console.error(err);
      }
    });
    
    nodesG.addEventListener('mousedown', (e) => {
      const nodeG = e.target.closest('.node');
      if (nodeG) {
        this._isDraggingNode = true;
        this._draggedNodeId = nodeG.dataset.id;
        const node = this._nodes[this._draggedNodeId];
        const svgEl = this.shadowRoot.querySelector('svg');
        const rect = svgEl.getBoundingClientRect();
        const mouseX = (e.clientX - rect.left - this._panX) / this._zoom;
        const mouseY = (e.clientY - rect.top - this._panY) / this._zoom;
        this._dragOffsetX = mouseX - node.x;
        this._dragOffsetY = mouseY - node.y;
        
        window.addEventListener('mousemove', this._handleMouseMove);
        window.addEventListener('mouseup', this._handleMouseUp);
        e.stopPropagation();
      }
    });
  }

  _updateToolbar() {
    const saveBtn = this.shadowRoot.getElementById('btn-save');
    const cancelBtn = this.shadowRoot.getElementById('btn-cancel');
    const deleteBtn = this.shadowRoot.getElementById('btn-delete');
    
    if (saveBtn) saveBtn.disabled = !this._hasMovedNodes;
    if (cancelBtn) cancelBtn.style.display = (this._cardView === 'map' && this._hasMovedNodes) ? 'inline-block' : 'none';
    if (deleteBtn) {
      const isCustom = !['clustered', 'concentric', 'force', 'grid'].includes(this._layoutMode);
      deleteBtn.style.display = (this._cardView === 'map' && isCustom) ? 'inline-block' : 'none';
    }
  }

  async _saveLayoutToApi() {
    const name = prompt("Enter a name for this custom layout:", this._layoutMode);
    if (!name) return;
    
    const layoutData = {};
    Object.entries(this._nodes).forEach(([id, node]) => {
      layoutData[id] = { x: node.x, y: node.y };
    });
    
    const baseLayout = ['clustered', 'concentric', 'force', 'grid'].includes(this._layoutMode) ? this._layoutMode : 'clustered';
    
    const layouts = { ...this._config.layouts };
    layouts[name] = { base: baseLayout, positions: layoutData };
    
    this._config = {
      ...this._config,
      layouts: layouts
    };
    
    this._hasMovedNodes = false;
    this._layoutMode = name;
    
    // Dispatch config-changed event to persist custom layout in dashboard config
    const event = new CustomEvent("config-changed", {
      detail: { config: this._config },
      bubbles: true,
      composed: true
    });
    this.dispatchEvent(event);
    this._fetchGraphData();
  }

  async _deleteLayoutFromApi() {
    if (!confirm(`Are you sure you want to delete the layout "${this._layoutMode}"?`)) return;
    
    const layouts = { ...this._config.layouts };
    if (layouts[this._layoutMode]) {
      delete layouts[this._layoutMode];
    }
    
    this._config = {
      ...this._config,
      layouts: layouts
    };
    
    this._layoutMode = 'clustered';
    
    // Dispatch config-changed event to persist deletion in dashboard config
    const event = new CustomEvent("config-changed", {
      detail: { config: this._config },
      bubbles: true,
      composed: true
    });
    this.dispatchEvent(event);
    this._fetchGraphData();
  }

  _openSwitchCard(node) {
    if (!customElements.get('snmp-switch-manager-card')) {
      const entityId = node.attrs.entity_id;
      if (entityId) {
        const event = new CustomEvent('hass-more-info', {
          detail: { entityId: entityId },
          bubbles: true,
          composed: true
        });
        this.dispatchEvent(event);
      } else {
        alert("SNMP Switch Manager Card not found, and no correlated entity found for this device.");
      }
      return;
    }

    const modal = this.shadowRoot.getElementById('modal');
    const body = this.shadowRoot.getElementById('modal-body');
    const editBtn = this.shadowRoot.getElementById('modal-edit');
    const editBody = this.shadowRoot.getElementById('modal-edit-body');
    const editorContainer = this.shadowRoot.getElementById('modal-editor-container');
    const saveBtn = this.shadowRoot.getElementById('modal-save');
    const titleEl = this.shadowRoot.querySelector('#modal-title');
    
    modal.style.display = 'flex';
    body.innerHTML = '';
    if (editorContainer) editorContainer.innerHTML = '';
    editBody.style.display = 'none';
    body.style.display = 'block';
    if (editBtn) {
      editBtn.style.display = 'block';
      editBtn.icon = 'mdi:cog';
    }
    if (titleEl) titleEl.textContent = 'Switch Configuration';
    
    const card = document.createElement('snmp-switch-manager-card');
    const deviceSlug = node.attrs.device_slug || node.attrs.name.toLowerCase().replace(/[-\.]/g, '_');
    
    let baseConfig = {
      type: "custom:snmp-switch-manager-card",
      title: "",
      view: "panel",
      color_mode: "state",
      ports_per_row: 24,
      panel_width: 740,
      port_size: 18,
      show_labels: true,
      label_numbers_only: false,
      label_size: 8,
      info_position: "below",
      hide_diagnostics: false,
      hide_virtual_interfaces: false,
      calibration_mode: false,
      device: deviceSlug,
      horizontal_port_gap: 10,
      vertical_port_gap: 10
    };
    
    // Load from config
    const switchConfigs = this._config?.switch_configs || {};
    const userOverrides = switchConfigs[deviceSlug] || {};
    const config = { ...baseConfig, ...userOverrides, device: deviceSlug };
    
    card.setConfig(config);
    card.hass = this._hass;
    body.appendChild(card);
    
    let pendingConfig = { ...config };
    
    // Setup Edit Click
    editBtn.onclick = () => {
      if (editBody.style.display === 'none') {
        body.style.display = 'none';
        editBody.style.display = 'block';
        editBtn.icon = 'mdi:eye';
        
        // Create editor
        const editor = document.createElement('snmp-switch-manager-card-editor');
        editor.hass = this._hass;
        editor.setConfig(config);
        
        // Listen for config changes
        editor.addEventListener('config-changed', (ev) => {
          pendingConfig = ev.detail.config;
          // Update the preview card!
          card.setConfig(pendingConfig);
        });
        
        editorContainer.innerHTML = '';
        editorContainer.appendChild(editor);
      } else {
        body.style.display = 'block';
        editBody.style.display = 'none';
        editBtn.icon = 'mdi:cog';
      }
    };
    
    // Setup Save Click
    if (saveBtn) {
      saveBtn.onclick = () => {
        const switchConfigs = { ...this._config?.switch_configs };
        switchConfigs[deviceSlug] = pendingConfig;
        
        this._config = {
          ...this._config,
          switch_configs: switchConfigs
        };
        
        // Dispatch config-changed event to persist switch configs in dashboard config
        const event = new CustomEvent("config-changed", {
          detail: { config: this._config },
          bubbles: true,
          composed: true
        });
        this.dispatchEvent(event);
        alert("Settings saved successfully!");
        
        // Toggle back to view mode
        body.style.display = 'block';
        editBody.style.display = 'none';
        editBtn.icon = 'mdi:cog';
      };
    }
    
    const closeBtn = this.shadowRoot.querySelector('.close');
    closeBtn.onclick = () => { modal.style.display = 'none'; body.innerHTML = ''; };
    modal.onclick = (e) => { if (e.target === modal) { modal.style.display = 'none'; body.innerHTML = ''; } };
  }

  _getNodeConnection(nodeId) {
    let parentName = 'Unknown';
    let portName = 'Unknown';
    let type = '';
    this._edges.forEach(edge => {
      if (edge.src === edge.dst) return;
      if (edge.dst === nodeId && edge.kind === 'lldp') {
        const parent = this._nodes[edge.src];
        if (parent) parentName = parent.attrs?.name || 'Unknown';
        portName = edge.attrs?.local_port || edge.attrs?.port_name || edge.attrs?.bridge_port || 'Unknown';
        type = edge.attrs?.type || type;
      } else if (edge.src === nodeId && edge.kind === 'fdb') {
        const parent = this._nodes[edge.dst];
        if (parent) parentName = parent.attrs?.name || 'Unknown';
        portName = edge.attrs?.bridge_port || 'Unknown';
        type = edge.attrs?.type || type;
      }
    });
    return { parentName, portName, type };
  }

  // Endpoint nodes (NICs) belonging to the same physical device: same linked HA device or same name.
  _getSiblingNics(nodeId, node) {
    if (node.kind === 'device') return [];
    const normName = (n) => String(n || '').toLowerCase().replace(/[^a-z0-9]/g, '');
    const isMacLike = (n) => /^[0-9a-f]{12}$/.test(n);
    const myName = normName(node.attrs?.name);
    const myDev = node.attrs?.device_id;
    const nameUsable = myName && myName !== 'unknown' && !isMacLike(myName);
    return Object.entries(this._nodes || {})
      .filter(([otherId, other]) => {
        if (otherId === nodeId || other.kind === 'device') return false;
        if (myDev && other.attrs?.device_id === myDev) return true;
        return nameUsable && normName(other.attrs?.name) === myName;
      })
      .map(([otherId, other]) => ({ id: otherId, node: other }));
  }

  _openDeviceDetailsCard(node, id) {
    const modal = this.shadowRoot.getElementById('modal');
    const body = this.shadowRoot.getElementById('modal-body');
    const titleEl = this.shadowRoot.querySelector('#modal-title');
    const editBtn = this.shadowRoot.getElementById('modal-edit');
    const editBody = this.shadowRoot.getElementById('modal-edit-body');
    
    modal.style.display = 'flex';
    body.innerHTML = '';
    if (editBody) editBody.style.display = 'none';
    body.style.display = 'block';
    
    if (editBtn) editBtn.style.display = 'none';
    if (titleEl) titleEl.textContent = 'Device Details';

    const nodeId = id || node.id || '';
    const name = node.attrs?.name || nodeId.split(':').pop() || 'Unknown';
    const mac = node.attrs?.mac || 'Unknown';
    const ip = node.attrs?.ip || 'Unknown';
    const state = node.attrs?.state || 'down';
    const kind = isMediaConverter(node) ? 'Media converter' : (node.kind === 'device' ? (node.attrs?.is_ap ? 'Access Point' : 'Network Infrastructure') : 'Client Endpoint');
    const deviceId = node.attrs?.device_id;
    
    let stateLabel = 'Offline';
    let stateClass = 'offline';
    if (state === 'up') {
      stateLabel = 'Online';
      stateClass = 'online';
    } else if (state === 'asleep') {
      stateLabel = 'Asleep';
      stateClass = 'asleep';
    } else if (state === 'away') {
      stateLabel = 'Away';
      stateClass = 'away';
    }

    let parentName = 'Unknown';
    let portName = 'Unknown';
    this._edges.forEach(edge => {
      if (edge.src === edge.dst) return; // Skip self-loops
      if (edge.dst === nodeId && edge.kind === 'lldp') {
        const parent = this._nodes[edge.src];
        if (parent) parentName = parent.attrs?.name || 'Unknown';
        portName = edge.attrs?.local_port || edge.attrs?.port_name || edge.attrs?.bridge_port || 'Unknown';
      } else if (edge.src === nodeId && edge.kind === 'fdb') {
        const parent = this._nodes[edge.dst];
        if (parent) parentName = parent.attrs?.name || 'Unknown';
        portName = edge.attrs?.bridge_port || 'Unknown';
      }
    });

    // Multi-NIC grouping (wired + wireless / multiple MACs)
    const stateRank = { up: 4, asleep: 3, away: 2, down: 1 };
    const siblings = this._getSiblingNics(nodeId, node);
    const nics = siblings.length > 0
      ? [{ id: nodeId, node, current: true }, ...siblings].map(n => ({ ...n, conn: this._getNodeConnection(n.id) }))
      : [];
    if (nics.length > 0) {
      const best = nics.reduce((acc, n) => {
        const s = n.node.attrs?.state || 'down';
        return (stateRank[s] || 0) > (stateRank[acc] || 0) ? s : acc;
      }, 'down');
      if (best === 'up') { stateLabel = 'Online'; stateClass = 'online'; }
      else if (best === 'asleep') { stateLabel = 'Asleep'; stateClass = 'asleep'; }
      else if (best === 'away') { stateLabel = 'Away'; stateClass = 'away'; }
      else { stateLabel = 'Offline'; stateClass = 'offline'; }
    }
    const nicRowsHtml = nics.map((n, idx) => {
      const nState = n.node.attrs?.state || 'down';
      const nClass = nState === 'up' ? 'online' : (nState === 'down' ? 'offline' : nState);
      const nLabel = nState === 'up' ? 'Online' : (nState === 'down' ? 'Offline' : nState.charAt(0).toUpperCase() + nState.slice(1));
      const isWifi = n.conn.type === 'wifi' || n.node.attrs?.is_wireless;
      const icon = isWifi ? '📶 Wi-Fi' : (n.conn.parentName === 'Unknown' ? '❔ Unknown' : '🔌 Wired');
      return `
        <div style="display: flex; align-items: center; gap: 8px; flex-wrap: wrap; padding: 8px 10px; margin-bottom: 6px; border-radius: 6px; border: 1px solid ${n.current ? 'var(--primary-color)' : 'var(--divider-color)'}; background: ${n.current ? 'rgba(56,189,248,0.08)' : 'rgba(255,255,255,0.02)'}; font-size: 0.85rem;">
          <span style="min-width: 70px; font-weight: bold;">${escapeHtml(icon)}</span>
          <code style="flex: 1; min-width: 130px;">${escapeHtml(n.node.attrs?.mac || 'Unknown')}</code>
          <span>${escapeHtml(n.node.attrs?.ip || 'Unknown')}</span>
          <span class="details-badge ${escapeHtml(nClass)}" style="padding: 2px 6px; font-size: 0.7rem;">${escapeHtml(nLabel)}</span>
          <span style="flex-basis: 100%; color: var(--secondary-text-color); font-size: 0.8rem;">${escapeHtml(n.conn.parentName)} - ${escapeHtml(n.conn.portName)}</span>
          ${n.current
            ? '<span style="font-size: 0.75rem; color: var(--primary-color);">Viewing</span>'
            : `<button class="btn-view-nic" data-nic-index="${idx}" style="background: var(--primary-color); color: var(--text-primary-color); border: none; border-radius: 4px; padding: 2px 8px; font-size: 0.75rem; cursor: pointer;">View</button>`}
        </div>`;
    }).join('');
    const nicSectionHtml = nics.length > 0 ? `
        <div style="margin-bottom: 16px;">
          <div style="font-weight: bold; font-size: 0.95rem; color: var(--primary-color); margin-bottom: 8px; border-bottom: 1px solid var(--divider-color); padding-bottom: 4px;">Network Interfaces (${nics.length})</div>
          ${nicRowsHtml}
        </div>` : '';

    let lastSeenStr = 'Never';
    if (node.attrs?.last_seen) {
      const lastSeenDate = new Date(node.attrs.last_seen * 1000);
      const diffSecs = Math.floor((Date.now() - lastSeenDate.getTime()) / 1000);
      let relativeStr = '';
      if (diffSecs < 60) {
        relativeStr = 'just now';
      } else if (diffSecs < 3600) {
        const mins = Math.floor(diffSecs / 60);
        relativeStr = `${mins} minute${mins > 1 ? 's' : ''} ago`;
      } else if (diffSecs < 86400) {
        const hours = Math.floor(diffSecs / 3600);
        relativeStr = `${hours} hour${hours > 1 ? 's' : ''} ago`;
      } else {
        const days = Math.floor(diffSecs / 86400);
        relativeStr = `${days} day${days > 1 ? 's' : ''} ago`;
      }
      lastSeenStr = `${lastSeenDate.toLocaleString()} (${relativeStr})`;
    }

    // State duration calculation
    const history = node.attrs?.state_history || [];
    let durationStr = 'Unknown';
    if (history.length > 0) {
      const lastEvent = history[history.length - 1];
      const elapsedSec = Math.max(0, Math.floor(Date.now() / 1000 - lastEvent.timestamp));
      if (elapsedSec < 60) {
        durationStr = `${elapsedSec}s`;
      } else if (elapsedSec < 3600) {
        durationStr = `${Math.floor(elapsedSec / 60)}m`;
      } else if (elapsedSec < 86400) {
        durationStr = `${Math.floor(elapsedSec / 3600)}h ${Math.floor((elapsedSec % 3600) / 60)}m`;
      } else {
        durationStr = `${Math.floor(elapsedSec / 86400)}d ${Math.floor((elapsedSec % 86400) / 3600)}h`;
      }
    }

    function formatTime(timestamp) {
      const date = new Date(timestamp * 1000);
      return date.toLocaleString();
    }

    const getStateClass = (s) => {
      const val = (s || '').toLowerCase();
      if (val === 'up') return 'online';
      if (val === 'down') return 'offline';
      if (val === 'asleep') return 'asleep';
      if (val === 'away') return 'away';
      return val;
    };
    const formatStateLabel = (s) => {
      const val = (s || '').toLowerCase();
      if (val === 'up') return 'Online';
      if (val === 'down') return 'Offline';
      if (val === 'asleep') return 'Asleep';
      if (val === 'away') return 'Away';
      return s;
    };

    const asleepColor = safeColor(this._config?.asleep_color, '#ffb300');
    const awayColor = safeColor(this._config?.away_color, '#b388ff');

    // Construct history sections
    let historyHtml = '';
    if (history.length > 0) {
      const reversedHistory = [...history].reverse();
      const quickHistory = reversedHistory.slice(0, 3);
      const remainingHistory = reversedHistory.slice(3);
      
      historyHtml = `
        <div class="history-section" style="margin-top: 18px;">
          <div style="font-weight: bold; font-size: 0.95rem; color: var(--primary-color); margin-bottom: 8px; border-bottom: 1px solid var(--divider-color); padding-bottom: 4px;">State History</div>
          <div class="history-list" style="display: flex; flex-direction: column; gap: 6px;">
            ${quickHistory.map(h => {
              const badgeClass = `details-badge ${getStateClass(h.state)}`;
              return `
                <div style="display: flex; justify-content: space-between; align-items: center; font-size: 0.85rem; padding: 6px 10px; background: rgba(255,255,255,0.02); border-radius: 4px; border: 1px solid var(--divider-color);">
                  <span class="${badgeClass}" style="padding: 2px 6px; border-radius: 4px; font-size: 0.7rem;">${formatStateLabel(h.state)}</span>
                  <span style="color: var(--secondary-text-color); font-family: monospace;">${formatTime(h.timestamp)}</span>
                </div>
              `;
            }).join('')}
          </div>
          ${remainingHistory.length > 0 ? `
            <details style="margin-top: 10px; font-size: 0.85rem;">
              <summary style="cursor: pointer; color: var(--primary-color); user-select: none; font-weight: bold; padding: 4px 0;">Show Expanded History (${remainingHistory.length} more)</summary>
              <div style="display: flex; flex-direction: column; gap: 6px; margin-top: 6px; padding-left: 8px; border-left: 2px solid var(--divider-color);">
                ${remainingHistory.map(h => {
                  const badgeClass = `details-badge ${getStateClass(h.state)}`;
                  return `
                    <div style="display: flex; justify-content: space-between; align-items: center; font-size: 0.8rem; padding: 2px 0;">
                      <span class="${badgeClass}" style="padding: 1px 4px; border-radius: 4px; font-size: 0.65rem;">${formatStateLabel(h.state)}</span>
                      <span style="color: var(--secondary-text-color); font-family: monospace;">${formatTime(h.timestamp)}</span>
                    </div>
                  `;
                }).join('')}
              </div>
            </details>
          ` : ''}
        </div>
      `;
    } else {
      historyHtml = `
        <div style="font-size: 0.85rem; color: var(--secondary-text-color); font-style: italic; text-align: center; margin-top: 16px;">
          No state history recorded yet.
        </div>
      `;
    }

    const linkedIntegrations = node.attrs?.linked_integrations || [];
    let linkedIntegrationsHtml = '';
    if (linkedIntegrations.length > 0) {
      linkedIntegrationsHtml = `
        <div style="display: flex; gap: 6px; flex-wrap: wrap; align-items: center;">
          ${linkedIntegrations.map(integration => {
            const domain = integration.domain;
            const title = integration.title || domain;
            return `
              <div style="display: inline-flex; align-items: center; gap: 6px; background: rgba(255, 255, 255, 0.05); border: 1px solid rgba(255, 255, 255, 0.1); padding: 4px 8px; border-radius: 12px; font-size: 0.8rem; line-height: 1;">
                <img src="https://brands.home-assistant.io/_/${encodeURIComponent(domain)}/icon.png" style="width: 16px; height: 16px; object-fit: contain;" onerror="this.style.display='none';" />
                <span>${escapeHtml(title)}</span>
              </div>
            `;
          }).join('')}
        </div>
      `;
    } else {
      linkedIntegrationsHtml = `<span style="font-style: italic; color: var(--secondary-text-color); font-size: 0.85rem;">None</span>`;
    }

    body.innerHTML = `
      <style>
        .details-container {
          color: var(--primary-text-color);
          font-family: sans-serif;
        }
        .details-header {
          display: flex;
          align-items: center;
          justify-content: space-between;
          margin-bottom: 20px;
        }
        .details-title {
          font-size: 1.3rem;
          font-weight: bold;
        }
        .details-badge {
          padding: 4px 10px;
          border-radius: 12px;
          font-size: 0.8rem;
          font-weight: bold;
        }
        .details-badge.online { background: rgba(0, 230, 118, 0.15); color: #00e676; }
        .details-badge.offline { background: rgba(255, 0, 0, 0.15); color: #ff0000; }
        .details-badge.asleep { background: rgba(255, 179, 0, 0.15); color: ${asleepColor}; }
        .details-badge.away { background: rgba(179, 136, 255, 0.15); color: ${awayColor}; }
        .details-table {
          width: 100%;
          border-collapse: collapse;
          margin-bottom: 20px;
        }
        .details-table td {
          padding: 10px;
          border-bottom: 1px solid var(--divider-color);
        }
        .details-table td.label-col {
          font-weight: bold;
          color: var(--secondary-text-color);
          width: 35%;
        }
        .btn-ha-link {
          display: inline-block;
          background: var(--primary-color);
          color: var(--text-primary-color);
          padding: 8px 16px;
          border-radius: 4px;
          text-decoration: none;
          font-weight: 500;
          font-size: 0.9rem;
          transition: opacity 0.2s;
          text-align: center;
          width: 100%;
          box-sizing: border-box;
        }
        .btn-ha-link:hover {
          opacity: 0.9;
        }
        .btn-exclude {
          color: white;
          border: none;
          border-radius: 4px;
          padding: 6px 10px;
          font-size: 0.8rem;
          cursor: pointer;
          font-weight: 500;
          transition: opacity 0.2s;
        }
        .btn-exclude:hover { opacity: 0.9; }
        .btn-exclude[disabled] { opacity: 0.4; cursor: not-allowed; }
      </style>
      <div class="details-container">
        <div class="details-header">
          <div class="details-title">${escapeHtml(name)}</div>
          <span class="details-badge ${stateClass}">${escapeHtml(stateLabel)}</span>
        </div>
        ${nicSectionHtml}
        <table class="details-table">
          <tr>
            <td class="label-col">MAC Address</td>
            <td><code>${escapeHtml(mac)}</code></td>
          </tr>
          <tr>
            <td class="label-col">IP Address</td>
            <td>
              <div style="display: flex; align-items: center; justify-content: space-between;">
                <span>${escapeHtml(ip)}</span>
                ${ip !== 'Unknown' ? `<button id="btn-ping" style="background: var(--primary-color); color: var(--text-primary-color); border: none; border-radius: 4px; padding: 2px 8px; font-size: 0.75rem; cursor: pointer;">Ping</button>` : ''}
              </div>
              <div id="ping-result" style="font-size: 0.8rem; color: var(--secondary-text-color); margin-top: 4px; display: none;"></div>
            </td>
          </tr>
          <tr>
            <td class="label-col">Device Type</td>
            <td>${escapeHtml(kind)}</td>
          </tr>
          ${node.attrs?.path_note ? `<tr>
            <td class="label-col">Path</td>
            <td>${escapeHtml(node.attrs.path_note)}</td>
          </tr>` : ''}
          <tr>
            <td class="label-col">Connection Port</td>
            <td>${escapeHtml(parentName)} - ${escapeHtml(portName)}</td>
          </tr>
          <tr>
            <td class="label-col">Linked Integrations</td>
            <td>${linkedIntegrationsHtml}</td>
          </tr>
          <tr>
            <td class="label-col">Current Duration</td>
            <td><strong>${escapeHtml(durationStr)}</strong> (Since ${history.length > 0 ? escapeHtml(formatTime(history[history.length - 1].timestamp)) : 'unknown'})</td>
          </tr>
          <tr>
            <td class="label-col">Last Seen</td>
            <td>${escapeHtml(lastSeenStr)}</td>
          </tr>
        </table>
        ${historyHtml}
        
        <div style="margin-top: 15px; border-top: 1px solid var(--divider-color); padding-top: 12px;">
          <div style="font-weight: bold; font-size: 0.9rem; color: var(--secondary-text-color); margin-bottom: 8px;">Exclusion Controls</div>
          <div style="display: flex; gap: 8px; flex-wrap: wrap;">
            <button id="btn-exclude-mac" class="btn-exclude" style="background: var(--error-color, #ff5252); flex: 1; min-width: 90px;">Exclude MAC</button>
            <button id="btn-exclude-ip" class="btn-exclude" style="background: var(--error-color, #ff5252); flex: 1; min-width: 90px;" ${ip === 'Unknown' ? 'disabled' : ''}>Exclude IP</button>
            <button id="btn-exclude-name" class="btn-exclude" style="background: var(--error-color, #ff5252); flex: 1; min-width: 90px;" ${name === 'Unknown' ? 'disabled' : ''}>Exclude Name</button>
          </div>
        </div>

        <div style="margin-top: 15px; border-top: 1px solid var(--divider-color); padding-top: 12px;">
          <div style="font-weight: bold; font-size: 0.9rem; color: var(--secondary-text-color); margin-bottom: 8px;">Link Home Assistant Device</div>
          <div style="display: flex; gap: 8px; align-items: center;">
            <select id="select-ha-device" style="flex: 1; padding: 6px; border-radius: 4px; border: 1px solid var(--divider-color); background: var(--card-background-color, #1c1c1c); color: var(--primary-text-color); font-size: 0.85rem;">
              <option value="">-- Autodetect or Unlinked --</option>
              ${Object.values(this._hass?.devices || {})
                .filter(d => {
                  if (d.id === deviceId) return true;
                  
                  // Exclude devices that only belong to SNMP integrations.
                  const hasOtherIntegration = d.identifiers && d.identifiers.some(id => 
                    id[0] !== 'snmp_network_manager' && id[0] !== 'snmp_switch_manager'
                  );
                  return hasOtherIntegration;
                })
                .sort((a, b) => {
                  const nameA = a.name_by_user || a.name || '';
                  const nameB = b.name_by_user || b.name || '';
                  return nameA.localeCompare(nameB);
                }).map(d => {
                  const dName = d.name_by_user || d.name || d.id;
                  const info = [d.manufacturer, d.model].filter(Boolean).join(' ');
                  const label = info ? `${dName} (${info})` : dName;
                  return `<option value="${escapeHtml(d.id)}" ${d.id === deviceId ? 'selected' : ''}>${escapeHtml(label)}</option>`;
                }).join('')}
            </select>
            <button id="btn-save-link" style="background: var(--primary-color); color: var(--text-primary-color); border: none; border-radius: 4px; padding: 6px 12px; font-size: 0.8rem; cursor: pointer; font-weight: 500;">Save</button>
          </div>
        </div>

        <div style="margin-top: 20px;">
          ${deviceId ? `
            <a href="/config/devices/device/${escapeHtml(encodeURIComponent(deviceId))}" target="_blank" class="btn-ha-link">
              Open Home Assistant Device Page
            </a>
          ` : `
            <div style="font-size: 0.85rem; color: var(--secondary-text-color); font-style: italic; text-align: center;">
              This device has not been linked to a Home Assistant Device registry entry yet.
            </div>
          `}
        </div>
      </div>
    `;

    // Exclude button handlers
    const excludeMacBtn = this.shadowRoot.getElementById('btn-exclude-mac');
    if (excludeMacBtn) {
      excludeMacBtn.onclick = async () => {
        if (!confirm(`Are you sure you want to exclude MAC address ${mac} from the network map?`)) return;
        try {
          await this._hass.callWS({
            type: 'snmp_network_manager/exclude_device',
            exclude_type: 'mac',
            value: mac
          });
          modal.style.display = 'none';
        } catch (e) {
          alert(`Failed to exclude MAC: ${e.message}`);
        }
      };
    }
    
    const excludeIpBtn = this.shadowRoot.getElementById('btn-exclude-ip');
    if (excludeIpBtn && ip !== 'Unknown') {
      excludeIpBtn.onclick = async () => {
        if (!confirm(`Are you sure you want to exclude IP address ${ip} from the network map?`)) return;
        try {
          await this._hass.callWS({
            type: 'snmp_network_manager/exclude_device',
            exclude_type: 'ip',
            value: ip
          });
          modal.style.display = 'none';
        } catch (e) {
          alert(`Failed to exclude IP: ${e.message}`);
        }
      };
    }
    
    const excludeNameBtn = this.shadowRoot.getElementById('btn-exclude-name');
    if (excludeNameBtn && name !== 'Unknown') {
      excludeNameBtn.onclick = async () => {
        if (!confirm(`Are you sure you want to exclude device name "${name}" from the network map?`)) return;
        try {
          await this._hass.callWS({
            type: 'snmp_network_manager/exclude_device',
            exclude_type: 'name',
            value: name
          });
          modal.style.display = 'none';
        } catch (e) {
          alert(`Failed to exclude name: ${e.message}`);
        }
      };
    }

    // Switch to another NIC of the same device
    this.shadowRoot.querySelectorAll('.btn-view-nic').forEach(btn => {
      btn.onclick = () => {
        const target = nics[Number(btn.dataset.nicIndex)];
        if (target) this._openDeviceDetailsCard(target.node, target.id);
      };
    });

    // Ping button handler
    const pingBtn = this.shadowRoot.getElementById('btn-ping');
    const pingRes = this.shadowRoot.getElementById('ping-result');
    if (pingBtn && pingRes) {
      pingBtn.onclick = async () => {
        pingBtn.disabled = true;
        pingRes.style.display = 'block';
        pingRes.innerHTML = '<span style="color: var(--primary-color);">Pinging...</span>';
        try {
          const res = await this._hass.callWS({
            type: 'snmp_network_manager/ping_device',
            ip: ip
          });
          const latency = res.latency;
          if (latency === 'Timeout') {
            pingRes.innerHTML = '<span style="color: var(--error-color, #ff5252);">Ping Timeout (Offline)</span>';
          } else if (latency === 'Failed') {
            pingRes.innerHTML = '<span style="color: var(--error-color, #ff5252);">Ping Execution Failed</span>';
          } else {
            pingRes.innerHTML = `Ping Success: <strong style="color: #00e676;">${escapeHtml(latency)}</strong>`;
          }
        } catch (e) {
          pingRes.innerHTML = `<span style="color: var(--error-color, #ff5252);">Error: ${escapeHtml(e.message)}</span>`;
        } finally {
          pingBtn.disabled = false;
        }
      };
    }

    // Manual linker handler
    const saveLinkBtn = this.shadowRoot.getElementById('btn-save-link');
    const selectDevice = this.shadowRoot.getElementById('select-ha-device');
    if (saveLinkBtn && selectDevice) {
      saveLinkBtn.onclick = async () => {
        const selectedId = selectDevice.value;
        saveLinkBtn.disabled = true;
        try {
          await this._hass.callWS({
            type: 'snmp_network_manager/link_device',
            mac: mac,
            device_id: selectedId || null
          });
          modal.style.display = 'none';
          
          // Wait a short moment for reload and force refresh the graph
          setTimeout(() => {
            console.log("[SNMP Network Map] Forcing graph fetch after manual link update");
            this._fetchGraphData();
          }, 1000);
        } catch (e) {
          alert(`Failed to link device: ${e.message}`);
        } finally {
          saveLinkBtn.disabled = false;
        }
      };
    }

    const closeBtn = this.shadowRoot.querySelector('.close');
    closeBtn.onclick = () => { modal.style.display = 'none'; body.innerHTML = ''; };
    modal.onclick = (e) => { if (e.target === modal) { modal.style.display = 'none'; body.innerHTML = ''; } };
  }

  _renderGraph() {
    console.log("[SNMP Network Map] _renderGraph() called. this._nodes:", this._nodes, "view:", this._cardView);
    if (!this._nodes) {
      console.warn("[SNMP Network Map] _renderGraph: this._nodes is null or undefined!");
      return;
    }
    
    const asleepColor = safeColor(this._config.asleep_color, '#ffb300');
    const awayColor = safeColor(this._config.away_color, '#b388ff');
    const showUnlinked = this._config.show_unlinked_indicator !== false;
    
    // Toggle container display and Map counts
    const wrapperEl = this.shadowRoot.getElementById('map-wrapper');
    const listEl = this.shadowRoot.getElementById('list-container');
    const groupedEl = this.shadowRoot.getElementById('grouped-container');
    const mapSummaryBar = this.shadowRoot.getElementById('map-summary-bar');
    
    if (wrapperEl) wrapperEl.style.display = this._cardView === 'map' ? 'block' : 'none';
    if (listEl) listEl.style.display = this._cardView === 'list' ? 'block' : 'none';
    if (groupedEl) groupedEl.style.display = this._cardView === 'grouped' ? 'block' : 'none';
    
    if (mapSummaryBar) {
      if (this._cardView === 'map') {
        const gateways = Object.entries(this._nodes).filter(([id, n]) => {
          return n.kind === 'device' && isGatewayNode(n, id);
        });
        const switches = Object.entries(this._nodes).filter(([id, n]) => {
          const name = (n.attrs?.name || '').toLowerCase();
          const isGateway = isGatewayNode(n, id);
          const isAP = n.attrs?.is_ap || name.startsWith('ap ') || name.startsWith('ap-') || name === 'ap' || id.includes(':ap:');
          return n.kind === 'device' && n.attrs?.integration === 'snmp_switch_manager' && !isGateway && !isAP;
        });
        const caps = Object.entries(this._nodes).filter(([id, n]) => {
          const name = (n.attrs?.name || '').toLowerCase();
          return n.kind === 'device' && (n.attrs?.is_ap || name.startsWith('ap ') || name.startsWith('ap-') || name === 'ap' || id.includes(':ap:'));
        });
        const endpoints = Object.entries(this._nodes).filter(([id, n]) => n.kind === 'endpoint' && !isMediaConverter(n));
        const converters = Object.entries(this._nodes).filter(([id, n]) => isMediaConverter(n));
        
        let onlineCount = 0;
        let offlineCount = 0;
        let asleepCount = 0;
        let awayCount = 0;
        Object.values(this._nodes).forEach(n => {
          const state = n.attrs?.state || 'up';
          if (state === 'up') onlineCount++;
          else if (state === 'down') offlineCount++;
          else if (state === 'asleep') asleepCount++;
          else if (state === 'away') awayCount++;
        });

        mapSummaryBar.innerHTML = `
          <div class="summary-item">
            <ha-icon icon="mdi:shield-key" class="summary-icon"></ha-icon>
            <span><strong>Gateways:</strong> ${gateways.length}</span>
          </div>
          <div class="summary-item">
            <ha-icon icon="mdi:router-network" class="summary-icon"></ha-icon>
            <span><strong>Switches:</strong> ${switches.length}</span>
          </div>
          <div class="summary-item">
            <ha-icon icon="mdi:access-point" class="summary-icon"></ha-icon>
            <span><strong>APs:</strong> ${caps.length}</span>
          </div>
          <div class="summary-item">
            <ha-icon icon="mdi:lan-connect" class="summary-icon"></ha-icon>
            <span><strong>Endpoints:</strong> ${endpoints.length}</span>
          </div>
          ${converters.length > 0 ? `
          <div class="summary-item">
            <ha-icon icon="mdi:transit-connection-variant" class="summary-icon"></ha-icon>
            <span><strong>Media converters:</strong> ${converters.length}</span>
          </div>` : ''}
          <div class="summary-separator" style="width: 1px; background: var(--divider-color); margin: 0 4px; align-self: stretch;"></div>
          <div class="summary-item">
            <ha-icon icon="mdi:check-circle" class="summary-icon" style="color: #00e676;"></ha-icon>
            <span><strong>Online:</strong> ${onlineCount}</span>
          </div>
          <div class="summary-item">
            <ha-icon icon="mdi:close-circle" class="summary-icon" style="color: #ff0000;"></ha-icon>
            <span><strong>Offline:</strong> ${offlineCount}</span>
          </div>
          <div class="summary-item">
            <ha-icon icon="mdi:power-sleep" class="summary-icon" style="color: ${asleepColor};"></ha-icon>
            <span><strong>Asleep:</strong> ${asleepCount}</span>
          </div>
          <div class="summary-item">
            <ha-icon icon="mdi:home-export-outline" class="summary-icon" style="color: ${awayColor};"></ha-icon>
            <span><strong>Away:</strong> ${awayCount}</span>
          </div>
        `;
        mapSummaryBar.style.display = 'flex';
      } else {
        mapSummaryBar.style.display = 'none';
      }
    }

    // Show/hide layout buttons
    const layoutControls = this.shadowRoot.querySelectorAll('.layout-control');
    if (layoutControls) {
      layoutControls.forEach(el => {
        if (el.id === 'btn-cancel') {
          el.style.display = (this._cardView === 'map' && this._hasMovedNodes) ? 'inline-block' : 'none';
        } else if (el.id === 'btn-delete') {
          const isCustom = !['clustered', 'concentric', 'force', 'grid'].includes(this._layoutMode);
          el.style.display = (this._cardView === 'map' && isCustom) ? 'inline-block' : 'none';
        } else {
          el.style.display = this._cardView === 'map' ? 'inline-block' : 'none';
        }
      });
    }

    if (this._cardView === 'list') {
      if (listEl) {
        if (Object.keys(this._nodes || {}).length === 0) {
          listEl.innerHTML = '<div class="no-devices" style="color: var(--secondary-text-color); font-style: italic; padding: 10px;">No discovered devices found.</div>';
          return;
        }

        const allNodes = Object.entries(this._nodes).map(([id, node]) => {
          let type = 'Client';
          let icon = 'mdi:lan-connect';
          if (isMediaConverter(node)) {
            type = 'Media converter';
            icon = 'mdi:transit-connection-variant';
          } else if (node.kind === 'device') {
            const name = (node.attrs?.name || '').toLowerCase();
            const isGateway = isGatewayNode(node, id);
            const isAP = node.attrs?.is_ap || name.startsWith('ap ') || name.startsWith('ap-') || name === 'ap' || id.includes(':ap:');
            if (isGateway) {
              type = 'Gateway';
              icon = 'mdi:shield-key';
            } else if (isAP) {
              type = 'Access Point';
              icon = 'mdi:access-point';
            } else if (node.attrs?.integration === 'snmp_switch_manager') {
              type = 'Switch';
              icon = 'mdi:router-network';
            } else {
              type = 'Device';
              icon = 'mdi:help-network';
            }
          }
          
          const mac = node.attrs?.mac || node.attrs?.sysPhysAddr || '';
          const ip = node.attrs?.ip || node.attrs?.host || 'Unknown';
          const name = node.attrs?.name || mac || id;
          const isDown = node.attrs?.state === 'down';
          const isAsleep = node.attrs?.state === 'asleep';
          const isAway = node.attrs?.state === 'away';
          
          let parentName = 'Unknown';
          let portName = 'Unknown';
          
          this._edges.forEach(edge => {
            if (edge.src === edge.dst) return; // Skip self-loops
            if (edge.dst === id && edge.kind === 'lldp') {
              const parent = this._nodes[edge.src];
              if (parent) parentName = parent.attrs?.name || 'Unknown';
              portName = edge.attrs?.local_port || edge.attrs?.port_name || edge.attrs?.bridge_port || 'Unknown';
            } else if (edge.src === id && edge.kind === 'fdb') {
              const parent = this._nodes[edge.dst];
              if (parent) parentName = parent.attrs?.name || 'Unknown';
              portName = edge.attrs?.bridge_port || 'Unknown';
            }
          });
          
          return {
            id,
            node,
            name,
            mac,
            ip,
            type,
            icon,
            parentName,
            portName,
            isDown,
            isAsleep,
            isAway
          };
        });

        // Search Filter
        const query = (this._searchQuery || '').toLowerCase();
        const filteredNodes = allNodes.filter(item => {
          return (
            item.name.toLowerCase().includes(query) ||
            item.mac.toLowerCase().includes(query) ||
            item.ip.toLowerCase().includes(query) ||
            item.type.toLowerCase().includes(query) ||
            item.parentName.toLowerCase().includes(query) ||
            item.portName.toLowerCase().includes(query)
          );
        });

        // Dynamic summaries based on filtered list
        const gatewaysCount = filteredNodes.filter(item => item.type === 'Gateway').length;
        const switchesCount = filteredNodes.filter(item => item.type === 'Switch').length;
        const apsCount = filteredNodes.filter(item => item.type === 'Access Point').length;
        const endpointsCount = filteredNodes.filter(item => item.type === 'Client').length;
        const convertersCount = filteredNodes.filter(item => item.type === 'Media converter').length;

        // Sort
        filteredNodes.sort((a, b) => {
          let valA = a[this._sortKey];
          let valB = b[this._sortKey];
          
          if (this._sortKey === 'isDown') {
            valA = valA ? 1 : 0;
            valB = valB ? 1 : 0;
          }
          
          if (typeof valA === 'string') {
            return this._sortOrder === 'asc' 
              ? valA.localeCompare(valB, undefined, { numeric: true, sensitivity: 'base' })
              : valB.localeCompare(valA, undefined, { numeric: true, sensitivity: 'base' });
          } else {
            return this._sortOrder === 'asc' ? valA - valB : valB - valA;
          }
        });

          let onlineCount = 0;
          let offlineCount = 0;
          let asleepCount = 0;
          let awayCount = 0;
          filteredNodes.forEach(item => {
            if (item.isDown) offlineCount++;
            else if (item.isAsleep) asleepCount++;
            else if (item.isAway) awayCount++;
            else onlineCount++;
          });

          listEl.innerHTML = `
          <style>
            .search-bar { margin-bottom: 12px; }
            .search-bar input { width: 100%; max-width: 300px; padding: 8px 12px; border-radius: 4px; border: 1px solid var(--divider-color); background: rgba(0,0,0,0.2); color: var(--primary-text-color); }
            .device-table { width: 100%; border-collapse: collapse; margin-top: 8px; }
            .device-table th, .device-table td { padding: 10px; text-align: left; border-bottom: 1px solid var(--divider-color); }
            .device-table th { font-weight: bold; color: var(--secondary-text-color); }
            .device-table th.sort-header { cursor: pointer; user-select: none; }
            .device-table th.sort-header:hover { color: var(--primary-text-color); }
            .device-row { cursor: pointer; transition: background 0.2s; }
            .device-row:hover { background: rgba(255,255,255,0.05); }
            .device-name { font-weight: 500; display: flex; align-items: center; gap: 8px; }
            .device-icon { color: var(--primary-color); }
            .device-icon.down { color: var(--error-color); opacity: 0.6; }
            .device-icon.asleep { color: ${asleepColor}; opacity: 0.8; }
            .device-icon.away { color: ${awayColor}; opacity: 0.8; }
            .state-badge { padding: 3px 8px; border-radius: 12px; font-size: 0.75rem; font-weight: bold; }
            .state-badge.online { background: rgba(0, 230, 118, 0.15); color: #00e676; }
            .state-badge.offline { background: rgba(255, 0, 0, 0.15); color: #ff0000; }
            .state-badge.asleep { background: rgba(255, 179, 0, 0.15); color: ${asleepColor}; }
            .state-badge.away { background: rgba(179, 136, 255, 0.15); color: ${awayColor}; }
          </style>
          <div class="summary-bar">
            <div class="summary-item">
              <ha-icon icon="mdi:shield-key" class="summary-icon"></ha-icon>
              <span><strong>Gateways:</strong> ${gatewaysCount}</span>
            </div>
            <div class="summary-item">
              <ha-icon icon="mdi:router-network" class="summary-icon"></ha-icon>
              <span><strong>Switches:</strong> ${switchesCount}</span>
            </div>
            <div class="summary-item">
              <ha-icon icon="mdi:access-point" class="summary-icon"></ha-icon>
              <span><strong>APs:</strong> ${apsCount}</span>
            </div>
            <div class="summary-item">
              <ha-icon icon="mdi:lan-connect" class="summary-icon"></ha-icon>
              <span><strong>Endpoints:</strong> ${endpointsCount}</span>
            </div>
            ${convertersCount > 0 ? `
            <div class="summary-item">
              <ha-icon icon="mdi:transit-connection-variant" class="summary-icon"></ha-icon>
              <span><strong>Media converters:</strong> ${convertersCount}</span>
            </div>` : ''}
            <div class="summary-separator" style="width: 1px; background: var(--divider-color); margin: 0 4px; align-self: stretch;"></div>
            <div class="summary-item">
              <ha-icon icon="mdi:check-circle" class="summary-icon" style="color: #00e676;"></ha-icon>
              <span><strong>Online:</strong> ${onlineCount}</span>
            </div>
            <div class="summary-item">
              <ha-icon icon="mdi:close-circle" class="summary-icon" style="color: #ff0000;"></ha-icon>
              <span><strong>Offline:</strong> ${offlineCount}</span>
            </div>
            <div class="summary-item">
              <ha-icon icon="mdi:power-sleep" class="summary-icon" style="color: ${asleepColor};"></ha-icon>
              <span><strong>Asleep:</strong> ${asleepCount}</span>
            </div>
            <div class="summary-item">
              <ha-icon icon="mdi:home-export-outline" class="summary-icon" style="color: ${awayColor};"></ha-icon>
              <span><strong>Away:</strong> ${awayCount}</span>
            </div>
          </div>
          
          <div class="search-bar">
            <input type="text" id="list-search" placeholder="Search devices..." value="${escapeHtml(this._searchQuery || '')}" />
          </div>
          
          <table class="device-table">
            <thead>
              <tr>
                <th class="sort-header" data-key="name">Device ${this._sortKey === 'name' ? (this._sortOrder === 'asc' ? ' ▲' : ' ▼') : ''}</th>
                <th class="sort-header" data-key="type">Type ${this._sortKey === 'type' ? (this._sortOrder === 'asc' ? ' ▲' : ' ▼') : ''}</th>
                <th class="sort-header" data-key="mac">MAC Address ${this._sortKey === 'mac' ? (this._sortOrder === 'asc' ? ' ▲' : ' ▼') : ''}</th>
                <th class="sort-header" data-key="ip">IP Address ${this._sortKey === 'ip' ? (this._sortOrder === 'asc' ? ' ▲' : ' ▼') : ''}</th>
                <th class="sort-header" data-key="parentName">Connected Switch / Port ${this._sortKey === 'parentName' ? (this._sortOrder === 'asc' ? ' ▲' : ' ▼') : ''}</th>
                <th class="sort-header" data-key="isDown">Status ${this._sortKey === 'isDown' ? (this._sortOrder === 'asc' ? ' ▲' : ' ▼') : ''}</th>
              </tr>
            </thead>
            <tbody>
              ${filteredNodes.map(item => {
                const isUnlinked = !item.node?.attrs?.device_id;
                const unlinkedHtml = (showUnlinked && isUnlinked)
                  ? `<ha-icon icon="mdi:link-off" title="Unlinked from Home Assistant Device" style="--mdc-icon-size: 14px; color: var(--error-color, #ff5252); margin-left: 4px; opacity: 0.8; vertical-align: middle;"></ha-icon>`
                  : '';
                return `
                  <tr class="device-row" data-id="${escapeHtml(item.id)}">
                    <td class="device-name">
                      <ha-icon icon="${escapeHtml(item.icon)}" class="device-icon ${item.isDown ? 'down' : (item.isAsleep ? 'asleep' : (item.isAway ? 'away' : ''))}"></ha-icon>
                      <span>${escapeHtml(item.name)}</span>${unlinkedHtml}
                    </td>
                    <td>${escapeHtml(item.type)}</td>
                    <td><code>${escapeHtml(item.mac)}</code></td>
                    <td>${escapeHtml(item.ip)}</td>
                    <td>${escapeHtml(item.parentName)} - ${escapeHtml(item.portName)}</td>
                    <td>
                      <span class="state-badge ${item.isDown ? 'offline' : (item.isAsleep ? 'asleep' : (item.isAway ? 'away' : 'online'))}">
                        ${item.isDown ? 'Offline' : (item.isAsleep ? 'Asleep' : (item.isAway ? 'Away' : 'Online'))}
                      </span>
                    </td>
                  </tr>
                `;
              }).join('')}
            </tbody>
          </table>
        `;
        
        const searchInput = listEl.querySelector('#list-search');
        if (searchInput) {
          searchInput.oninput = (e) => {
            this._searchQuery = e.target.value;
            this._renderGraph();
          };
          
          if (this.shadowRoot.activeElement === searchInput || this._searchQuery) {
            searchInput.focus();
            const val = searchInput.value;
            searchInput.value = '';
            searchInput.value = val;
          }
        }

        listEl.querySelectorAll('.sort-header').forEach(header => {
          header.onclick = () => {
            const key = header.getAttribute('data-key');
            if (this._sortKey === key) {
              this._sortOrder = this._sortOrder === 'asc' ? 'desc' : 'asc';
            } else {
              this._sortKey = key;
              this._sortOrder = 'asc';
            }
            this._renderGraph();
          };
        });

        listEl.querySelectorAll('.device-row').forEach(row => {
          row.onclick = () => {
            try {
              const id = row.getAttribute('data-id');
              const node = this._nodes[id];
              if (node) {
                const name = (node.attrs?.name || '').toLowerCase();
                const isAP = node.attrs?.is_ap || name.startsWith('ap ') || name.startsWith('ap-') || name === 'ap' || id.includes(':ap:');
                if (node.attrs?.integration === 'snmp_switch_manager' && !isAP) {
                  this._openSwitchCard(node, id);
                } else {
                  this._openDeviceDetailsCard(node, id);
                }
              }
            } catch (err) {
              alert("List Row Click Error: " + err.message + "\n" + err.stack);
              console.error(err);
            }
          };
        });
      }
      return;
    }

    if (this._cardView === 'grouped') {
      if (groupedEl) {
        if (Object.keys(this._nodes || {}).length === 0) {
          groupedEl.innerHTML = '<div class="no-devices" style="color: var(--secondary-text-color); font-style: italic; padding: 10px;">No discovered devices found.</div>';
          return;
        }

        // Programmatically identify all parent groups by scanning the edges
        const parentMap = new Map();
        
        // Pre-initialize all kind === 'device' nodes (and media converters) as potential parent groups
        Object.entries(this._nodes).forEach(([id, n]) => {
          if (n.kind === 'device' || isMediaConverter(n)) {
            parentMap.set(id, []);
          }
        });

        this._edges.forEach(edge => {
          let parentId = null;
          let childId = null;
          let port = 'Unknown';
          
          if (edge.kind === 'lldp') {
            parentId = edge.src;
            childId = edge.dst;
            port = edge.attrs?.local_port || edge.attrs?.port_name || 'Link';
          } else if (edge.kind === 'fdb') {
            parentId = edge.dst;
            childId = edge.src;
            port = edge.attrs?.bridge_port || 'Unknown';
          }
          
          if (parentId && childId && parentMap.has(parentId)) {
            if (parentId === childId) {
              return; // Skip self-loops
            }
            const childNode = this._nodes[childId];
            if (childNode) {
              const existing = parentMap.get(parentId);
              if (!existing.some(item => item.id === childId)) {
                existing.push({
                  id: childId,
                  node: childNode,
                  port: port
                });
              }
            }
          }
        });

        // Filter out parent groups that are endpoints or are not in _nodes
        const sortedParents = Array.from(parentMap.entries()).filter(([pId, _]) => this._nodes[pId]);
        
        // Sort parent groups alphabetically by name
        sortedParents.sort((a, b) => {
          const nameA = this._nodes[a[0]].attrs?.name || a[0];
          const nameB = this._nodes[b[0]].attrs?.name || b[0];
          return nameA.localeCompare(nameB, undefined, { numeric: true, sensitivity: 'base' });
        });

        // Sort children inside each group by port name
        sortedParents.forEach(([_, children]) => {
          children.sort((a, b) => a.port.localeCompare(b.port, undefined, { numeric: true }));
        });

        const query = (this._searchQuery || '').toLowerCase();
        
        const displayedGateways = new Set();
        const displayedSwitches = new Set();
        const displayedAPs = new Set();
        const displayedConverters = new Set();
        const displayedEndpoints = new Set();
        
        const filteredGroups = [];
        
        sortedParents.forEach(([parentId, children]) => {
          const parentNode = this._nodes[parentId];
          const parentName = (parentNode.attrs?.name || parentId).toLowerCase();
          const parentIp = (parentNode.attrs?.ip || '').toLowerCase();
          
          const matchingChildren = children.filter(item => {
            const childName = (item.node.attrs?.name || '').toLowerCase();
            const childMac = (item.node.attrs?.mac || '').toLowerCase();
            const childIp = (item.node.attrs?.ip || '').toLowerCase();
            const childPort = (item.port || '').toLowerCase();
            return childName.includes(query) || childMac.includes(query) || childIp.includes(query) || childPort.includes(query);
          });
          
          const parentMatches = parentName.includes(query) || parentIp.includes(query);
          
          if (parentMatches || matchingChildren.length > 0) {
            const childrenToShow = parentMatches ? children : matchingChildren;
            filteredGroups.push({
              parentId,
              parentNode,
              children: childrenToShow
            });
            
            // Track unique displayed devices
            const pName = (parentNode.attrs?.name || '').toLowerCase();
            const isGateway = isGatewayNode(parentNode, parentId);
            const isAP = parentNode.attrs?.is_ap || pName.startsWith('ap ') || pName.startsWith('ap-') || pName === 'ap' || parentId.includes(':ap:');
            
            if (isGateway) {
              displayedGateways.add(parentId);
            } else if (isAP) {
              displayedAPs.add(parentId);
            } else if (isMediaConverter(parentNode)) {
              displayedConverters.add(parentId);
            } else if (parentNode.attrs?.integration === 'snmp_switch_manager') {
              displayedSwitches.add(parentId);
            }
            
            childrenToShow.forEach(item => {
              const cName = (item.node.attrs?.name || '').toLowerCase();
              const cIsGateway = isGatewayNode(item.node, item.id);
              const cIsAP = item.node.attrs?.is_ap || cName.startsWith('ap ') || cName.startsWith('ap-') || cName === 'ap' || item.id.includes(':ap:');
              
              if (item.node.kind === 'endpoint' && !isMediaConverter(item.node)) {
                displayedEndpoints.add(item.id);
              } else if (isMediaConverter(item.node)) {
                displayedConverters.add(item.id);
              } else if (cIsGateway) {
                displayedGateways.add(item.id);
              } else if (cIsAP) {
                displayedAPs.add(item.id);
              } else if (item.node.attrs?.integration === 'snmp_switch_manager') {
                displayedSwitches.add(item.id);
              }
            });
          }
        });

        const totalGateways = displayedGateways.size;
        const totalSwitches = displayedSwitches.size;
        const totalAPs = displayedAPs.size;
        const totalConverters = displayedConverters.size;
        const totalEndpoints = displayedEndpoints.size;

        const allDisplayedIds = new Set([
          ...displayedGateways,
          ...displayedSwitches,
          ...displayedAPs,
          ...displayedConverters,
          ...displayedEndpoints
        ]);
        let onlineCount = 0;
        let offlineCount = 0;
        let asleepCount = 0;
        let awayCount = 0;
        allDisplayedIds.forEach(nid => {
          const node = this._nodes[nid];
          if (node) {
            const state = node.attrs?.state || 'up';
            if (state === 'up') onlineCount++;
            else if (state === 'down') offlineCount++;
            else if (state === 'asleep') asleepCount++;
            else if (state === 'away') awayCount++;
          }
        });

        groupedEl.innerHTML = `
          <style>
            .switch-group { margin-bottom: 28px; }
            .switch-header { display: flex; align-items: center; gap: 8px; font-size: 1.1rem; font-weight: bold; border-bottom: 2px solid var(--primary-color); padding-bottom: 8px; margin-bottom: 12px; cursor: pointer; transition: color 0.2s; }
            .switch-header:hover { color: var(--primary-color); }
            .switch-icon { color: var(--primary-color); }
            .port-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(280px, 1fr)); gap: 12px; }
            .port-card { background: rgba(255,255,255,0.03); border: 1px solid var(--divider-color); border-radius: 6px; padding: 10px; display: flex; align-items: center; justify-content: space-between; cursor: pointer; transition: all 0.2s; }
            .port-card:hover { background: rgba(255,255,255,0.07); border-color: var(--primary-color); }
            .port-info { display: flex; flex-direction: column; gap: 2px; }
            .port-num { font-size: 0.75rem; color: var(--secondary-text-color); font-weight: bold; }
            .dev-name { font-weight: 500; font-size: 0.9rem; }
            .dev-ip { font-size: 0.75rem; color: var(--secondary-text-color); }
            .device-icon.down { color: var(--error-color); opacity: 0.6; }
            .device-icon.asleep { color: ${asleepColor}; opacity: 0.8; }
            .device-icon.away { color: ${awayColor}; opacity: 0.8; }
            .search-bar { margin-bottom: 12px; }
            .search-bar input { width: 100%; max-width: 300px; padding: 8px 12px; border-radius: 4px; border: 1px solid var(--divider-color); background: rgba(0,0,0,0.2); color: var(--primary-text-color); }
          </style>
          
          <div class="summary-bar">
            <div class="summary-item">
              <ha-icon icon="mdi:shield-key" class="summary-icon"></ha-icon>
              <span><strong>Gateways:</strong> ${totalGateways}</span>
            </div>
            <div class="summary-item">
              <ha-icon icon="mdi:router-network" class="summary-icon"></ha-icon>
              <span><strong>Switches:</strong> ${totalSwitches}</span>
            </div>
            <div class="summary-item">
              <ha-icon icon="mdi:access-point" class="summary-icon"></ha-icon>
              <span><strong>APs:</strong> ${totalAPs}</span>
            </div>
            <div class="summary-item">
              <ha-icon icon="mdi:lan-connect" class="summary-icon"></ha-icon>
              <span><strong>Endpoints:</strong> ${totalEndpoints}</span>
            </div>
            ${totalConverters > 0 ? `
            <div class="summary-item">
              <ha-icon icon="mdi:transit-connection-variant" class="summary-icon"></ha-icon>
              <span><strong>Media converters:</strong> ${totalConverters}</span>
            </div>` : ''}
            <div class="summary-separator" style="width: 1px; background: var(--divider-color); margin: 0 4px; align-self: stretch;"></div>
            <div class="summary-item">
              <ha-icon icon="mdi:check-circle" class="summary-icon" style="color: #00e676;"></ha-icon>
              <span><strong>Online:</strong> ${onlineCount}</span>
            </div>
            <div class="summary-item">
              <ha-icon icon="mdi:close-circle" class="summary-icon" style="color: #ff0000;"></ha-icon>
              <span><strong>Offline:</strong> ${offlineCount}</span>
            </div>
            <div class="summary-item">
              <ha-icon icon="mdi:power-sleep" class="summary-icon" style="color: ${asleepColor};"></ha-icon>
              <span><strong>Asleep:</strong> ${asleepCount}</span>
            </div>
            <div class="summary-item">
              <ha-icon icon="mdi:home-export-outline" class="summary-icon" style="color: ${awayColor};"></ha-icon>
              <span><strong>Away:</strong> ${awayCount}</span>
            </div>
          </div>

          <div class="search-bar">
            <input type="text" id="grouped-search" placeholder="Search devices..." value="${escapeHtml(this._searchQuery || '')}" />
          </div>
 
          ${filteredGroups.map(({ parentId, parentNode, children }) => {
            let icon = 'mdi:help-network';
            const isGateway = isGatewayNode(parentNode, parentId);
            if (isGateway) {
              icon = 'mdi:shield-key';
            } else if (parentNode.attrs?.is_ap) {
              icon = 'mdi:access-point';
            } else if (isMediaConverter(parentNode)) {
              icon = 'mdi:transit-connection-variant';
            } else if (parentNode.attrs?.integration === 'snmp_switch_manager') {
              icon = 'mdi:router-network';
            }
            
            return `
              <div class="switch-group" data-id="${escapeHtml(parentId)}">
                <div class="switch-header">
                  <ha-icon icon="${escapeHtml(icon)}" class="switch-icon"></ha-icon>
                  <span>${escapeHtml(parentNode.attrs?.name || parentId)}</span>
                  <span style="font-size: 0.8rem; font-weight: normal; color: var(--secondary-text-color); margin-left: 8px;">
                    (${children.length} connected)
                  </span>
                </div>
                ${children.length === 0 ? 
                  '<div class="no-devices" style="color: var(--secondary-text-color); font-style: italic; padding: 10px 0 10px 20px;">No devices connected.</div>' :
                  `
                  <div class="port-grid">
                    ${children.map(item => {
                      const mac = item.node.attrs?.mac || '';
                      const ip = item.node.attrs?.ip || 'Unknown';
                      const rawName = item.node.attrs?.name || mac;
                      const name = (rawName.includes('-') || rawName.includes('_') || rawName === rawName.toLowerCase()) && !/^([0-9A-Fa-f]{2}[:-]){5}([0-9A-Fa-f]{2})$/.test(rawName) && !/^\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3}$/.test(rawName)
                        ? rawName.replace(/[-_]/g, ' ').replace(/\b\w/g, c => c.toUpperCase()).replace(/([A-Za-z])'S\b/g, "$1's")
                        : rawName;
                      const state = item.node.attrs?.state || 'down';
                      const childIcon = isMediaConverter(item.node) ? 'mdi:transit-connection-variant' : (item.node.attrs?.is_ap ? 'mdi:access-point' : 'mdi:lan-connect');
                      
                      let iconColor = '#00e676';
                      if (state === 'down') iconColor = 'var(--error-color)';
                      else if (state === 'asleep') iconColor = asleepColor;
                      else if (state === 'away') iconColor = awayColor;
 
                      const isUnlinked = !item.node?.attrs?.device_id;
                      const unlinkedHtml = (showUnlinked && isUnlinked)
                        ? `<ha-icon icon="mdi:link-off" title="Unlinked from Home Assistant Device" style="--mdc-icon-size: 13px; color: var(--error-color, #ff5252); margin-left: 4px; opacity: 0.8; vertical-align: middle;"></ha-icon>`
                        : '';
                      return `
                        <div class="port-card" data-id="${escapeHtml(item.id)}">
                          <div class="port-info">
                            <span class="port-num">${escapeHtml(item.port)}</span>
                            <span class="dev-name">${escapeHtml(name)}${unlinkedHtml}</span>
                            <span class="dev-ip">${escapeHtml(ip)}</span>
                          </div>
                          <ha-icon icon="${escapeHtml(childIcon)}" style="color: ${iconColor};" class="device-icon ${state === 'down' ? 'down' : (state === 'asleep' ? 'asleep' : (state === 'away' ? 'away' : ''))}"></ha-icon>
                        </div>
                      `;
                    }).join('')}
                  </div>
                  `
                }
              </div>
            `;
          }).join('')}
        `;
 
        const searchInput = groupedEl.querySelector('#grouped-search');
        if (searchInput) {
          searchInput.oninput = (e) => {
            this._searchQuery = e.target.value;
            this._renderGraph();
          };
          
          if (this.shadowRoot.activeElement === searchInput || this._searchQuery) {
            searchInput.focus();
            const val = searchInput.value;
            searchInput.value = '';
            searchInput.value = val;
          }
        }
 
        // Add click listener on switch header
        groupedEl.querySelectorAll('.switch-group').forEach(group => {
          const header = group.querySelector('.switch-header');
          if (header) {
            header.onclick = (e) => {
              e.stopPropagation();
              const id = group.getAttribute('data-id');
              const node = this._nodes[id];
              if (node) {
                const name = (node.attrs?.name || '').toLowerCase();
                const isAP = node.attrs?.is_ap || name.startsWith('ap ') || name.startsWith('ap-') || name === 'ap' || id.includes(':ap:');
                if (node.attrs?.integration === 'snmp_switch_manager' && !isAP) {
                  this._openSwitchCard(node);
                } else {
                  this._openDeviceDetailsCard(node);
                }
              }
            };
          }
        });
 
        // Add click listener to open device info or switch card on port cards
        groupedEl.querySelectorAll('.port-card').forEach(card => {
          card.onclick = () => {
            try {
              const id = card.getAttribute('data-id');
              const node = this._nodes[id];
              if (node) {
                const name = (node.attrs?.name || '').toLowerCase();
                const isAP = node.attrs?.is_ap || name.startsWith('ap ') || name.startsWith('ap-') || name === 'ap' || id.includes(':ap:');
                if (node.attrs?.integration === 'snmp_switch_manager' && !isAP) {
                  this._openSwitchCard(node, id);
                } else {
                  this._openDeviceDetailsCard(node, id);
                }
              }
            } catch (err) {
              alert("Grouped Port Click Error: " + err.message + "\n" + err.stack);
              console.error(err);
            }
          };
        });
      }
      return;
    }

    const edgesG = this.shadowRoot.getElementById('edges'); const nodesG = this.shadowRoot.getElementById('nodes');
    if (!edgesG || !nodesG) return;

    edgesG.innerHTML = this._edges.map(edge => {
      const src = this._nodes[edge.src]; const dst = this._nodes[edge.dst];
      if (!src || !dst) return '';
      
      const portInfo = edge.attrs?.bridge_port ? `Port ${edge.attrs.bridge_port}` : 'Link';
      const srcName = src.attrs?.name || edge.src.split(':').pop();
      const dstName = dst.attrs?.name || edge.dst.split(':').pop();
      
      const speed = edge.attrs?.speed;
      let speedStr = '';
      let speedClass = '';
      if (speed !== undefined) {
        const speedVal = parseInt(speed, 10);
        speedStr = speedVal >= 1000 ? ` - ${speedVal / 1000} Gbps` : ` - ${speedVal} Mbps`;
        if (speedVal >= 10000) {
          speedClass = ' speed-10g';
        } else if (speedVal >= 1000) {
          speedClass = ' speed-1g';
        } else if (speedVal > 0 && speedVal <= 100) {
          speedClass = ' speed-100m';
        }
      }
      
      const isCoax = edge.attrs?.link === 'coax';
      let title;
      if (isCoax) {
        const phyRate = edge.attrs?.phy_rate;
        let phyStr = '';
        if (phyRate !== undefined && phyRate !== null && phyRate !== '') {
          const phyNum = Number(phyRate);
          if (Number.isFinite(phyNum)) {
            phyStr = ` - ${phyNum >= 1000 ? `${Math.round(phyNum / 100) / 10} Gbps` : `${phyNum} Mbps`} PHY`;
          }
        }
        title = `${srcName} -> ${dstName} (Coax link${phyStr})`;
      } else {
        title = `${srcName} -> ${dstName} (${portInfo}${speedStr})`;
      }
      const edgeId = `edge-${edge.src.replace(/:/g, '_')}-${edge.dst.replace(/:/g, '_')}`;
      const hoverId = `edge-hover-${edge.src.replace(/:/g, '_')}-${edge.dst.replace(/:/g, '_')}`;
      const edgeClass = `edge ${escapeHtml(edge.kind)}${speedClass}${isCoax ? ' coax' : ''}${edge.attrs?.path_down ? ' path-down' : ''}`;
      
      return `
        <line class="edge-hover" id="${escapeHtml(hoverId)}" x1="${src.x}" y1="${src.y}" x2="${dst.x}" y2="${dst.y}" stroke="rgba(0,0,0,0.01)" stroke-width="15" style="cursor: pointer; pointer-events: stroke;"><title>${escapeHtml(title)}</title></line>
        <line class="${edgeClass}" id="${escapeHtml(edgeId)}" x1="${src.x}" y1="${src.y}" x2="${dst.x}" y2="${dst.y}"><title>${escapeHtml(title)}</title></line>
      `;
    }).join('');

    const customIcons = this._config.custom_icons || {};

    nodesG.innerHTML = Object.entries(this._nodes).map(([id, node]) => {
      const isMC = node.kind === 'endpoint' && isMediaConverter(node);
      const radius = node.kind === 'device' ? 14 : (isMC ? 10 : 6);
      const name = node.attrs?.name || id.split(':').pop();
      const ip = node.attrs?.ip ? ` (${node.attrs.ip})` : '';
      const entity = node.attrs?.entity_id ? this._hass.states[node.attrs.entity_id] : null;
      const currentState = node.attrs?.state || 'up';
      const isDown = currentState === 'down';
      const isAsleep = currentState === 'asleep';
      const isAway = currentState === 'away';
      
      const stateClass = isDown ? 'down' : (isAsleep ? 'asleep' : (isAway ? 'away' : ''));
      const stateSuffix = isDown ? ' (DOWN)' : (isAsleep ? ' (ASLEEP)' : (isAway ? ' (AWAY)' : ''));
      
      const friendlyName = entity?.attributes?.friendly_name;
      const isMac = /^([0-9A-Fa-f]{2}[:-]){5}([0-9A-Fa-f]{2})$/.test(name);
      const isIp = /^\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3}$/.test(name);
      let displayName = name;
      if (node.kind !== 'device' && (!displayName || isMac || isIp || displayName === '10' || displayName === '192')) {
        if (friendlyName && !/^([0-9A-Fa-f]{2}[:-]){5}([0-9A-Fa-f]{2})$/.test(friendlyName) && friendlyName !== node.attrs?.entity_id) {
          displayName = friendlyName;
        }
      }
      if (displayName && displayName.endsWith(' Restart')) {
        displayName = displayName.substring(0, displayName.length - 8);
      }
      
      const pathNote = node.attrs?.path_note;
      const cutOff = this._isPathCut(node);
      const noteText = pathNote ? ` \u00b7 ${pathNote}` : '';
      const hoverText = isMC
        ? `${displayName}${ip} \u00b7 Media converter${isDown && !String(pathNote || '').startsWith('offline') ? ' \u00b7 offline' : ''}${noteText}`
        : `${displayName}${ip}${stateSuffix}${noteText}`;
      
      let icon = 'mdi:desktop-tower'; let specificKind = node.kind;
      let clientCountStr = '';
      
      if (isMC) {
        icon = 'mdi:transit-connection-variant';
        specificKind = 'media_converter';
      } else if (node.kind === 'device') {
        const isGateway = isGatewayNode(node, id);
        if (isGateway) { icon = 'mdi:shield-key'; specificKind = 'gateway'; }
        else if ((node.attrs && node.attrs.is_ap) || name.startsWith('AP') || name.toLowerCase().startsWith('ap ') || name.toLowerCase().startsWith('ap-') || name.toLowerCase() === 'ap') {
          icon = 'mdi:access-point';
          specificKind = 'ap';
          const clientCount = this._edges.filter(e => e.dst === id && this._nodes[e.src]?.kind === 'endpoint' && !isMediaConverter(this._nodes[e.src])).length;
          clientCountStr = ` (${clientCount})`;
        }
        else {
          icon = 'mdi:router-network';
          specificKind = 'switch';
          const wiredCount = this._edges.filter(e => e.dst === id && this._nodes[e.src]?.kind === 'endpoint' && !isMediaConverter(this._nodes[e.src])).length;
          if (wiredCount > 0) clientCountStr = ` (${wiredCount})`;
        }
      } else if (node.kind === 'endpoint') icon = 'mdi:lan-connect';

      if (customIcons[name]) icon = customIcons[name];
      else if (isMC) { if (customIcons.media_converter) icon = customIcons.media_converter; }
      else if (customIcons[node.kind]) icon = customIcons[node.kind];
      else if (customIcons[specificKind]) icon = customIcons[specificKind];

      const showEndpointLabels = this._config.show_endpoint_labels || 'auto';
      let showText = false;
      if (node.kind === 'device' || isMC) {
        showText = true;
      } else if (node.kind === 'endpoint') {
        if (showEndpointLabels === 'always') {
          showText = true;
        } else if (showEndpointLabels === 'never') {
          showText = false;
        } else {
          const endpointNodesCount = Object.values(this._nodes).filter(n => n.kind === 'endpoint' && !isMediaConverter(n)).length;
          showText = endpointNodesCount <= 40;
        }
      }
      const isImage = icon.startsWith('http') || icon.startsWith('/local');
      const unlinkedClass = (showUnlinked && !node.attrs?.device_id) ? 'unlinked' : '';

      const nodeKey = `node-${id.replace(/:/g, '_')}`;
      if (node.kind === 'device' || isMC) {
        return `
          <g class="node ${specificKind} ${stateClass} ${unlinkedClass}${cutOff ? ' path-cut' : ''}" id="${escapeHtml(nodeKey)}" transform="translate(${node.x},${node.y})" data-id="${escapeHtml(id)}">
            <title>${escapeHtml(hoverText)}${escapeHtml(clientCountStr)}</title>
            <circle r="${radius}"></circle>
            <foreignObject x="-${radius * 0.8}" y="-${radius * 0.8}" width="${radius * 1.6}" height="${radius * 1.6}">
              ${isImage ? 
                `<img src="${escapeHtml(encodeURI(icon))}" style="width: 100%; height: 100%; border-radius: 50%;" />` :
                `<ha-icon icon="${escapeHtml(icon)}" style="--mdc-icon-size: ${radius * 1.6}px; display: flex; align-items: center; justify-content: center;"></ha-icon>`
              }
            </foreignObject>
            ${showText ? this._nodeLabelSvg(node, displayName, clientCountStr, radius) : ''}
          </g>
        `;
      } else {
        return `
          <g class="node endpoint ${stateClass} ${unlinkedClass}${cutOff ? ' path-cut' : ''}" id="${escapeHtml(nodeKey)}" transform="translate(${node.x},${node.y})" data-id="${escapeHtml(id)}">
            <title>${escapeHtml(hoverText)}</title>
            <circle r="${radius}"></circle>
            ${showText ? this._labelSvg([displayName], radius, node.labelSide) : ''}
          </g>
        `;
      }
    }).join('');
    
    // Populate DOM element cache
    this._domCache = { nodes: {}, edges: {} };
    
    Object.keys(this._nodes).forEach(id => {
      const nodeKey = `node-${id.replace(/:/g, '_')}`;
      const nodeEl = this.shadowRoot.getElementById(nodeKey);
      if (nodeEl) {
        this._domCache.nodes[id] = nodeEl;
      }
    });
    
    this._edges.forEach(edge => {
      if (!edge.src || !edge.dst) return;
      const edgeKey = `edge-${edge.src.replace(/:/g, '_')}-${edge.dst.replace(/:/g, '_')}`;
      const hoverKey = `edge-hover-${edge.src.replace(/:/g, '_')}-${edge.dst.replace(/:/g, '_')}`;
      
      const lineEl = this.shadowRoot.getElementById(edgeKey);
      const hoverLineEl = this.shadowRoot.getElementById(hoverKey);
      
      if (lineEl) this._domCache.edges[edgeKey] = lineEl;
      if (hoverLineEl) this._domCache.edges[hoverKey] = hoverLineEl;
    });
  }

  getCardSize() { return 12; }
}

// --- GUI Editor Class ---
class SnmpNetworkManagerCardEditor extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._config = null;
    this._hass = null;
    
    this.shadowRoot.innerHTML = `
      <style>
        .option { margin-bottom: 24px; }
        label { display: block; font-weight: bold; margin-bottom: 8px; color: var(--primary-text-color); }
        input, select { width: 100%; padding: 10px; border-radius: 4px; border: 1px solid var(--divider-color); background: var(--card-background-color); color: var(--primary-text-color); box-sizing: border-box; }
        .help { font-size: 0.85rem; color: var(--secondary-text-color); margin-top: 6px; }
        .layout-list { margin-top: 12px; }
        .layout-item { display: flex; justify-content: space-between; align-items: center; padding: 6px 0; border-bottom: 1px solid var(--divider-color); }
        .layout-item button { background: var(--error-color); color: white; border: none; padding: 4px 8px; border-radius: 4px; cursor: pointer; }
        .row { display: flex; gap: 12px; flex-wrap: wrap; }
        .row div { flex: 1; min-width: 120px; }
        .toggle-row { display: flex; align-items: center; justify-content: space-between; }
        .toggle-row input { width: auto; }
        .color-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(150px, 1fr)); gap: 16px; margin-top: 12px; }
        .color-picker { display: flex; align-items: center; gap: 10px; }
        .color-picker input[type="color"] { width: 40px; height: 40px; padding: 0; border: none; border-radius: 4px; cursor: pointer; }
        .btn-reset { background: var(--secondary-background-color); color: var(--primary-text-color); border: 1px solid var(--divider-color); padding: 6px 12px; border-radius: 4px; cursor: pointer; font-size: 0.85rem; }
      </style>
      
      <details open style="margin-bottom: 16px; border: 1px solid var(--divider-color); border-radius: 6px; padding: 12px; background: rgba(255,255,255,0.01);">
        <summary style="font-weight: bold; font-size: 1.05rem; cursor: pointer; user-select: none; margin-bottom: 8px; color: var(--primary-color);">General Settings</summary>
        
        <div class="option">
          <label>Default Layout Mode</label>
          <select id="layout_mode"></select>
          <div class="help">Select the default layout to use when the card loads.</div>
        </div>

        <div class="option toggle-row" style="margin-top: 12px;">
          <label>Fill Available Space</label>
          <input type="checkbox" id="fill">
        </div>

        <div class="option toggle-row" style="margin-top: 12px;">
          <label>Show Unlinked Indicator</label>
          <input type="checkbox" id="show_unlinked_indicator">
        </div>

        <div class="option" id="dimensions-row" style="margin-top: 12px;">
          <label>Dimensions</label>
          <div class="row">
            <div>
              <label style="font-size: 0.85rem;">Width</label>
              <input type="number" id="card_width">
            </div>
            <div>
              <label style="font-size: 0.85rem;">Height</label>
              <input type="number" id="card_height">
            </div>
          </div>
        </div>
      </details>

      <details open style="margin-bottom: 16px; border: 1px solid var(--divider-color); border-radius: 6px; padding: 12px; background: rgba(255,255,255,0.01);">
        <summary style="font-weight: bold; font-size: 1.05rem; cursor: pointer; user-select: none; margin-bottom: 8px; color: var(--primary-color);">Label Settings</summary>
        
        <div class="option">
          <label>Show Endpoint Labels</label>
          <select id="show_endpoint_labels">
            <option value="auto">Auto (Hide if > 40 endpoints)</option>
            <option value="always">Always Show</option>
            <option value="never">Never Show</option>
          </select>
          <div class="help">Configure when client/endpoint labels are displayed on the map.</div>
        </div>
      </details>

      <details open style="margin-bottom: 16px; border: 1px solid var(--divider-color); border-radius: 6px; padding: 12px; background: rgba(255,255,255,0.01);">
        <summary style="font-weight: bold; font-size: 1.05rem; cursor: pointer; user-select: none; margin-bottom: 8px; color: var(--primary-color);">State & Theme Colors</summary>
        
        <div class="option">
          <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 12px;">
            <span style="font-size: 0.85rem; color: var(--secondary-text-color);">Set custom node and status colors.</span>
            <button id="btn-reset-colors" class="btn-reset">Reset to Default</button>
          </div>
          
          <div style="font-weight: bold; font-size: 0.8rem; color: var(--secondary-text-color); margin-bottom: 6px; border-bottom: 1px solid var(--divider-color); padding-bottom: 2px;">Network Infrastructure</div>
          <div class="color-grid" style="margin-bottom: 16px;">
            <div class="color-picker">
              <input type="color" id="gateway_color">
              <label>Gateway</label>
            </div>
            <div class="color-picker">
              <input type="color" id="switch_color">
              <label>Switch</label>
            </div>
            <div class="color-picker">
              <input type="color" id="ap_color">
              <label>AP</label>
            </div>
          </div>
          
          <div style="font-weight: bold; font-size: 0.8rem; color: var(--secondary-text-color); margin-bottom: 6px; border-bottom: 1px solid var(--divider-color); padding-bottom: 2px;">Client Nodes</div>
          <div class="color-grid" style="margin-bottom: 16px;">
            <div class="color-picker">
              <input type="color" id="endpoint_color">
              <label>Endpoint</label>
            </div>
          </div>
          
          <div style="font-weight: bold; font-size: 0.8rem; color: var(--secondary-text-color); margin-bottom: 6px; border-bottom: 1px solid var(--divider-color); padding-bottom: 2px;">Connection States</div>
          <div class="color-grid">
            <div class="color-picker">
              <input type="color" id="asleep_color">
              <label>Asleep State</label>
            </div>
            <div class="color-picker">
              <input type="color" id="away_color">
              <label>Away State</label>
            </div>
            <div class="color-picker">
              <input type="color" id="down_color">
              <label>Down State</label>
            </div>
          </div>
        </div>
      </details>

      <details open style="margin-bottom: 16px; border: 1px solid var(--divider-color); border-radius: 6px; padding: 12px; background: rgba(255,255,255,0.01);">
        <summary style="font-weight: bold; font-size: 1.05rem; cursor: pointer; user-select: none; margin-bottom: 8px; color: var(--primary-color);">Custom Device Icons</summary>
        
        <div class="option">
          <div class="row" style="margin-top: 12px;">
            <select id="icon_key_select" style="flex: 1;"></select>
            <input type="text" id="icon_key_input" placeholder="Enter Device Name" style="display: none; flex: 1;">
            <input type="text" id="icon_value" list="icon-datalist" placeholder="mdi:icon or /local/image.png" style="flex: 1;">
            <button id="btn-add-icon" style="padding: 10px;">Add</button>
          </div>
          <div id="icon-list" style="margin-top: 12px;"></div>
        </div>
      </details>
      
      <datalist id="icon-datalist">
        <option value="mdi:desktop-tower">
        <option value="mdi:access-point">
        <option value="mdi:router-network">
        <option value="mdi:lan-connect">
        <option value="mdi:shield-key">
        <option value="mdi:cellphone">
        <option value="mdi:tablet">
        <option value="mdi:printer">
        <option value="mdi:television">
        <option value="mdi:camera">
        <option value="mdi:server">
        <option value="mdi:nas">
        <option value="mdi:motion-sensor">
        <option value="mdi:lightbulb">
        <option value="mdi:power-plug">
      </datalist>
    `;
    
    this._setupEvents();
  }

  setConfig(config) {
    this._config = config;
    this._render();
  }

  set hass(hass) {
    this._hass = hass;
  }

  _setupEvents() {
    const root = this.shadowRoot;
    
    root.getElementById('layout_mode').addEventListener('change', (e) => this._valueChanged('layout_mode', e.target.value));
    
    const fillCheckbox = root.getElementById('fill');
    const dimensionsRow = root.getElementById('dimensions-row');
    
    fillCheckbox.addEventListener('change', (e) => {
      this._valueChanged('fill', e.target.checked);
      dimensionsRow.style.display = e.target.checked ? 'none' : 'block';
    });
    
    root.getElementById('card_width').addEventListener('change', (e) => this._valueChanged('width', parseInt(e.target.value)));
    root.getElementById('card_height').addEventListener('change', (e) => this._valueChanged('height', parseInt(e.target.value)));
    
    root.getElementById('gateway_color').addEventListener('change', (e) => this._valueChanged('gateway_color', e.target.value));
    root.getElementById('switch_color').addEventListener('change', (e) => this._valueChanged('switch_color', e.target.value));
    root.getElementById('ap_color').addEventListener('change', (e) => this._valueChanged('ap_color', e.target.value));
    root.getElementById('endpoint_color').addEventListener('change', (e) => this._valueChanged('endpoint_color', e.target.value));
    root.getElementById('down_color').addEventListener('change', (e) => this._valueChanged('down_color', e.target.value));
    root.getElementById('asleep_color').addEventListener('change', (e) => this._valueChanged('asleep_color', e.target.value));
    root.getElementById('away_color').addEventListener('change', (e) => this._valueChanged('away_color', e.target.value));
    root.getElementById('show_endpoint_labels').addEventListener('change', (e) => this._valueChanged('show_endpoint_labels', e.target.value));
    root.getElementById('show_unlinked_indicator').addEventListener('change', (e) => this._valueChanged('show_unlinked_indicator', e.target.checked));

    root.getElementById('btn-reset-colors').addEventListener('click', () => {
      const newConfig = { ...this._config };
      delete newConfig.gateway_color;
      delete newConfig.switch_color;
      delete newConfig.ap_color;
      delete newConfig.endpoint_color;
      delete newConfig.down_color;
      delete newConfig.asleep_color;
      delete newConfig.away_color;
      this.dispatchEvent(new CustomEvent('config-changed', { detail: { config: newConfig }, bubbles: true, composed: true }));
    });
    
    const keySelect = root.getElementById('icon_key_select');
    const keyInput = root.getElementById('icon_key_input');
    
    keySelect.addEventListener('change', (e) => {
      keyInput.style.display = e.target.value === 'custom' ? 'block' : 'none';
    });

    root.getElementById('btn-add-icon').addEventListener('click', () => {
      let key = keySelect.value;
      if (key === 'custom') key = keyInput.value;
      const val = root.getElementById('icon_value').value;
      if (key && val) {
        const customIcons = { ...this._config.custom_icons || {} };
        customIcons[key] = val;
        this._valueChanged('custom_icons', customIcons);
      }
    });
  }

  _render() {
    if (!this._config) return;

    const root = this.shadowRoot;
    const fill = this._config.fill !== false;

    const layoutSelect = root.getElementById('layout_mode');
    layoutSelect.innerHTML = `
      <option value="clustered" ${this._config.layout_mode === 'clustered' ? 'selected' : ''}>Clustered</option>
      <option value="concentric" ${this._config.layout_mode === 'concentric' ? 'selected' : ''}>Concentric</option>
      <option value="force" ${this._config.layout_mode === 'force' ? 'selected' : ''}>Force</option>
      <option value="grid" ${this._config.layout_mode === 'grid' ? 'selected' : ''}>Grid</option>
      ${Object.keys(this._config.layouts || {}).map(m => `
        <option value="${escapeHtml(m)}" ${this._config.layout_mode === m ? 'selected' : ''}>${escapeHtml(m)}</option>
      `).join('')}
    `;

    root.getElementById('fill').checked = fill;
    root.getElementById('dimensions-row').style.display = fill ? 'none' : 'block';
    root.getElementById('card_width').value = this._config.width || 1000;
    root.getElementById('card_height').value = this._config.height || 600;

    root.getElementById('gateway_color').value = this._config.gateway_color || '#d500f9';
    root.getElementById('switch_color').value = this._config.switch_color || '#00e5ff';
    root.getElementById('ap_color').value = this._config.ap_color || '#00e5ff';
    root.getElementById('endpoint_color').value = this._config.endpoint_color || '#00e676';
    root.getElementById('down_color').value = this._config.down_color || '#ff0000';
    root.getElementById('asleep_color').value = this._config.asleep_color || '#ffb300';
    root.getElementById('away_color').value = this._config.away_color || '#b388ff';
    root.getElementById('show_endpoint_labels').value = this._config.show_endpoint_labels || 'auto';
    root.getElementById('show_unlinked_indicator').checked = this._config.show_unlinked_indicator !== false;

    const keySelect = root.getElementById('icon_key_select');
    keySelect.innerHTML = `
      <option value="">-- Select Type --</option>
      <option value="gateway">gateway</option>
      <option value="switch">switch</option>
      <option value="ap">ap</option>
      <option value="endpoint">endpoint</option>
      <option value="custom">-- Custom Name --</option>
    `;

    const iconList = root.getElementById('icon-list');
    iconList.innerHTML = Object.entries(this._config.custom_icons || {}).map(([key, val]) => `
      <div class="layout-item">
        <span><b>${escapeHtml(key)}</b>: ${escapeHtml(val)}</span>
        <button data-key="${escapeHtml(key)}" class="btn-delete-icon">Delete</button>
      </div>
    `).join('') || 'No custom icons set.';

    root.querySelectorAll('.btn-delete-icon').forEach(btn => {
      btn.addEventListener('click', (e) => {
        const key = e.target.dataset.key;
        const customIcons = { ...this._config.custom_icons };
        delete customIcons[key];
        this._valueChanged('custom_icons', customIcons);
      });
    });
  }

  _valueChanged(key, value) {
    const newConfig = { ...this._config };
    newConfig[key] = value;
    this.dispatchEvent(new CustomEvent('config-changed', { detail: { config: newConfig }, bubbles: true, composed: true }));
  }
}

if (!customElements.get("snmp-network-manager-card-editor")) {
  customElements.define("snmp-network-manager-card-editor", SnmpNetworkManagerCardEditor);
}

if (!customElements.get("snmp-network-manager-card")) { customElements.define("snmp-network-manager-card", SnmpNetworkManagerCard); }

window.customCards = window.customCards || [];
const existingCard = window.customCards.find(c => c.type === "snmp-network-manager-card");
if (!existingCard) {
  window.customCards.push({
    type: "snmp-network-manager-card",
    name: "SNMP Network Manager Card",
    description: "A card to visualize network topology.",
    preview: true,
  });
}
