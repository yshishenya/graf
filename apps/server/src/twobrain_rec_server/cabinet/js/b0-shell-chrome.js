  const setRailPinned = (shell, toggle, pinned) => {
    const tr = (key, fallback, vars) => (globalThis.window?.grafT ? globalThis.window.grafT(key, vars || null, fallback) : (vars ? fallback.replace(/\{(\w+)\}/g, (_, k) => String(vars[k] ?? "")) : fallback));
    shell.classList.toggle("is-rail-pinned", pinned);
    toggle.setAttribute("aria-expanded", pinned ? "true" : "false");
    const label = shell.dataset.activeNav === "settings"
      ? (pinned ? tr("chrome.hide_settings_nav", "Скрыть разделы настроек") : tr("chrome.show_settings_nav", "Показать разделы настроек"))
      : (pinned ? tr("chrome.hide_sidebar", "Скрыть боковую панель") : tr("chrome.show_sidebar", "Показать боковую панель"));
    toggle.setAttribute("aria-label", label);
    toggle.removeAttribute?.("title");
    shell.setAttribute("data-rail-tooltip", label);
    shell.querySelectorAll?.(".cabinet-sidebar-nav__item, .sidebar-download, .sidebar-app-update")?.forEach((el) => {
      if (pinned) {
        if (el.hasAttribute?.("title")) {
          el.dataset.collapsedTitle = el.getAttribute("title") || "";
          el.removeAttribute?.("title");
        }
      } else if (!el.hasAttribute?.("title") && el.dataset?.collapsedTitle) {
        el.setAttribute("title", el.dataset.collapsedTitle);
      }
    });
  };

  const initCabinetRail = () => {
    document.querySelectorAll("[data-cabinet-shell]").forEach((shell) => {
      const sidebar = shell.querySelector("[data-cabinet-navigation]");
      const toggle = shell.querySelector("[data-cabinet-rail-toggle]");
      if (!sidebar || !toggle || shell.dataset.railReady === "true") return;
      shell.dataset.railReady = "true";
      const settingsRail = shell.dataset.activeNav === "settings";
      const expandedMedia = window.matchMedia(
        settingsRail ? "(min-width: 768px)" : shell.classList.contains("desktop-embedded") ? "(min-width: 900px)" : "(min-width: 981px)"
      );
      const narrowMedia = window.matchMedia("(max-width: 640px)");
      const railKey = shell.dataset.activeNav === "settings" ? "graf-settings-rail" : "graf-cabinet-rail";
      let storedRailState = null;
      try { storedRailState = sessionStorage.getItem(railKey); } catch (_) { /* Use the responsive default without storage. */ }
      let manuallySet = ["expanded", "collapsed"].includes(storedRailState);
      let preferredPinned = manuallySet
        ? storedRailState === "expanded"
        : shell.classList.contains("is-rail-pinned") || expandedMedia.matches;
      const syncViewport = () => {
        if (settingsRail && expandedMedia.matches) {
          setRailPinned(shell, toggle, true);
          return;
        }
        if (!manuallySet) preferredPinned = expandedMedia.matches;
        setRailPinned(shell, toggle, preferredPinned && !(narrowMedia.matches && shell.querySelector("main")?.contains(document.activeElement)));
      };
      const setManualRailState = (pinned) => {
        manuallySet = true;
        preferredPinned = pinned;
        try { sessionStorage.setItem(railKey, pinned ? "expanded" : "collapsed"); } catch (_) { /* The rail remains usable without storage. */ }
        setRailPinned(shell, toggle, pinned);
      };
      setRailPinned(shell, toggle, (settingsRail && expandedMedia.matches || preferredPinned) && !(narrowMedia.matches && shell.querySelector("main")?.contains(document.activeElement)));
      expandedMedia.addEventListener("change", syncViewport);
      narrowMedia.addEventListener("change", syncViewport);
      shell.addEventListener("focusin", (event) => {
        if (narrowMedia.matches && shell.querySelector("main")?.contains(event.target)) setRailPinned(shell, toggle, false);
      });
      toggle.addEventListener("click", () => {
        setManualRailState(!shell.classList.contains("is-rail-pinned"));
        toggle.focus({ preventScroll: true });
      });
      document.addEventListener("keydown", (event) => {
        // Escape belongs to whatever was open first: dialogs, menus, panels,
        // disclosures and text editing must be able to close without folding the rail.
        const escapeBelongsToAnotherControl = event.defaultPrevented
          || event.isComposing
          || Boolean(document.querySelector([
            "dialog[open]",
            "[data-profile-menu]:not([hidden])",
            "[data-notification-panel]:not([hidden])",
            "[data-filter-disclosure][open]",
            "[data-sort-disclosure][open]",
            "details.summary-format-info[open]",
            "[role='menu']:not([hidden])",
          ].join(", ")))
          || (typeof Element !== "undefined" && event.target instanceof Element
            && Boolean(event.target.closest("input, textarea, select, [contenteditable='true'], [contenteditable='']")));
        if (event.key === "Escape" && !escapeBelongsToAnotherControl && !(settingsRail && expandedMedia.matches)) {
          const focusWasInSidebar = settingsRail && sidebar.contains(document.activeElement);
          setManualRailState(false);
          if (focusWasInSidebar) toggle.focus({ preventScroll: true });
        }
      });
    });
  };

  let cabinetTooltipsReady = false;
  const positionCabinetTooltip = (body) => {
    const trigger = body.closest(".cabinet-tooltip")?.querySelector(".cabinet-tooltip__trigger");
    if (!trigger) return;
    const anchor = trigger.getBoundingClientRect();
    const scale = body.offsetWidth ? body.getBoundingClientRect().width / body.offsetWidth : 1;
    body.style.setProperty("--tooltip-viewport-width", `${window.innerWidth / scale}px`);
    body.style.setProperty("--tooltip-viewport-height", `${window.innerHeight / scale}px`);
    const rect = body.getBoundingClientRect();
    const left = Math.max(8, Math.min(anchor.left, window.innerWidth - rect.width - 8));
    const below = anchor.bottom + 8;
    const top = Math.max(8, Math.min(
      below + rect.height <= window.innerHeight - 8 ? below : anchor.top - rect.height - 8,
      window.innerHeight - rect.height - 8,
    ));
    body.style.setProperty("--tooltip-left", `${left / scale}px`);
    body.style.setProperty("--tooltip-top", `${top / scale}px`);
    body.style.setProperty("--tooltip-bottom", "auto");
  };

  const initCabinetTooltips = () => {
    if (cabinetTooltipsReady) return;
    cabinetTooltipsReady = true;
    const show = (root) => {
      const body = root.querySelector(".cabinet-tooltip__body");
      if (!body || typeof body.showPopover !== "function") return;
      if (!body.matches(":popover-open")) body.showPopover();
      positionCabinetTooltip(body);
    };
    // Delegation also covers HTMX replacements without retaining old controls.
    ["pointerover", "focusin"].forEach((name) => document.addEventListener(name, (event) => {
      const root = event.target.closest?.(".cabinet-tooltip");
      if (root && !root.contains(event.relatedTarget)) show(root);
    }));
    ["pointerout", "focusout"].forEach((name) => document.addEventListener(name, (event) => {
      const root = event.target.closest?.(".cabinet-tooltip");
      if (!root || root.contains(event.relatedTarget)) return;
      // Allow the pointer to cross the small gap into the tooltip itself.
      window.setTimeout(() => {
        if (root.matches(":hover") || root.contains(document.activeElement)) return;
        root.querySelector(".cabinet-tooltip__body:popover-open")?.hidePopover();
      }, 150);
    }));
    document.addEventListener("click", (event) => {
      const trigger = event.target.closest?.(".cabinet-tooltip__trigger");
      if (!trigger || typeof trigger.popoverTargetElement?.showPopover !== "function") return;
      event.preventDefault();
      show(trigger.closest(".cabinet-tooltip"));
    });
    const reposition = () => document.querySelectorAll(".cabinet-tooltip__body:popover-open").forEach(positionCabinetTooltip);
    window.addEventListener("resize", reposition);
    document.addEventListener("scroll", reposition, true);
  };

  const initCabinetProfileMenus = () => {
    document.querySelectorAll("[data-profile-menu-root]").forEach((root) => {
      const trigger = root.querySelector("[data-profile-menu-trigger]");
      const menu = root.querySelector("[data-profile-menu]");
      if (!trigger || !menu || root.getAttribute("data-profile-menu-ready") === "true") return;
      root.setAttribute("data-profile-menu-ready", "true");
      const originalParent = root.parentElement;
      const mobileNav = root.closest("[data-cabinet-shell]")?.querySelector(".cabinet-mobile-nav");
      const mobileMedia = window.matchMedia("(max-width: 980px)");
      const syncProfileLocation = () => {
        if (!mobileNav) return;
        const target = mobileMedia.matches ? mobileNav : originalParent;
        if (root.parentElement !== target) target.append(root);
      };
      syncProfileLocation();
      if (mobileNav) mobileMedia.addEventListener("change", syncProfileLocation);
      const supportsPopover = typeof menu.showPopover === "function";
      const popoverOpen = () => supportsPopover && menu.matches(":popover-open");
      const positionMenu = () => {
        const rect = trigger.getBoundingClientRect();
        const scale = trigger.offsetWidth ? rect.width / trigger.offsetWidth : 1;
        menu.style.setProperty("--profile-menu-bottom", `${Math.max(8, window.innerHeight - rect.top + 8) / scale}px`);
        menu.style.setProperty("--profile-menu-viewport-width", `${window.innerWidth / scale}px`);
        menu.style.setProperty("--profile-menu-viewport-height", `${window.innerHeight / scale}px`);
      };
      const disclosures = Array.from(menu.querySelectorAll(".sidebar-profile-menu__disclosure"));
      const disclosurePanelOpen = panel => typeof panel?.showPopover === "function" && panel.matches(":popover-open");
      const syncDisclosurePosition = (details) => {
        const submenu = details.querySelector("[data-profile-menu-submenu]");
        if (!(submenu instanceof HTMLElement)) return;
        const hidePanel = () => {
          if (disclosurePanelOpen(submenu)) submenu.hidePopover();
          submenu.removeAttribute("popover");
        };
        if (!details.open || menu.hidden) {
          hidePanel();
          details.classList.remove("is-inline");
          return;
        }
        window.requestAnimationFrame(() => {
          if (!details.open || !details.isConnected || menu.hidden) return;
          const inline = () => { hidePanel(); details.classList.toggle("is-inline", true); };
          if (mobileNav?.contains(root) || typeof submenu.showPopover !== "function") {
            inline();
            return;
          }
          details.classList.remove("is-inline");
          // A nested top-layer panel escapes the scrollable parent's clipping.
          submenu.popover = "manual";
          if (!disclosurePanelOpen(submenu)) submenu.showPopover();
          const anchor = details.querySelector("summary").getBoundingClientRect();
          const rect = submenu.getBoundingClientRect();
          const bounds = menu.getBoundingClientRect();
          const viewportWidth = document.documentElement.clientWidth || window.innerWidth;
          const opensLeft = bounds.right + 8 + rect.width > viewportWidth - 8;
          const left = opensLeft ? bounds.left - rect.width - 8 : bounds.right + 8;
          if (left < 8) { inline(); return; }
          if (anchor.bottom <= bounds.top || anchor.top >= bounds.bottom) {
            details.open = false;
            hidePanel();
            return;
          }
          const scale = submenu.offsetWidth ? rect.width / submenu.offsetWidth : 1;
          const top = Math.max(8, Math.min(anchor.top - 4, window.innerHeight - rect.height - 8));
          submenu.style.setProperty("--profile-submenu-left", `${left / scale}px`);
          submenu.style.setProperty("--profile-submenu-top", `${top / scale}px`);
          // A fixed hit area crosses the gap without being clipped by either scroll container.
          submenu.style.setProperty("--profile-submenu-bridge-left", `${(opensLeft ? bounds.left - 9 : bounds.right - 1) / scale}px`);
          submenu.style.setProperty("--profile-submenu-bridge-width", `${10 / scale}px`);
          submenu.style.setProperty("--profile-submenu-bridge-height", `${rect.height / scale}px`);
        });
      };
      menu.addEventListener("scroll", () => disclosures.forEach((details) => {
        if (disclosurePanelOpen(details.querySelector("[data-profile-menu-submenu]"))) syncDisclosurePosition(details);
      }));
      let hoveredDisclosure = null;
      let disclosureCloseTimer;
      const closeDisclosures = (except = null) => {
        disclosures.forEach((details) => { if (details !== except) details.open = false; });
      };
      menu.addEventListener("pointerover", (event) => {
        if (event.pointerType !== "mouse" || !(event.target instanceof Element)) return;
        window.clearTimeout(disclosureCloseTimer);
        if (event.target === menu) return; // Padding connects the row to its submenu.
        hoveredDisclosure = event.target.closest(".sidebar-profile-menu__disclosure");
        closeDisclosures(hoveredDisclosure);
        if (hoveredDisclosure) hoveredDisclosure.open = true;
      });
      menu.addEventListener("pointerleave", (event) => {
        if (event.pointerType !== "mouse") return;
        if (event.relatedTarget instanceof Node && menu.contains(event.relatedTarget)) {
          window.clearTimeout(disclosureCloseTimer);
          return;
        }
        hoveredDisclosure = null;
        // Let the pointer cross the gap into the child panel without closing it.
        disclosureCloseTimer = window.setTimeout(() => {
          if (menu.matches(":hover") || menu.querySelector(":focus-visible")) return;
          closeDisclosures();
        }, 150);
      });
      menu.addEventListener("focusin", (event) => {
        closeDisclosures(event.target.closest(".sidebar-profile-menu__disclosure"));
      });
      disclosures.forEach((details) => {
        details.querySelector("summary")?.addEventListener("click", (event) => {
          // Hover already opened it. Keep native click activation for keyboard/touch.
          if (event.detail > 0 && hoveredDisclosure === details) event.preventDefault();
        });
        details.addEventListener("toggle", () => {
          if (details.open) closeDisclosures(details);
          syncDisclosurePosition(details);
        });
        const submenu = details.querySelector("[data-profile-menu-submenu]");
        if (submenu && typeof ResizeObserver === "function") {
          new ResizeObserver(() => {
            if (details.open && disclosurePanelOpen(submenu)) syncDisclosurePosition(details);
          }).observe(submenu);
        }
      });
      const setOpen = (open, restoreFocus = false) => {
        if (open) {
          positionMenu();
          menu.hidden = false;
          if (supportsPopover && !popoverOpen()) menu.showPopover();
        } else {
          if (popoverOpen()) menu.hidePopover();
          menu.hidden = true;
        }
        trigger.setAttribute("aria-expanded", open ? "true" : "false");
        if (!open) {
          window.clearTimeout(disclosureCloseTimer);
          hoveredDisclosure = null;
          disclosures.forEach((details) => { details.open = false; syncDisclosurePosition(details); });
        }
        if (!open && restoreFocus) trigger.focus({ preventScroll: true });
      };
      trigger.addEventListener("click", () => setOpen(menu.hidden || (supportsPopover && !popoverOpen())));
      window.addEventListener("resize", () => {
        if (!menu.hidden) {
          positionMenu();
          disclosures.forEach(syncDisclosurePosition);
        }
      });
      document.addEventListener("keydown", (event) => {
        if (event.key !== "Escape" || event.defaultPrevented || menu.hidden) return;
        if (document.querySelector("dialog[open]")) return;
        const openSubmenu = Array.from(disclosures).find((details) => details.open);
        if (openSubmenu && event.target instanceof Element && openSubmenu.contains(event.target)) {
          event.preventDefault();
          event.stopPropagation();
          openSubmenu.open = false;
          syncDisclosurePosition(openSubmenu);
          openSubmenu.querySelector("summary")?.focus({ preventScroll: true });
          return;
        }
        event.preventDefault();
        event.stopPropagation();
        setOpen(false, true);
      });
      document.addEventListener("click", (event) => {
        if (!menu.hidden && event.target instanceof Node && !root.contains(event.target)) setOpen(false);
      });
    });
  };

