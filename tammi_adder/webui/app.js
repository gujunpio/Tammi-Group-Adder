/* Tammi Group Adder Web UI controller (vanilla JS <-> pywebview bridge) */

(function () {
  const $ = (id) => document.getElementById(id);

  let state = {
    workerState: "IDLE",
    loggedIn: false,
    confirmedGroupName: "",
    hasSummary: false,
    preset: "balanced",
    presets: {},
    stateLabels: {},
    recentSessions: [],
    recentDismissed: false,
    expectedResumeGroup: "",
    lastNonzeroCap: 350,
    advOpen: false,
    bannerActionMode: null,
    logLines: [],
    latestUpdate: null,
    updateDismissed: false,
    updateDownloading: false,
  };

  let toastTimer = null;
  let confirmResolver = null;

  function api() {
    return window.pywebview && window.pywebview.api;
  }

  async function safeCall(method, ...args) {
    const a = api();
    if (!a || typeof a[method] !== "function") {
      showToast(
        "Giao diện chưa kết nối được với lõi xử lý. Vui lòng thử lại hoặc mở Mo_GiaoDien_DuPhong.bat.",
        "error"
      );
      return null;
    }
    try {
      return await a[method](...args);
    } catch (err) {
      showToast(`Lỗi giao tiếp với ứng dụng: ${err && err.message ? err.message : err}`, "error");
      return null;
    }
  }

  function showToast(msg, kind = "info") {
    const el = $("toast");
    el.textContent = msg;
    el.className = "toast show " + kind;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => el.classList.remove("show"), 3200);
  }

  function askConfirm(title, body) {
    return new Promise((resolve) => {
      confirmResolver = resolve;
      $("confirm-title").textContent = title;
      $("confirm-body").textContent = body;
      $("confirm-modal").classList.remove("hidden");
    });
  }

  $("confirm-cancel").addEventListener("click", () => {
    $("confirm-modal").classList.add("hidden");
    if (confirmResolver) confirmResolver(false);
    confirmResolver = null;
  });

  $("confirm-ok").addEventListener("click", () => {
    $("confirm-modal").classList.add("hidden");
    if (confirmResolver) confirmResolver(true);
    confirmResolver = null;
  });

  function selectTab(tab) {
    const isMain = tab === "main";
    $("tab-main").classList.toggle("hidden", !isMain);
    $("tab-settings").classList.toggle("hidden", isMain);
    $("nav-main").classList.toggle("active", isMain);
    $("nav-settings").classList.toggle("active", !isMain);
    $("topbar-title").textContent = isMain
      ? "Điều khiển & Theo dõi thêm thành viên"
      : "Cài đặt tốc độ & Giới hạn bảo vệ";
  }

  function refreshButtons() {
    const ready =
      state.loggedIn &&
      Boolean(state.confirmedGroupName) &&
      state.hasSummary &&
      ["READY", "LOGGED_IN", "DONE"].includes(state.workerState);
    const running = state.workerState === "RUNNING";
    const paused = ["PAUSED_USER", "PAUSED_ERROR"].includes(state.workerState);
    const throttled = state.workerState === "PAUSED_THROTTLED";

    $("btn-start").disabled = !ready;
    $("btn-pause").disabled = !running;
    $("btn-resume").disabled = !paused;
    $("btn-stop").disabled = !(running || paused || throttled);
  }

  function renderStatePill(ws) {
    state.workerState = ws;
    const label = state.stateLabels[ws] || ws;
    $("state-text").textContent = `Trạng thái: ${label}`;
    const pill = $("state-pill");
    let cls = "pill";
    if (ws === "RUNNING") cls += " success pulsing";
    else if (ws === "DONE") cls += " success";
    else if (ws === "READY" || ws === "LOGGED_IN") cls += " info";
    else if (ws === "PAUSED_USER" || ws === "PAUSED_THROTTLED") cls += " warning";
    else if (ws === "PAUSED_ERROR") cls += " error";
    pill.className = cls;

    if (ws !== "RUNNING") {
      renderCountdown(null);
      renderRecentCard();
    } else {
      $("recent-card").classList.add("hidden");
    }
    refreshButtons();
  }

  function renderCountdown(sec) {
    const el = $("countdown-pill");
    if (sec && sec > 0) {
      el.textContent = `Nghỉ sau đợt thêm: còn ${sec}s`;
      el.classList.remove("hidden");
    } else {
      el.textContent = "";
      el.classList.add("hidden");
    }
  }

  function renderLogin(loggedIn, message) {
    state.loggedIn = Boolean(loggedIn);
    const pill = $("login-pill");
    pill.className = "pill " + (state.loggedIn ? "success" : "warning");
    pill.innerHTML = `<span class="dot"></span><span></span>`;
    pill.lastChild.textContent = message;
    refreshButtons();
  }

  function renderGroup(groupName, memberCount, deltaInfo = null) {
    state.confirmedGroupName = groupName || "";
    const pill = $("group-pill");
    const deltaEl = $("group-delta-info");
    if (state.confirmedGroupName) {
      pill.className = "pill success";
      pill.innerHTML = `<span class="dot"></span><span></span>`;
      pill.lastChild.textContent = `${groupName} (${memberCount} thành viên)`;
      const hint = $("recent-hint");
      if (state.expectedResumeGroup && state.expectedResumeGroup !== groupName) {
        hint.textContent = `Lưu ý: Nhóm '${groupName}' khác nhóm cũ '${state.expectedResumeGroup}' — sẽ tính như lượt chạy mới.`;
        hint.className = "hint-text warn";
      } else if (state.expectedResumeGroup === groupName) {
        hint.textContent = `Đã khớp đúng nhóm '${groupName}' — tiến độ cũ đã sẵn sàng!`;
        hint.className = "hint-text ok";
      }
      if (deltaEl) {
        if (deltaInfo && deltaInfo.prev_member_count != null && deltaInfo.member_delta != null) {
          const prev = deltaInfo.prev_member_count;
          const diff = deltaInfo.member_delta;
          const at = deltaInfo.prev_updated_at ? ` lúc ${deltaInfo.prev_updated_at}` : "";
          const inv =
            deltaInfo.prev_invited_count > 0
              ? ` (phiên trước đã gửi mời ${deltaInfo.prev_invited_count} số)`
              : "";
          if (diff > 0) {
            deltaEl.textContent = `So với phiên trước (${prev} thành viên${at}): +${diff} thành viên mới đã chấp nhận vào nhóm${inv}.`;
            deltaEl.className = "summary-line ok";
            showToast(`Nhóm tăng +${diff} thành viên đã chấp nhận vào nhóm so với phiên trước!`, "success");
          } else if (diff === 0) {
            deltaEl.textContent = `So với phiên trước (${prev} thành viên${at}): chưa có thêm thành viên mới chấp nhận vào nhóm${inv}.`;
            deltaEl.className = "summary-line";
          } else {
            deltaEl.textContent = `So với phiên trước (${prev} thành viên${at}): thay đổi ${diff} thành viên (${prev} → ${memberCount})${inv}.`;
            deltaEl.className = "summary-line warn";
          }
        } else {
          deltaEl.textContent = "";
          deltaEl.className = "summary-line";
        }
      }
    } else {
      pill.className = "pill";
      pill.textContent = "Chưa chọn nhóm";
      if (deltaEl) {
        deltaEl.textContent = "";
        deltaEl.className = "summary-line";
      }
    }
    refreshButtons();
  }

  function renderRecentCard() {
    const card = $("recent-card");
    if (!state.recentSessions.length || state.recentDismissed || state.workerState === "RUNNING") {
      card.classList.add("hidden");
      return;
    }
    const sel = $("recent-select");
    const prevIdx = sel.selectedIndex >= 0 ? sel.selectedIndex : 0;
    sel.innerHTML = "";
    state.recentSessions.forEach((s, i) => {
      const opt = document.createElement("option");
      opt.value = String(i);
      opt.textContent = s.label;
      sel.appendChild(opt);
    });
    sel.selectedIndex = Math.min(prevIdx, state.recentSessions.length - 1);
    updateRecentDetail();
    card.classList.remove("hidden");
  }

  function updateRecentDetail() {
    const idx = Math.max(0, $("recent-select").selectedIndex);
    const s = state.recentSessions[idx];
    if (!s) return;
    const stateVi = state.stateLabels[s.state] || s.state;
    const rowInfo =
      s.last_row != null
        ? `Dòng ${s.last_row}${s.last_stt ? ` (STT: ${s.last_stt})` : ""}${s.max_row != null ? ` / ${s.max_row}` : ""}`
        : s.max_row != null
        ? `Chưa quét (dòng cuối ${s.max_row})`
        : "Chưa rõ dòng";
    const el = $("recent-detail");
    el.innerHTML = "";
    const line1 = document.createElement("div");
    line1.textContent = `Nhóm: ${s.group_name}  |  Trạng thái cũ: ${stateVi}  |  Cập nhật: ${s.updated_at || "—"}`;
    const line2 = document.createElement("div");
    line2.textContent = `Vị trí gần nhất: ${rowInfo}  |  Đã xử lý: ${s.processed}/${s.total_lookup} (Đã thêm: ${s.added}, Chờ quét lại: ${s.recheck}, Chưa quét: ${s.pending})`;
    el.appendChild(line1);
    el.appendChild(line2);
    $("btn-open-recent-results").disabled = !s.has_results;
    $("recent-hint").textContent = "";
    $("recent-hint").className = "hint-text";
  }

  function applyExcelResult(res) {
    if (!res) return;
    if (!res.ok) {
      if (res.error) showToast(res.error, "error");
      return;
    }
    const pathEl = $("excel-path");
    pathEl.textContent = res.excel_path || "Chưa chọn file Excel";
    pathEl.classList.toggle("selected", Boolean(res.excel_path));

    const selSheet = $("sel-sheet");
    selSheet.innerHTML = "";
    (res.sheets || []).forEach((name) => {
      const opt = document.createElement("option");
      opt.value = name;
      opt.textContent = name;
      selSheet.appendChild(opt);
    });
    if (res.selected_sheet) selSheet.value = res.selected_sheet;

    const selCol = $("sel-phone-col");
    selCol.innerHTML = "";
    (res.col_options || []).forEach((label, idx) => {
      const opt = document.createElement("option");
      opt.value = String(idx);
      opt.textContent = label;
      selCol.appendChild(opt);
    });
    if (res.selected_col_idx != null) selCol.value = String(res.selected_col_idx);

    if (res.start_row != null) $("inp-start-row").value = String(res.start_row);
    $("excel-summary").textContent = res.summary_text || "";
    state.hasSummary = Boolean(res.has_summary);
    refreshButtons();
  }

  function renderStats(evt) {
    const c = evt.counts || {};
    const added = c.ADDED || 0;
    const already = c.ALREADY_MEMBER || 0;
    const noAcc = (c.NO_ACCOUNT || 0) + (c.NO_ACCOUNT_UNCONFIRMED || 0);
    const unknown = c.UNKNOWN || 0;
    const recheck = (c.RECHECK || 0) + (c.UNVERIFIED || 0);
    const err = c.ERROR || 0;
    const selected = c.SELECTED || 0;
    const pending = c.PENDING || 0;
    const processed = added + already + noAcc + unknown + err + selected;
    const total = processed + recheck + pending;
    const pct = total > 0 ? Math.min(100, Math.round((processed / total) * 100)) : 0;

    const isRecheck = Boolean(evt.is_recheck_phase);
    const phaseEl = $("phase-pill");
    phaseEl.classList.toggle("recheck", isRecheck);
    phaseEl.textContent = isRecheck
      ? `Quét lại số chưa có thông tin (còn ${recheck})`
      : `Danh sách chính (còn ${pending + selected})`;

    const rp = $("row-progress");
    rp.innerHTML = "";
    if (isRecheck) {
      const tag = document.createElement("span");
      tag.className = "phase-tag";
      tag.textContent = "[Đang quét lại số chưa có thông tin / chưa xác định]";
      rp.appendChild(tag);
    }
    const loc =
      evt.current_row != null && evt.max_row != null
        ? `Vị trí dữ liệu Excel: Dòng ${evt.current_row}${evt.current_stt ? ` (STT: ${evt.current_stt})` : ""} / Dòng cuối ${evt.max_row}`
        : evt.max_row != null
        ? `Vị trí dữ liệu Excel: Chưa quét / Dòng cuối ${evt.max_row}`
        : "Vị trí dữ liệu Excel: —";
    rp.appendChild(document.createTextNode(loc));

    $("progress-pct").textContent = `${pct}%`;
    const fill = $("progress-fill");
    fill.style.width = `${pct}%`;
    fill.classList.toggle("recheck", isRecheck);

    $("kpi-processed").textContent = `${processed}/${total}`;
    $("kpi-added").textContent = String(added);
    $("kpi-already").textContent = String(already);
    $("kpi-noacc").textContent = String(noAcc);
    $("kpi-recheck").textContent = String(recheck);
    $("kpi-other").textContent = String(unknown + err);

    const rateStr =
      evt.rolling_hit_rate != null ? `${(evt.rolling_hit_rate * 100).toFixed(1)}%` : "—";
    $("stats-rate").textContent = `Tỉ lệ tìm thấy gần nhất: ${rateStr} | Lượt từ lần giới hạn trước: ${evt.lookups_since_throttle || 0}`;

    if (evt.blocks && evt.blocks.length) {
      $("stats-blocks").textContent =
        "Theo lô 50 số: " + evt.blocks.map((b) => `Lô ${b.block}: ${b.found}/${b.total}`).join(" | ");
    } else {
      $("stats-blocks").textContent = "Theo lô 50 số: —";
    }
  }

  function renderBanner(level, message, manualRetry) {
    const el = $("alert-banner");
    if (!level || level === "none" || !message) {
      el.className = "alert-banner hidden";
      return;
    }
    let compact = message
      .split(/\r?\n/)
      .map((s) => s.trim())
      .filter(Boolean)
      .join(" ");
    if (compact.length > 220) {
      compact = compact.slice(0, 200).trimEnd() + "… (xem chi tiết ở Nhật ký bên dưới)";
    }
    $("banner-text").textContent = compact;
    el.className = "alert-banner " + (level === "red" ? "red" : "amber");
    const btn = $("banner-action");
    if (manualRetry) {
      state.bannerActionMode = "retry";
      btn.classList.remove("hidden");
    } else {
      state.bannerActionMode = null;
      btn.classList.add("hidden");
    }
  }

  function appendLog(line) {
    if (!line) return;
    state.logLines.push(line);
    if (state.logLines.length > 120) {
      state.logLines = state.logLines.slice(-100);
      rebuildLogs();
      return;
    }
    const box = $("log-box");
    const div = document.createElement("div");
    div.className = "log-line";
    if (line.includes("[CẢNH BÁO]")) div.classList.add("warn");
    else if (line.includes("[LỖI]") || line.includes("[NGHIÊM TRỌNG]")) div.classList.add("err");
    div.textContent = line;
    box.appendChild(div);
    box.scrollTop = box.scrollHeight;
  }

  function rebuildLogs() {
    const box = $("log-box");
    box.innerHTML = "";
    const frag = document.createDocumentFragment();
    state.logLines.forEach((line) => {
      const div = document.createElement("div");
      div.className = "log-line";
      if (line.includes("[CẢNH BÁO]")) div.classList.add("warn");
      else if (line.includes("[LỖI]") || line.includes("[NGHIÊM TRỌNG]")) div.classList.add("err");
      div.textContent = line;
      frag.appendChild(div);
    });
    box.appendChild(frag);
    box.scrollTop = box.scrollHeight;
  }

  function fillConfig(cfg) {
    state.preset = cfg.preset || "balanced";
    document.querySelectorAll(".seg-btn").forEach((b) => {
      b.classList.toggle("active", b.dataset.preset === state.preset);
    });
    $("cfg-lookup-min").value = cfg.lookup_delay_sec[0];
    $("cfg-lookup-max").value = cfg.lookup_delay_sec[1];
    $("cfg-type-min").value = cfg.typing_delay_ms[0];
    $("cfg-type-max").value = cfg.typing_delay_ms[1];
    $("cfg-empty-ms").value = cfg.empty_confirm_ms;
    $("cfg-timeout-sec").value = cfg.lookup_timeout_sec;
    $("cfg-batch-size").value = cfg.add_batch_size;
    $("cfg-rest-min").value = cfg.batch_rest_sec[0];
    $("cfg-rest-max").value = cfg.batch_rest_sec[1];
    $("cfg-window-size").value = cfg.window_size;
    $("cfg-min-hit-rate").value = cfg.min_hit_rate;
    $("cfg-miss-streak").value = cfg.miss_streak_trigger;
    $("cfg-cooldown-min").value = cfg.cooldown_minutes;
    $("cfg-auto-resume").checked = Boolean(cfg.auto_resume);
    $("cfg-pq-enabled").checked = Boolean(cfg.proactive_quota.enabled);
    $("cfg-pq-max").value = cfg.proactive_quota.max_lookups;
    $("cfg-pq-min").value = cfg.proactive_quota.per_minutes;
    $("cfg-daily-cap").value = cfg.daily_cap_lookups;
    if (cfg.daily_cap_lookups > 0) state.lastNonzeroCap = cfg.daily_cap_lookups;
    const unlimited = cfg.daily_cap_lookups <= 0;
    $("cfg-unlimited-cap").checked = unlimited;
    $("cfg-daily-cap").disabled = unlimited;
    $("cfg-update-url").value = cfg.update_url || "";
  }

  function collectConfig() {
    const unlimited = $("cfg-unlimited-cap").checked;
    const cap = unlimited ? 0 : parseInt($("cfg-daily-cap").value, 10);
    return {
      preset: state.preset,
      lookup_delay_sec: [parseFloat($("cfg-lookup-min").value), parseFloat($("cfg-lookup-max").value)],
      typing_delay_ms: [parseInt($("cfg-type-min").value, 10), parseInt($("cfg-type-max").value, 10)],
      empty_confirm_ms: parseInt($("cfg-empty-ms").value, 10),
      lookup_timeout_sec: parseFloat($("cfg-timeout-sec").value),
      add_batch_size: parseInt($("cfg-batch-size").value, 10),
      batch_rest_sec: [parseFloat($("cfg-rest-min").value), parseFloat($("cfg-rest-max").value)],
      window_size: parseInt($("cfg-window-size").value, 10),
      min_hit_rate: parseFloat($("cfg-min-hit-rate").value),
      miss_streak_trigger: parseInt($("cfg-miss-streak").value, 10),
      cooldown_minutes: parseInt($("cfg-cooldown-min").value, 10),
      auto_resume: $("cfg-auto-resume").checked,
      proactive_quota: {
        enabled: $("cfg-pq-enabled").checked,
        max_lookups: parseInt($("cfg-pq-max").value, 10),
        per_minutes: parseInt($("cfg-pq-min").value, 10),
      },
      daily_cap_lookups: cap,
      update_url: $("cfg-update-url").value.trim(),
    };
  }

  // Receive pushed events from Python
  window.__tammiDispatch = function (events) {
    (events || []).forEach((evt) => {
      switch (evt.type) {
        case "state":
          renderStatePill(evt.state);
          break;
        case "login":
          renderLogin(evt.logged_in, evt.message);
          break;
        case "group":
          if (evt.ok) {
            renderGroup(evt.group_name, evt.member_count, evt);
          } else {
            showToast(evt.error || "Chưa xác nhận được nhóm.", "warning");
          }
          break;
        case "stats":
          renderStats(evt);
          break;
        case "countdown":
          renderCountdown(evt.remaining_sec);
          break;
        case "banner":
          renderBanner(evt.level, evt.message, evt.manual_retry);
          break;
        case "log":
          appendLog(evt.line);
          break;
        case "error":
          showToast(evt.message || "Đã xảy ra lỗi.", "error");
          break;
        case "recent_sessions":
          state.recentSessions = evt.sessions || [];
          renderRecentCard();
          break;
        case "update_available":
          renderUpdateInfo(evt.update, { showToastOnNoUpdate: false });
          break;
        case "update_progress":
          renderUpdateProgress(evt);
          break;
      }
    });
  };

  function renderUpdateInfo(info, opts = {}) {
    if (!info) return;
    state.latestUpdate = info;
    const dot = $("nav-settings-dot");
    const bar = $("update-bar");
    const statusEl = $("update-status-text");
    const notesEl = $("update-notes-box");
    const btnInstall = $("btn-install-update-card");
    const btnOpenPage = $("btn-open-release-page");
    const btnBarNow = $("btn-bar-update-now");

    if (info.has_update) {
      dot.classList.remove("hidden");
      $("update-bar-badge").textContent = `Mới v${info.latest_version}`;
      $("update-bar-text").textContent = info.release_name
        ? `${info.release_name} đã sẵn sàng — bấm Cập nhật ngay để nâng cấp tự động.`
        : `Đã có phiên bản mới v${info.latest_version} — bấm Cập nhật ngay để nâng cấp tự động.`;
      btnBarNow.textContent = info.can_auto_install ? "Cập nhật ngay" : "Mở trang tải";
      if (!state.updateDismissed) {
        bar.classList.remove("hidden");
      }

      statusEl.textContent = `Đã có phiên bản mới v${info.latest_version} (đang dùng v${info.current_version}).`;
      statusEl.style.color = "var(--brand)";
      btnInstall.textContent = info.can_auto_install ? `Cập nhật ngay (v${info.latest_version})` : "Tải trên trình duyệt";
      btnInstall.classList.remove("hidden");
      if (info.html_url || info.download_url) btnOpenPage.classList.remove("hidden");
      if (info.notes) {
        notesEl.textContent = info.notes;
        notesEl.classList.remove("hidden");
      } else {
        notesEl.classList.add("hidden");
      }
      if (opts.showToastOnFound) {
        showToast(`Đã có phiên bản mới v${info.latest_version}!`, "success");
      }
    } else {
      dot.classList.add("hidden");
      bar.classList.add("hidden");
      statusEl.textContent = info.message || `Bạn đang dùng phiên bản mới nhất (v${info.current_version}).`;
      statusEl.style.color = "var(--success-fg)";
      btnInstall.classList.add("hidden");
      btnOpenPage.classList.add("hidden");
      notesEl.classList.add("hidden");
      if (opts.showToastOnNoUpdate) {
        showToast(statusEl.textContent, "success");
      }
    }
  }

  function renderUpdateProgress(evt) {
    const wrap = $("update-progress-wrap");
    const lbl = $("update-progress-label");
    const fill = $("update-progress-fill");
    const btnBarNow = $("btn-bar-update-now");
    const btnCardNow = $("btn-install-update-card");

    if (evt.phase === "error") {
      state.updateDownloading = false;
      btnBarNow.disabled = false;
      btnCardNow.disabled = false;
      lbl.textContent = `Lỗi cập nhật: ${evt.message || "Không xác định"}`;
      lbl.style.color = "var(--error-fg)";
      wrap.classList.remove("hidden");
      showToast(evt.message || "Cập nhật thất bại.", "error");
      return;
    }

    state.updateDownloading = true;
    btnBarNow.disabled = true;
    btnCardNow.disabled = true;
    wrap.classList.remove("hidden");
    lbl.style.color = "var(--text-secondary)";
    lbl.textContent = evt.message || "Đang tải bản cập nhật...";
    fill.style.width = `${Math.max(0, Math.min(100, evt.percent || 0))}%`;
    $("update-bar-text").textContent = evt.message || "Đang cập nhật...";
  }

  async function runCheckUpdate() {
    const btn = $("btn-check-update-card");
    if (btn) btn.disabled = true;
    $("update-status-text").textContent = "Đang kiểm tra bản cập nhật mới trên GitHub...";
    $("update-status-text").style.color = "var(--text-secondary)";
    const res = await safeCall("check_update", $("cfg-update-url").value.trim());
    if (btn) btn.disabled = false;
    if (!res) return;
    if (!res.ok) {
      $("update-status-text").textContent = res.error || "Không thể kiểm tra cập nhật.";
      $("update-status-text").style.color = "var(--error-fg)";
      showToast(res.error || "Không thể kiểm tra cập nhật.", "warning");
      return;
    }
    state.updateDismissed = false;
    renderUpdateInfo(res.update, { showToastOnNoUpdate: true, showToastOnFound: true });
  }

  async function runStartAutoUpdate() {
    if (state.updateDownloading) return;
    const info = state.latestUpdate;
    if (info && info.can_auto_install) {
      const ok = await askConfirm(
        `Cập nhật lên v${info.latest_version}?`,
        "Ứng dụng sẽ tự tải bản mới, đóng tạm vài giây để nâng cấp rồi tự mở lại. Đăng nhập Tammi và tiến độ cũ vẫn được giữ nguyên."
      );
      if (!ok) return;
    }
    const res = await safeCall("start_auto_update");
    if (!res) return;
    if (!res.ok) {
      showToast(res.error || "Không thể bắt đầu cập nhật.", "warning");
      return;
    }
    if (res.opened_browser) {
      showToast(res.message || "Đã mở trang tải bản mới trên trình duyệt.", "info");
    }
  }

  // Wire UI handlers
  $("nav-main").addEventListener("click", () => selectTab("main"));
  $("nav-settings").addEventListener("click", () => selectTab("settings"));
  $("recent-select").addEventListener("change", updateRecentDetail);
  $("btn-hide-recent").addEventListener("click", () => {
    state.recentDismissed = true;
    $("recent-card").classList.add("hidden");
  });
  $("btn-resume-recent").addEventListener("click", async () => {
    const idx = Math.max(0, $("recent-select").selectedIndex);
    const res = await api().apply_recent_session(idx);
    if (!res.ok) {
      showToast(res.error || "Không thể nạp lại phiên.", "error");
      return;
    }
    applyExcelResult(res);
    state.expectedResumeGroup = res.expected_group || "";
    const hint = $("recent-hint");
    if (state.confirmedGroupName && state.confirmedGroupName === state.expectedResumeGroup) {
      hint.textContent = `Đã khớp đúng nhóm '${state.expectedResumeGroup}' — tiến độ cũ đã sẵn sàng!`;
      hint.className = "hint-text ok";
    } else if (state.expectedResumeGroup) {
      hint.textContent = `Hãy mở Chrome vào nhóm '${state.expectedResumeGroup}' rồi bấm Xác nhận nhóm.`;
      hint.className = "hint-text warn";
    }
    showToast("Đã nạp lại file Excel và thông số phiên gần nhất.", "success");
  });
  $("btn-open-recent-results").addEventListener("click", async () => {
    const idx = Math.max(0, $("recent-select").selectedIndex);
    const res = await api().open_recent_results(idx);
    if (!res.ok) showToast(res.error || "Chưa có file kết quả.", "warning");
  });

  $("btn-open-browser").addEventListener("click", () => safeCall("open_browser"));
  $("btn-check-login").addEventListener("click", () => safeCall("check_login"));
  $("btn-browse-excel").addEventListener("click", async () => {
    const res = await safeCall("browse_excel");
    if (!res || res.cancelled) return;
    state.expectedResumeGroup = "";
    applyExcelResult(res);
  });
  $("sel-sheet").addEventListener("change", async () => {
    const res = await safeCall("select_sheet", $("sel-sheet").value);
    if (res) applyExcelResult(res);
  });
  $("sel-phone-col").addEventListener("change", async () => {
    const colIdx = parseInt($("sel-phone-col").value, 10);
    const startRow = parseInt($("inp-start-row").value, 10);
    const res = await safeCall("prepare_job", colIdx, startRow);
    if (res) applyExcelResult(res);
  });
  $("btn-apply-row").addEventListener("click", async () => {
    const colIdx = parseInt($("sel-phone-col").value, 10);
    const startRow = parseInt($("inp-start-row").value, 10);
    const res = await safeCall("prepare_job", colIdx, startRow);
    if (res) applyExcelResult(res);
  });
  $("btn-confirm-group").addEventListener("click", () => safeCall("confirm_group"));

  $("btn-start").addEventListener("click", () => safeCall("start_job"));
  $("btn-pause").addEventListener("click", () => safeCall("pause_job"));
  $("btn-resume").addEventListener("click", () => safeCall("resume_job"));
  $("btn-stop").addEventListener("click", () => safeCall("stop_job"));
  $("banner-action").addEventListener("click", () => {
    if (state.bannerActionMode === "retry") safeCall("retry_throttle");
  });

  $("btn-open-results").addEventListener("click", async () => {
    const res = await safeCall("open_results");
    if (res && !res.ok) showToast(res.error || "File kết quả chưa được tạo.", "warning");
  });
  $("btn-open-logs").addEventListener("click", () => safeCall("open_logs"));

  // Settings handlers
  document.querySelectorAll(".seg-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      const key = btn.dataset.preset;
      const p = state.presets[key];
      if (!p) return;
      state.preset = key;
      document.querySelectorAll(".seg-btn").forEach((b) => b.classList.toggle("active", b === btn));
      $("cfg-lookup-min").value = p.lookup_delay_sec[0];
      $("cfg-lookup-max").value = p.lookup_delay_sec[1];
      $("cfg-batch-size").value = p.add_batch_size;
      $("cfg-rest-min").value = p.batch_rest_sec[0];
      $("cfg-rest-max").value = p.batch_rest_sec[1];
      $("cfg-daily-cap").value = p.daily_cap_lookups;
      const unlimited = p.daily_cap_lookups <= 0;
      $("cfg-unlimited-cap").checked = unlimited;
      $("cfg-daily-cap").disabled = unlimited;
    });
  });

  $("btn-toggle-adv").addEventListener("click", () => {
    state.advOpen = !state.advOpen;
    $("adv-card").classList.toggle("hidden", !state.advOpen);
    $("toggle-adv-label").textContent = state.advOpen ? "Thu gọn cài đặt nâng cao" : "Mở cài đặt nâng cao";
    $("toggle-adv-icon").classList.toggle("open", state.advOpen);
  });

  $("cfg-unlimited-cap").addEventListener("change", () => {
    const unlimited = $("cfg-unlimited-cap").checked;
    if (unlimited) {
      const cur = parseInt($("cfg-daily-cap").value, 10);
      if (cur > 0) state.lastNonzeroCap = cur;
      $("cfg-daily-cap").value = 0;
      $("cfg-daily-cap").disabled = true;
    } else {
      $("cfg-daily-cap").disabled = false;
      const cur = parseInt($("cfg-daily-cap").value, 10);
      if (!(cur > 0)) $("cfg-daily-cap").value = state.lastNonzeroCap;
    }
  });

  $("btn-reset-defaults").addEventListener("click", async () => {
    const ok = await askConfirm(
      "Khôi phục mặc định?",
      "Đưa toàn bộ thông số trong Cài đặt nâng cao về mặc định (Cân bằng) và lưu lại?"
    );
    if (!ok) return;
    const res = await api().reset_defaults();
    if (res.ok && res.config) {
      fillConfig(res.config);
      showToast("Đã khôi phục thông số mặc định và lưu lại.", "success");
    }
  });

  $("btn-save-settings").addEventListener("click", async () => {
    const payload = collectConfig();
    const res = await api().save_settings(payload);
    if (res.ok) showToast("Đã lưu cài đặt thành công.", "success");
    else showToast(res.error || "Vui lòng kiểm tra lại các ô số.", "error");
  });

  $("btn-check-update-card").addEventListener("click", runCheckUpdate);
  $("btn-install-update-card").addEventListener("click", runStartAutoUpdate);
  $("btn-bar-update-now").addEventListener("click", runStartAutoUpdate);
  $("btn-bar-update-detail").addEventListener("click", () => selectTab("settings"));
  $("btn-bar-update-dismiss").addEventListener("click", () => {
    state.updateDismissed = true;
    $("update-bar").classList.add("hidden");
  });
  $("btn-open-release-page").addEventListener("click", () => safeCall("open_release_page"));

  let bootstrapped = false;
  async function bootstrap() {
    if (bootstrapped || !api()) return;
    bootstrapped = true;
    const init = await safeCall("get_initial_state");
    if (!init) {
      bootstrapped = false;
      return;
    }
    $("sidebar-version").textContent = `Tammi Adder - v${init.version}`;
    $("update-status-text").textContent = `Phiên bản hiện tại: v${init.version} — Tự động kiểm tra bản mới qua GitHub.`;
    state.stateLabels = init.state_labels || {};
    state.presets = init.presets || {};
    state.recentSessions = init.recent_sessions || [];
    fillConfig(init.config);
    renderStatePill(init.worker_state || "IDLE");
    renderLogin(init.logged_in, init.login_message);
    renderRecentCard();
    (init.initial_logs || []).forEach((line) => appendLog(line));
    await safeCall("mark_ready");
  }

  window.addEventListener("pywebviewready", bootstrap);
  if (api()) bootstrap();
})();
