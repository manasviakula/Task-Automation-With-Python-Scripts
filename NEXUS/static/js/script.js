/**
 * NEXUS — Accessible Intelligent File Automation Assistant
 * Unified client controller for all three equal interaction modes:
 *   A. Voice Commands (SpeechRecognition + SpeechSynthesis + Live Captions)
 *   B. Text Commands (no microphone or audio required)
 *   C. Manual Buttons (keyboard-accessible step-by-step workspace)
 */

(() => {
  "use strict";

  const state = Object.assign(
    {
      has_folder: false,
      folder_token: null,
      folder_name: null,
      folder_path: null,
      has_preview: false,
      preview_token: null,
      preview_summary: null,
    },
    window.NEXUS_INITIAL_STATE || {}
  );

  // Assistant audio state (visual text captions ALWAYS remain visible!)
  let spokenAudioEnabled = true;
  let currentStatus = "READY";
  let isListening = false;
  let recognition = null;

  const SpeechRecognition =
    window.SpeechRecognition || window.webkitSpeechRecognition || null;
  const canSpeak = "speechSynthesis" in window;

  // -------------------------------------------------------------------------
  // Helpers
  // -------------------------------------------------------------------------
  const qs = (sel, root = document) => root.querySelector(sel);
  const qsa = (sel, root = document) => Array.from(root.querySelectorAll(sel));

  function escapeHtml(text) {
    const div = document.createElement("div");
    div.textContent = text == null ? "" : String(text);
    return div.innerHTML;
  }

  function showToast(message, durationMs = 4200) {
    const container = qs("#toast-container");
    if (!container) return;
    const toast = document.createElement("div");
    toast.className = "toast";
    toast.innerHTML = `
      <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="#D6B77A" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
        <circle cx="12" cy="12" r="9"></circle>
        <line x1="12" y1="8" x2="12" y2="12"></line>
        <circle cx="12" cy="16" r="0.6" fill="#D6B77A"></circle>
      </svg>
      <span>${escapeHtml(message)}</span>
    `;
    container.appendChild(toast);
    setTimeout(() => {
      toast.style.opacity = "0";
      toast.style.transform = "translateY(8px)";
      toast.style.transition = "opacity 0.25s ease, transform 0.25s ease";
      setTimeout(() => toast.remove(), 260);
    }, durationMs);
  }

  async function apiRequest(url, options = {}) {
    const response = await fetch(
      url,
      Object.assign(
        {
          headers: { "Content-Type": "application/json" },
          credentials: "same-origin",
        },
        options
      )
    );
    const contentType = response.headers.get("content-type") || "";
    const data = contentType.includes("application/json")
      ? await response.json()
      : {};
    if (!response.ok || data.ok === false) {
      const err = new Error(data.error || "Something went wrong. Please try again.");
      err.payload = data;
      err.status = response.status;
      throw err;
    }
    return data;
  }

  function setButtonLoading(btn, isLoading, loadingText) {
    if (!btn) return;
    if (isLoading) {
      btn.dataset.originalHtml = btn.innerHTML;
      btn.disabled = true;
      btn.innerHTML = `<span class="spinner" aria-hidden="true"></span><span>${escapeHtml(loadingText)}</span>`;
    } else if (btn.dataset.originalHtml) {
      btn.innerHTML = btn.dataset.originalHtml;
      delete btn.dataset.originalHtml;
      btn.disabled = false;
    }
  }

  // -------------------------------------------------------------------------
  // Unified Visual Status Manager (all 7 states)
  // READY | LISTENING | PROCESSING | AWAITING CONFIRMATION | ORGANIZING | COMPLETED | ERROR
  // -------------------------------------------------------------------------
  function setAssistantStatus(status) {
    currentStatus = status;

    const pill = qs("#assistant-status-pill");
    const pillText = qs("#assistant-status-text");
    if (pill) pill.dataset.status = status;
    if (pillText) pillText.textContent = status;

    const previewPill = qs("#preview-status-pill");
    const previewPillText = qs("#preview-status-text");
    if (previewPill) previewPill.dataset.status = status;
    if (previewPillText) previewPillText.textContent = status;

    const drawerText = qs("#drawer-status-text");
    if (drawerText) drawerText.textContent = status;

    const listening = status === "LISTENING";
    qs("#hero-mic-btn")?.classList.toggle("is-listening", listening);
    qs("#composer-mic-btn")?.classList.toggle("is-listening", listening);
    qs("#voice-fab")?.classList.toggle("is-listening", listening);
    qs("#header-voice-btn")?.classList.toggle("is-listening", listening);
    qs("#voice-panel")?.classList.toggle("is-listening", listening);

    const heroMicLabel = qs("#hero-mic-label");
    if (heroMicLabel) {
      heroMicLabel.textContent = listening ? "Listening… Tap to stop" : "Tap to Speak";
    }
    const listenLabel = qs("#voice-listen-label");
    if (listenLabel) {
      listenLabel.textContent = listening ? "Stop Listening" : "Start Listening";
    }
  }

  function updateCaption(text) {
    const live = qs("#live-caption-text");
    if (live) live.textContent = text;
    const heard = qs("#voice-heard-text");
    if (heard) heard.textContent = text;
  }

  function speakText(message) {
    const drawerReply = qs("#voice-reply-text");
    if (drawerReply) drawerReply.textContent = message;
    if (!spokenAudioEnabled || !canSpeak) return;

    try {
      window.speechSynthesis.cancel();
      const utter = new SpeechSynthesisUtterance(message);
      utter.rate = 0.98;
      utter.pitch = 1.0;
      utter.lang = "en-US";
      utter.onstart = () => qs("#voice-panel")?.classList.add("is-speaking");
      utter.onend = () => qs("#voice-panel")?.classList.remove("is-speaking");
      utter.onerror = () => qs("#voice-panel")?.classList.remove("is-speaking");
      window.speechSynthesis.speak(utter);
    } catch (_) {
      // Visual text is always present even if synthesis fails.
    }
  }

  function appendMessage(role, text, options = {}) {
    const log = qs("#conversation-log");
    const sourceLabel = options.source === "voice" ? "Voice" : options.source === "text" ? "Typed" : "Caption";

    if (role === "assistant") {
      updateCaption(`NEXUS: ${text}`);
      speakText(text);
    } else {
      updateCaption(`You (${sourceLabel}): ${text}`);
    }

    if (!log) return;

    const msg = document.createElement("div");
    msg.className = `msg ${role === "assistant" ? "msg-assistant" : "msg-user"}`;

    const meta = document.createElement("div");
    meta.className = "msg-meta";
    meta.innerHTML = `<span>${role === "assistant" ? "NEXUS" : "You"}</span><span class="msg-source-tag">${escapeHtml(sourceLabel)}</span>`;
    msg.appendChild(meta);

    const p = document.createElement("p");
    p.textContent = text;
    msg.appendChild(p);

    // Optional visual category pills inside assistant scan summary
    if (options.categories && Object.keys(options.categories).length > 0) {
      const catWrap = document.createElement("div");
      catWrap.className = "msg-categories";
      Object.entries(options.categories).forEach(([cat, count]) => {
        const pill = document.createElement("span");
        pill.className = "cat-pill";
        pill.innerHTML = `<span>${escapeHtml(cat)}</span><span class="cat-pill-count">${escapeHtml(count)}</span>`;
        catWrap.appendChild(pill);
      });
      msg.appendChild(catWrap);
    }

    // Optional accessible inline action buttons inside conversation
    if (Array.isArray(options.actions) && options.actions.length > 0) {
      const actionsRow = document.createElement("div");
      actionsRow.className = "msg-actions";
      options.actions.forEach((act) => {
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = `btn btn-sm ${act.variant === "primary" ? "btn-primary" : act.variant === "ghost" ? "btn-ghost" : "btn-secondary"}`;
        btn.textContent = act.label;
        btn.addEventListener("click", act.onClick);
        actionsRow.appendChild(btn);
      });
      msg.appendChild(actionsRow);
    }

    log.appendChild(msg);
    log.scrollTop = log.scrollHeight;
  }

  // Expose helper for completion message
  window.nexusSpeak = (msg) => speakText(msg);

  // -------------------------------------------------------------------------
  // Navigation & Audio Toggle
  // -------------------------------------------------------------------------
  function initNavAndAudio() {
    const toggle = qs("#menu-toggle");
    const list = qs("#primary-nav-list");
    if (toggle && list) {
      toggle.addEventListener("click", () => {
        const isOpen = list.classList.toggle("is-open");
        toggle.setAttribute("aria-expanded", String(isOpen));
      });
      qsa("a", list).forEach((link) =>
        link.addEventListener("click", () => {
          list.classList.remove("is-open");
          toggle.setAttribute("aria-expanded", "false");
        })
      );
      document.addEventListener("keydown", (e) => {
        if (e.key === "Escape" && list.classList.contains("is-open")) {
          list.classList.remove("is-open");
          toggle.setAttribute("aria-expanded", "false");
          toggle.focus();
        }
      });
    }

    const audioBtn = qs("#audio-toggle-btn");
    const audioLabel = qs("#audio-toggle-label");
    function syncAudioButton() {
      if (!audioBtn) return;
      audioBtn.setAttribute("aria-pressed", String(spokenAudioEnabled));
      if (audioLabel) {
        audioLabel.textContent = spokenAudioEnabled
          ? "Spoken Audio: On"
          : "Spoken Audio: Off";
      }
    }
    syncAudioButton();

    audioBtn?.addEventListener("click", () => {
      spokenAudioEnabled = !spokenAudioEnabled;
      if (!spokenAudioEnabled && canSpeak) window.speechSynthesis.cancel();
      syncAudioButton();
      showToast(
        spokenAudioEnabled
          ? "Spoken audio replies enabled (captions always remain visible)."
          : "Spoken audio muted. All responses remain visible as text."
      );
    });
  }

  // -------------------------------------------------------------------------
  // Workspace Functions (shared by Manual, Voice, and Text modes)
  // -------------------------------------------------------------------------
  function setWorkspaceFeedback(message, isError = false) {
    const box = qs("#workspace-feedback");
    const text = qs("#workspace-feedback-text");
    if (!box || !text) return;
    if (!message) {
      box.hidden = true;
      box.classList.remove("is-error");
      return;
    }
    text.textContent = message;
    box.classList.toggle("is-error", isError);
    box.hidden = false;
  }

  function refreshWorkspaceUI() {
    const folderZone = qs("#folder-zone");
    const statusLabel = qs("#folder-status-label");
    const nameEl = qs("#folder-name");
    const pathEl = qs("#folder-path");
    const scanBtn = qs("#scan-files-btn");
    const previewBtn = qs("#preview-org-btn");
    const organizeBtn = qs("#organize-files-btn");
    const step1 = qs("#step-1");
    const step2 = qs("#step-2");
    const step3 = qs("#step-3");
    const summaryWrap = qs("#inline-scan-summary");

    if (!folderZone) return;

    folderZone.classList.toggle("is-selected", Boolean(state.has_folder));
    if (statusLabel) {
      statusLabel.textContent = state.has_folder ? "Selected Workspace" : "No Folder Selected";
    }
    if (nameEl) {
      nameEl.textContent = state.has_folder
        ? state.folder_name
        : "Choose a folder on your computer";
    }
    if (pathEl) {
      pathEl.textContent = state.has_folder
        ? state.folder_path
        : "NEXUS runs locally and only accesses the folder you explicitly select.";
    }

    if (scanBtn) scanBtn.disabled = !state.has_folder;
    if (previewBtn) previewBtn.disabled = !state.has_preview;
    if (organizeBtn) organizeBtn.disabled = !state.has_folder;

    if (step1 && step2 && step3) {
      step1.className = "step-item " + (state.has_folder ? "is-done" : "is-active");
      step2.className =
        "step-item " +
        (state.has_preview ? "is-done" : state.has_folder ? "is-active" : "");
      step3.className = "step-item " + (state.has_preview ? "is-active" : "");
    }

    if (summaryWrap && state.preview_summary) {
      const s = state.preview_summary;
      qs("#scan-total").textContent = s.total_files;
      qs("#scan-supported").textContent = s.supported_files;
      qs("#scan-unknown").textContent = s.unknown_files;

      const pills = qs("#inline-category-pills");
      if (pills) {
        pills.innerHTML = "";
        Object.entries(s.category_counts || {}).forEach(([cat, count]) => {
          const pill = document.createElement("span");
          pill.className = "cat-pill";
          pill.innerHTML = `<span>${escapeHtml(cat)}</span><span class="cat-pill-count">${escapeHtml(count)}</span>`;
          pills.appendChild(pill);
        });
      }
      summaryWrap.hidden = false;
    } else if (summaryWrap) {
      summaryWrap.hidden = true;
    }
  }

  function highlightFolderZone() {
    const zone = qs("#folder-zone");
    if (!zone) return;
    zone.scrollIntoView({ behavior: "smooth", block: "center" });
    zone.classList.add("is-highlighted");
    setTimeout(() => zone.classList.remove("is-highlighted"), 2400);
  }

  function openManualFolderDialog() {
    const dialog = qs("#manual-folder-dialog");
    const errEl = qs("#manual-folder-error");
    if (!dialog) return;
    if (errEl) errEl.hidden = true;
    dialog.showModal();
    qs("#manual-folder-input")?.focus();
  }

  async function handleSelectFolder(autoScanAfterSelect = false) {
    const btn = qs("#select-folder-btn");
    setWorkspaceFeedback("");
    setAssistantStatus("PROCESSING");
    setButtonLoading(btn, true, "Opening Picker…");

    try {
      const data = await apiRequest("/api/select-folder", { method: "POST" });
      if (data.cancelled) {
        setAssistantStatus("READY");
        appendMessage("assistant", "Folder selection was cancelled. No files were accessed.");
        showToast("Folder selection cancelled.");
        return false;
      }
      state.has_folder = true;
      state.folder_token = data.folder_token;
      state.folder_name = data.folder_name;
      state.folder_path = data.folder_path;
      state.has_preview = false;
      state.preview_token = null;
      state.preview_summary = null;

      refreshWorkspaceUI();
      showToast(`Selected "${data.folder_name}"`);

      if (autoScanAfterSelect) {
        await handleScanFiles(false, true);
      } else {
        setAssistantStatus("READY");
        setWorkspaceFeedback(
          `Folder selected: "${data.folder_name}" (${data.file_count_hint} file${data.file_count_hint === 1 ? "" : "s"} detected). Click Scan Files to preview.`
        );
        appendMessage(
          "assistant",
          `Selected "${data.folder_name}". Scanning it now so you can review everything before organizing.`
        );
        await handleScanFiles(false, true);
      }
      return true;
    } catch (err) {
      setAssistantStatus("ERROR");
      setWorkspaceFeedback(err.message, true);
      appendMessage("assistant", err.message);
      if (err.payload && err.payload.allow_manual) {
        openManualFolderDialog();
      }
      return false;
    } finally {
      setButtonLoading(btn, false);
      refreshWorkspaceUI();
    }
  }

  async function handleScanFiles(redirectWhenDone = false, promptInChat = false) {
    if (!state.has_folder) {
      highlightFolderZone();
      setAssistantStatus("READY");
      setWorkspaceFeedback("Please select a folder first before scanning.", true);
      return null;
    }

    const btn = qs("#scan-files-btn");
    setWorkspaceFeedback("");
    setAssistantStatus("PROCESSING");
    setButtonLoading(btn, true, "Scanning…");

    try {
      const data = await apiRequest("/api/scan", {
        method: "POST",
        body: JSON.stringify({ folder_token: state.folder_token }),
      });

      const preview = data.preview;
      state.has_preview = true;
      state.preview_token = data.preview_token;
      state.preview_summary = {
        total_files: preview.total_files,
        supported_files: preview.supported_files,
        unknown_files: preview.unknown_files,
        categories_affected: preview.categories_affected,
        category_counts: preview.category_counts,
        all_category_counts: preview.all_category_counts,
        duplicate_renames: preview.duplicate_renames,
      };
      refreshWorkspaceUI();

      if (data.empty) {
        setAssistantStatus("READY");
        const msg = "This folder has no top-level files to organize. Existing subfolders were left untouched.";
        setWorkspaceFeedback(msg);
        if (promptInChat) appendMessage("assistant", msg);
      } else {
        setAssistantStatus("AWAITING CONFIRMATION");
        const msg = `I found ${preview.total_files} file${preview.total_files === 1 ? "" : "s"}. Would you like me to organize them?`;
        setWorkspaceFeedback(
          `Found ${preview.total_files} file${preview.total_files === 1 ? "" : "s"} across ${preview.categories_affected} categor${preview.categories_affected === 1 ? "y" : "ies"}. Review your preview before confirming.`
        );
        if (promptInChat) {
          appendMessage("assistant", msg, {
            categories: preview.category_counts,
            actions: [
              {
                label: "Preview Files",
                variant: "secondary",
                onClick: () => (window.location.href = "/preview"),
              },
              {
                label: "Confirm & Organize",
                variant: "primary",
                onClick: () => executeConfirmedOrganize(data.preview_token),
              },
              {
                label: "Cancel",
                variant: "ghost",
                onClick: () => handleCancelPreview(),
              },
            ],
          });
        }
      }

      if (redirectWhenDone) {
        window.location.href = "/preview";
      }
      return data;
    } catch (err) {
      setAssistantStatus("ERROR");
      setWorkspaceFeedback(err.message, true);
      if (promptInChat) appendMessage("assistant", err.message);
      throw err;
    } finally {
      setButtonLoading(btn, false);
      refreshWorkspaceUI();
    }
  }

  async function handleCancelPreview() {
    try {
      await apiRequest("/api/cancel-preview", { method: "POST" });
    } catch (_) {}
    state.has_preview = false;
    state.preview_token = null;
    state.preview_summary = null;
    refreshWorkspaceUI();
    setAssistantStatus("READY");
    setWorkspaceFeedback("Preview cancelled. No files were moved.");
    appendMessage("assistant", "Cancelled. No files were moved and your folder remains safe.");
  }

  async function executeConfirmedOrganize(previewToken) {
    if (!previewToken) {
      setAssistantStatus("ERROR");
      appendMessage("assistant", "Please scan your folder first before confirming.");
      return;
    }

    setAssistantStatus("ORGANIZING");
    setWorkspaceFeedback("Organizing your files safely…");

    try {
      const data = await apiRequest("/api/organize", {
        method: "POST",
        body: JSON.stringify({
          preview_token: previewToken,
          confirmed: true,
        }),
      });

      const s = data.summary;
      state.has_preview = false;
      state.preview_token = null;
      state.preview_summary = null;
      refreshWorkspaceUI();
      setAssistantStatus("COMPLETED");

      // If on Preview page, swap cleanly to the animated completion card
      if (document.body.dataset.page === "preview") {
        qs("#preview-section").hidden = true;
        qs("#no-preview-section").hidden = true;
        qs("#comp-scanned").textContent = s.total_scanned;
        qs("#comp-organized").textContent = s.organized_count;
        qs("#comp-skipped").textContent = s.skipped_count;
        qs("#comp-failed").textContent = s.failed_count;
        qs("#comp-time").textContent = `${s.execution_time_ms} ms`;

        const subtitle = qs("#completion-subtitle");
        if (subtitle) {
          subtitle.textContent = `NEXUS organized ${s.organized_count} file${s.organized_count === 1 ? "" : "s"} inside "${s.folder_name}".`;
        }
        const reportLink = qs("#completion-report-link");
        if (reportLink && s.batch_id) {
          reportLink.href = `/api/report?batch_id=${encodeURIComponent(s.batch_id)}`;
        }
        const completion = qs("#completion-section");
        completion.hidden = false;
        completion.scrollIntoView({ behavior: "smooth", block: "start" });
        document.title = "Workspace Organized — NEXUS";
        speakText(`Your workspace is organized. ${s.organized_count} files were moved safely.`);
        return;
      }

      // If triggered from homepage assistant panel, report rich completion card inline!
      const msg = `Completed! Your workspace is organized — ${s.organized_count} organized, ${s.skipped_count} skipped, ${s.failed_count} failed in ${s.execution_time_ms} ms.`;
      setWorkspaceFeedback(msg);
      appendMessage("assistant", msg, {
        categories: s.category_summary,
        actions: [
          {
            label: "View Activity",
            variant: "secondary",
            onClick: () => (window.location.href = "/activity"),
          },
          {
            label: "Download CSV Report",
            variant: "primary",
            onClick: () => (window.location.href = `/api/report?batch_id=${encodeURIComponent(s.batch_id)}`),
          },
        ],
      });
      showToast(`Organized ${s.organized_count} files safely.`);
    } catch (err) {
      setAssistantStatus("ERROR");
      setWorkspaceFeedback(err.message, true);
      appendMessage("assistant", err.message);
      if (document.body.dataset.page === "preview") {
        const fb = qs("#preview-feedback");
        const fbt = qs("#preview-feedback-text");
        if (fb && fbt) {
          fbt.textContent = err.message;
          fb.hidden = false;
        }
      }
    }
  }

  // -------------------------------------------------------------------------
  // Unified Voice & Text Command Router (backed by Python /api/command)
  // -------------------------------------------------------------------------
  async function runUnifiedCommand(rawText, source = "text") {
    const cleaned = (rawText || "").trim();
    if (!cleaned) return;

    appendMessage("user", cleaned, { source });
    setAssistantStatus("PROCESSING");

    try {
      const res = await apiRequest("/api/command", {
        method: "POST",
        body: JSON.stringify({ command: cleaned, source }),
      });

      const action = res.action || "none";
      const nextStatus = res.status || "READY";

      if (action === "prompt_select_folder") {
        setAssistantStatus("READY");
        const actions = [];
        if (document.body.dataset.page === "home" || document.body.dataset.page === "organize") {
          actions.push({
            label: "Choose Folder Now",
            variant: "primary",
            onClick: () => handleSelectFolder(true),
          });
          actions.push({
            label: "Enter Path Manually",
            variant: "ghost",
            onClick: () => openManualFolderDialog(),
          });
          appendMessage("assistant", res.reply, { actions });
          highlightFolderZone();
        } else {
          appendMessage("assistant", res.reply, {
            actions: [
              {
                label: "Open Workspace",
                variant: "primary",
                onClick: () => (window.location.href = "/organize"),
              },
            ],
          });
        }
        return;
      }

      if (action === "scan_folder") {
        appendMessage("assistant", res.reply);
        if (document.body.dataset.page === "home" || document.body.dataset.page === "organize") {
          await handleScanFiles(false, true);
        } else {
          window.location.href = "/organize";
        }
        return;
      }

      if (action === "show_confirm_prompt") {
        setAssistantStatus("AWAITING CONFIRMATION");
        appendMessage("assistant", res.reply, {
          categories: state.preview_summary ? state.preview_summary.category_counts : undefined,
          actions: [
            {
              label: "Preview Files",
              variant: "secondary",
              onClick: () => (window.location.href = "/preview"),
            },
            {
              label: "Confirm & Organize",
              variant: "primary",
              onClick: () => executeConfirmedOrganize(state.preview_token),
            },
            {
              label: "Cancel",
              variant: "ghost",
              onClick: () => handleCancelPreview(),
            },
          ],
        });
        return;
      }

      if (action === "execute_confirmed_organize") {
        appendMessage("assistant", res.reply);
        await executeConfirmedOrganize(res.preview_token || state.preview_token);
        return;
      }

      if (action === "cancel_preview") {
        await handleCancelPreview();
        return;
      }

      if (action === "download_report") {
        setAssistantStatus("COMPLETED");
        appendMessage("assistant", res.reply);
        showToast("Downloading CSV automation report…");
        window.location.href = res.url || "/api/report";
        return;
      }

      if (action === "navigate" || action === "show_documents") {
        setAssistantStatus(nextStatus);
        appendMessage("assistant", res.reply);
        if (res.url) {
          setTimeout(() => {
            window.location.href = res.url;
          }, 700);
        }
        return;
      }

      setAssistantStatus(nextStatus);
      appendMessage("assistant", res.reply);
    } catch (err) {
      setAssistantStatus("ERROR");
      appendMessage("assistant", err.message || "Unable to process that command right now.");
    }
  }

  // -------------------------------------------------------------------------
  // Web Speech API (Voice Recognition + Live Captions)
  // -------------------------------------------------------------------------
  function stopListening() {
    if (recognition && isListening) {
      try {
        recognition.stop();
      } catch (_) {}
    }
    isListening = false;
    if (currentStatus === "LISTENING") setAssistantStatus("READY");
  }

  function startListening() {
    if (!SpeechRecognition) {
      setAssistantStatus("READY");
      const msg =
        "Voice recognition is not supported in this browser. Please use the text command box or suggested buttons instead — everything works identically without a microphone.";
      appendMessage("assistant", msg);
      showToast("Voice recognition unavailable — use the text input instead.");
      qs("#assistant-command-input")?.focus();
      qs("#drawer-type-input")?.focus();
      return;
    }

    if (isListening) {
      stopListening();
      return;
    }

    if (canSpeak) window.speechSynthesis.cancel();

    recognition = new SpeechRecognition();
    recognition.lang = "en-US";
    recognition.interimResults = true;
    recognition.maxAlternatives = 1;
    recognition.continuous = false;

    let finalTranscript = "";

    recognition.onstart = () => {
      isListening = true;
      setAssistantStatus("LISTENING");
      updateCaption("Listening… speak clearly now.");
    };

    recognition.onresult = (event) => {
      let interim = "";
      for (let i = event.resultIndex; i < event.results.length; i += 1) {
        const chunk = event.results[i][0].transcript;
        if (event.results[i].isFinal) {
          finalTranscript += chunk;
        } else {
          interim += chunk;
        }
      }
      updateCaption(finalTranscript || interim || "Listening…");
    };

    recognition.onerror = (event) => {
      isListening = false;
      if (event.error === "not-allowed" || event.error === "service-not-allowed") {
        setAssistantStatus("ERROR");
        appendMessage(
          "assistant",
          "Microphone access was blocked. Allow microphone permission in your browser, or type your command below instead."
        );
      } else if (event.error === "no-speech") {
        setAssistantStatus("READY");
        updateCaption("No speech detected. Tap the microphone to try again, or type a command.");
      } else {
        setAssistantStatus("ERROR");
        appendMessage(
          "assistant",
          "Voice recognition had a temporary issue. Please try again or type your command below."
        );
      }
    };

    recognition.onend = () => {
      const heard = finalTranscript.trim();
      isListening = false;
      if (heard) {
        runUnifiedCommand(heard, "voice");
      } else if (currentStatus === "LISTENING") {
        setAssistantStatus("READY");
      }
    };

    try {
      recognition.start();
    } catch (_) {
      isListening = false;
      setAssistantStatus("ERROR");
    }
  }

  // -------------------------------------------------------------------------
  // Page Initializers
  // -------------------------------------------------------------------------
  function initWorkspace() {
    if (document.body.dataset.page !== "home" && document.body.dataset.page !== "organize") {
      return;
    }

    if (document.body.dataset.focusWorkspace === "true") {
      requestAnimationFrame(() =>
        qs("#workspace")?.scrollIntoView({ behavior: "smooth", block: "center" })
      );
    }

    if (state.has_preview) {
      setAssistantStatus("AWAITING CONFIRMATION");
    }

    // Talk / Type / Explore triggers
    qs("#hero-mic-btn")?.addEventListener("click", () => {
      qs("#assistant-panel-section")?.scrollIntoView({ behavior: "smooth", block: "nearest" });
      startListening();
    });

    qs("#composer-mic-btn")?.addEventListener("click", startListening);

    qs("#quick-type-form")?.addEventListener("submit", (e) => {
      e.preventDefault();
      const input = qs("#quick-type-input");
      const val = (input?.value || "").trim();
      if (!val) return;
      input.value = "";
      qs("#assistant-panel-section")?.scrollIntoView({ behavior: "smooth", block: "nearest" });
      runUnifiedCommand(val, "text");
    });

    qs("#assistant-composer-form")?.addEventListener("submit", (e) => {
      e.preventDefault();
      const input = qs("#assistant-command-input");
      const val = (input?.value || "").trim();
      if (!val) return;
      input.value = "";
      runUnifiedCommand(val, "text");
    });

    qs("#header-voice-btn")?.addEventListener("click", () => {
      qs("#assistant-panel-section")?.scrollIntoView({ behavior: "smooth", block: "center" });
      qs("#assistant-command-input")?.focus();
    });

    qs("#voice-fab")?.addEventListener("click", () => {
      qs("#assistant-panel-section")?.scrollIntoView({ behavior: "smooth", block: "center" });
      qs("#assistant-command-input")?.focus();
    });

    // Suggested chips
    qsa("[data-cmd]").forEach((chip) => {
      chip.addEventListener("click", () => {
        const cmd = chip.dataset.cmd;
        if (cmd) runUnifiedCommand(cmd, "text");
      });
    });

    // Manual button controls
    qs("#select-folder-btn")?.addEventListener("click", () => handleSelectFolder(false));
    qs("#scan-files-btn")?.addEventListener("click", () => handleScanFiles(false, true));

    qs("#preview-org-btn")?.addEventListener("click", () => {
      if (state.has_preview) {
        window.location.href = "/preview";
      } else {
        setWorkspaceFeedback("Please scan your folder first to generate a preview.", true);
      }
    });

    qs("#organize-files-btn")?.addEventListener("click", async () => {
      if (!state.has_folder) {
        highlightFolderZone();
        setWorkspaceFeedback("Select a folder first to begin organizing.", true);
        return;
      }
      if (state.has_preview) {
        window.location.href = "/preview";
      } else {
        try {
          await handleScanFiles(true, false);
        } catch (_) {}
      }
    });

    // Manual local path native <dialog>
    const dialog = qs("#manual-folder-dialog");
    const manualForm = qs("#manual-folder-form");
    const manualInput = qs("#manual-folder-input");
    const manualErr = qs("#manual-folder-error");
    const manualSubmit = qs("#manual-folder-submit");

    qs("#open-manual-folder-btn")?.addEventListener("click", openManualFolderDialog);
    qsa("[data-close-dialog]").forEach((b) =>
      b.addEventListener("click", () => dialog?.close())
    );

    manualForm?.addEventListener("submit", async (e) => {
      e.preventDefault();
      const folderPath = (manualInput?.value || "").trim();
      if (!folderPath) return;

      if (manualErr) manualErr.hidden = true;
      setButtonLoading(manualSubmit, true, "Checking…");
      try {
        const data = await apiRequest("/api/select-folder-manual", {
          method: "POST",
          body: JSON.stringify({ folder_path: folderPath }),
        });
        state.has_folder = true;
        state.folder_token = data.folder_token;
        state.folder_name = data.folder_name;
        state.folder_path = data.folder_path;
        state.has_preview = false;
        state.preview_token = null;
        state.preview_summary = null;

        dialog?.close();
        refreshWorkspaceUI();
        showToast(`Selected "${data.folder_name}"`);
        appendMessage(
          "assistant",
          `Selected "${data.folder_name}". Scanning it now to prepare your safe preview.`
        );
        await handleScanFiles(false, true);
      } catch (err) {
        if (manualErr) {
          manualErr.textContent = err.message;
          manualErr.hidden = false;
        }
      } finally {
        setButtonLoading(manualSubmit, false);
      }
    });
  }

  function initSubpageDrawer() {
    const panel = qs("#voice-panel");
    const fab = qs("#voice-fab");
    const headerBtn = qs("#header-voice-btn");
    const closeBtn = qs("#voice-close-btn");
    if (!panel || !fab) return;

    function toggleDrawer() {
      const willOpen = panel.hidden;
      panel.hidden = !willOpen;
      fab.setAttribute("aria-expanded", String(willOpen));
      if (willOpen) qs("#drawer-type-input")?.focus();
      else stopListening();
    }

    fab.addEventListener("click", toggleDrawer);
    headerBtn?.addEventListener("click", toggleDrawer);
    closeBtn?.addEventListener("click", () => {
      stopListening();
      panel.hidden = true;
      fab.setAttribute("aria-expanded", "false");
    });

    qs("#voice-listen-btn")?.addEventListener("click", startListening);

    qs("#drawer-type-form")?.addEventListener("submit", (e) => {
      e.preventDefault();
      const input = qs("#drawer-type-input");
      const val = (input?.value || "").trim();
      if (!val) return;
      input.value = "";
      runUnifiedCommand(val, "text");
    });

    qsa("[data-cmd]").forEach((chip) => {
      chip.addEventListener("click", () => {
        const cmd = chip.dataset.cmd;
        if (cmd) runUnifiedCommand(cmd, "text");
      });
    });

    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape" && !panel.hidden) {
        stopListening();
        panel.hidden = true;
        fab.setAttribute("aria-expanded", "false");
        fab.focus();
      }
    });
  }

  function initPreviewPage() {
    if (document.body.dataset.page !== "preview") return;

    const searchInput = qs("#preview-search");
    const catButtons = qsa("[data-preview-cat]");
    const rows = qsa("#preview-tbody tr");
    let activeCategory = document.body.dataset.initialCategory || "All";

    function filterPreviewRows() {
      const term = (searchInput?.value || "").trim().toLowerCase();
      rows.forEach((row) => {
        const rowCat = row.dataset.category || "";
        const hay = row.dataset.search || "";
        const matchesCat = activeCategory === "All" || rowCat === activeCategory;
        const matchesSearch = !term || hay.includes(term);
        row.hidden = !(matchesCat && matchesSearch);
      });
    }

    catButtons.forEach((btn) => {
      btn.addEventListener("click", () => {
        activeCategory = btn.dataset.previewCat || "All";
        catButtons.forEach((b) => b.classList.toggle("is-active", b === btn));
        filterPreviewRows();
      });
    });
    searchInput?.addEventListener("input", filterPreviewRows);

    const cancelBtn = qs("#cancel-organize-btn");
    cancelBtn?.addEventListener("click", async () => {
      setButtonLoading(cancelBtn, true, "Cancelling…");
      try {
        await apiRequest("/api/cancel-preview", { method: "POST" });
      } catch (_) {}
      window.location.href = "/organize";
    });

    const confirmBtn = qs("#confirm-organize-btn");
    confirmBtn?.addEventListener("click", async () => {
      const token = confirmBtn.dataset.previewToken;
      if (!token) return;
      setButtonLoading(confirmBtn, true, "Organizing Files…");
      if (cancelBtn) cancelBtn.disabled = true;
      await executeConfirmedOrganize(token);
      if (qs("#completion-section")?.hidden) {
        setButtonLoading(confirmBtn, false);
        if (cancelBtn) cancelBtn.disabled = false;
      }
    });
  }

  function initActivityPage() {
    if (document.body.dataset.page !== "activity") return;

    const searchInput = qs("#activity-search");
    const catSelect = qs("#activity-category");
    const statusSelect = qs("#activity-status");
    const tbody = qs("#activity-tbody");
    const panel = qs("#activity-table-panel");
    const emptyBox = qs("#activity-empty");
    const emptyTitle = qs("#activity-empty-title");
    const emptyDesc = qs("#activity-empty-desc");
    let debounceTimer = null;

    function statusBadgeHtml(status) {
      if (status === "Organized") {
        return `<span class="badge badge-organized"><svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polyline points="20 6 9 17 4 12"></polyline></svg><span>Organized</span></span>`;
      }
      if (status === "Skipped") {
        return `<span class="badge badge-skipped"><svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><line x1="5" y1="12" x2="19" y2="12"></line></svg><span>Skipped</span></span>`;
      }
      return `<span class="badge badge-failed"><svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><line x1="18" y1="6" x2="6" y2="18"></line><line x1="6" y1="6" x2="18" y2="18"></line></svg><span>Failed</span></span>`;
    }

    async function fetchActivity() {
      const params = new URLSearchParams({
        search: searchInput?.value || "",
        category: catSelect?.value || "All",
        status: statusSelect?.value || "All",
      });
      try {
        const data = await apiRequest(`/api/activity?${params.toString()}`);
        const records = data.records || [];

        if (data.stats) {
          qs("#stat-organized").textContent = data.stats.total_organized;
          qs("#stat-batches").textContent = data.stats.total_batches;
          qs("#stat-skipped").textContent = data.stats.total_skipped;
          qs("#stat-failed").textContent = data.stats.total_failed;
        }

        if (records.length === 0) {
          if (panel) panel.hidden = true;
          if (emptyBox) {
            emptyBox.hidden = false;
            const hasFilter =
              (searchInput?.value || "").trim() !== "" ||
              (catSelect?.value || "All") !== "All" ||
              (statusSelect?.value || "All") !== "All";
            if (emptyTitle) {
              emptyTitle.textContent = hasFilter
                ? "No matching records found."
                : "No activity recorded yet.";
            }
            if (emptyDesc) {
              emptyDesc.textContent = hasFilter
                ? "Try clearing your search or choosing another category."
                : "Organize your first folder and every file operation will appear cleanly right here.";
            }
          }
          return;
        }

        if (panel) panel.hidden = false;
        if (emptyBox) emptyBox.hidden = true;
        if (tbody) {
          tbody.innerHTML = records
            .map(
              (row) => `
              <tr>
                <th scope="row">
                  <span class="file-cell" title="${escapeHtml(row.filename)}">
                    <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="#D6B77A" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
                      <path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8Z"></path>
                      <polyline points="14 2 14 8 20 8"></polyline>
                    </svg>
                    <span class="file-name-text">${escapeHtml(row.filename)}</span>
                  </span>
                  ${row.notes ? `<span class="dest-note">${escapeHtml(row.notes)}</span>` : ""}
                  ${row.destination_location ? `<span class="dest-note" style="font-family:var(--font-mono);font-size:0.72rem;word-break:break-all;">${escapeHtml(row.destination_location)}</span>` : ""}
                </th>
                <td data-label="Category"><span class="badge badge-cat">${escapeHtml(row.category)}</span></td>
                <td data-label="Date & Time" class="time-cell">${escapeHtml(row.timestamp)}</td>
                <td data-label="Status">${statusBadgeHtml(row.status)}</td>
              </tr>`
            )
            .join("");
        }
      } catch (err) {
        showToast(err.message);
      }
    }

    searchInput?.addEventListener("input", () => {
      clearTimeout(debounceTimer);
      debounceTimer = setTimeout(fetchActivity, 220);
    });
    catSelect?.addEventListener("change", fetchActivity);
    statusSelect?.addEventListener("change", fetchActivity);
  }

  // -------------------------------------------------------------------------
  // Boot
  // -------------------------------------------------------------------------
  document.addEventListener("DOMContentLoaded", () => {
    initNavAndAudio();
    initWorkspace();
    initSubpageDrawer();
    initPreviewPage();
    initActivityPage();
  });
})();
