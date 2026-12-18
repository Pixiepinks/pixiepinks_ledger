"use strict";
/* One contiguous reading window, plus the latest poll retained for the return trip. */
window.createConversationHistory = ({flags, messages, selected, viewer, api, render, revoked, formatTime}) => {
  const el = name => document.getElementById("history-" + name);
  const dialog = el("dialog"), query = el("query"), type = el("type"), results = el("results");
  const older = el("older"), newer = el("newer"), latest = el("latest"), more = el("more");
  const MAX = 300;
  let total = null;
  let notice = "", modalRequest = null;
  let rows = [], live = [], liveInfo = {}, hasOlder = false, hasNewer = false;
  let pageRequest, searchRequest, timer, resultCursor, failed, incoming = false;
  const nearBottom = () => messages.scrollHeight - messages.scrollTop - messages.clientHeight < 80;
  const base = () => "/crm/whatsapp/api/conversations/" + selected();
  const current = data => {
    if (data.viewer_id !== undefined && data.viewer_id !== viewer) {
      revoked();
      return false;
    }
    return true;
  };
  function controls() {
    const reviewing = hasNewer || !nearBottom() || incoming;
    el("count").textContent = flags.pagination && rows.length
      ? rows.length + (total == null ? " loaded" : " / " + total) : "";
    older.hidden = !flags.pagination || !hasOlder;
    older.disabled = newer.disabled = !!pageRequest;
    older.textContent = failed === "before" ? "Retry older messages" : "Load older messages";
    newer.textContent = failed === "after" ? "Retry newer" : "Newer ↓";
    newer.hidden = !flags.pagination || !hasNewer;
    latest.hidden = !reviewing;
    latest.textContent = incoming ? "New messages ↓" : "Jump to latest ↓";
    el("status").textContent = pageRequest ? "Loading…" :
      notice || (rows.length && !hasOlder && messages.scrollTop < 80 ? "Beginning of conversation" : "");
  }
  function cancelPage() {
    pageRequest?.abort();
    pageRequest = null;
    notice = "";
    failed = null;
  }
  function cancelSearch() {
    clearTimeout(timer);
    searchRequest?.abort();
    searchRequest = null;
  }
  function reset() {
    cancelPage();
    cancelSearch();
    dialog.close();
    results.replaceChildren();
    query.value = type.value = el("date").value = el("feedback").textContent = "";
    resultCursor = null;
    more.hidden = true;
    total = null;
    rows = []; live = []; liveInfo = {};
    hasOlder = hasNewer = incoming = false;
    controls();
  }
  function follow() {
    cancelPage();
    rows = live;
    hasOlder = !!liveInfo.has_older;
    hasNewer = incoming = false;
    render(rows, true);
    messages.scrollTop = messages.scrollHeight;
    controls();
  }
  latest.onclick = follow;

  function poll(fresh, info) {
    const changed = live.length && fresh.at(-1)?.id !== live.at(-1)?.id;
    if (info?.total != null) total = info.total;
    else if (changed && total != null) {
      const overlap = fresh.findIndex(m => m.id === live.at(-1)?.id);
      total = overlap < 0 ? null : total + fresh.length - overlap - 1;
    }
    live = fresh;
    liveInfo = info || {};
    if (rows.length && (pageRequest || hasNewer || !nearBottom() || incoming)) {
      if (changed) incoming = true;
      controls();
      return rows;
    }
    // Keep previously loaded older messages while the live tail advances.
    const overlap = fresh.length ? rows.findIndex(m => m.id === fresh[0].id) : -1;
    if (overlap > 0) {
      const combined = rows.slice(0, overlap).concat(fresh);
      hasOlder = hasOlder || combined.length > MAX;
      rows = combined.slice(-MAX);
    } else {
      rows = fresh;
      hasOlder = !!liveInfo.has_older;
    }
    controls();
    return rows;
  }

  function focusMessage(id) {
    const node = messages.querySelector('[data-message-id="' + id + '"]');
    if (!node) return false;
    messages.querySelectorAll(".reply-target").forEach(item => item.classList.remove("reply-target"));
    node.classList.add("reply-target");
    node.tabIndex = -1;
    node.scrollIntoView({block: "center", behavior: "auto"});
    node.focus({preventScroll: true});
    setTimeout(() => node.classList.remove("reply-target"), 3000);
    return true;
  }
  async function load(mode, value) {
    const paging = mode === "before" || mode === "after";
    if (paging && (pageRequest || !value)) return;
    cancelPage();
    const controller = pageRequest = new AbortController(), cid = selected();
    if (dialog.open) modalRequest = controller;
    controls();
    try {
      const params = new URLSearchParams({[mode]: value});
      if (paging) params.set("limit", "75");
      const data = await api(base() + "?" + params, {signal: controller.signal});
      if (pageRequest !== controller || selected() !== cid || !current(data)) return;
      const info = data.history;
      if (info.date_empty) {
        el("feedback").textContent = "No messages on this Colombo date.";
        return;
      }
      if (paging) {
        const seen = new Set(rows.map(m => m.id));
        const batch = data.messages.filter(m => !seen.has(m.id));
        if (mode === "before") {
          hasOlder = info.has_older;
          hasNewer = hasNewer || rows.length + batch.length > MAX;
          rows = batch.concat(rows).slice(0, MAX);
        } else {
          hasNewer = info.has_newer;
          hasOlder = hasOlder || rows.length + batch.length > MAX;
          rows = rows.concat(batch).slice(-MAX);
        }
        render(rows, true);
      } else {
        rows = data.messages;
        hasOlder = info.has_older;
        hasNewer = info.has_newer;
        dialog.close();
        render(rows, true);
        focusMessage(info.target_id);
      }
    } catch (error) {
      if (pageRequest !== controller || cid !== selected() || error.name === "AbortError") return;
      if (error.status === 403 || (error.status === 404 && !error.message.startsWith("Original message unavailable"))) {
        revoked();
        return;
      }
      if (paging) failed = mode;
      else if (dialog.open) el("feedback").textContent = "Message unavailable. Try again.";
      else notice = "Original message unavailable.";
    } finally {
      if (pageRequest === controller) {
        pageRequest = null;
        controls();
      }
    }
  }
  function jump(id) {
    if (!Number.isSafeInteger(id) || id < 1) return;
    cancelSearch();
    cancelPage();
    if (rows.some(m => m.id === id)) {
      dialog.close();
      focusMessage(id);
      controls();
    } else {
      el("feedback").textContent = "Opening message…";
      load("around_message_id", id);
    }
  }
  older.onclick = () => load("before", rows[0]?.cursor);
  newer.onclick = () => load("after", rows.at(-1)?.cursor);
  let previous = 0;
  messages.addEventListener("scroll", () => {
    const up = messages.scrollTop < previous;
    previous = messages.scrollTop;
    controls();
    if (!flags.pagination || pageRequest || failed || dialog.open) return;
    if (up && messages.scrollTop < 100 && hasOlder) older.click();
    else if (!up && nearBottom() && hasNewer) newer.click();
  }, {passive: true});

  function resultButton(row, needle) {
    const button = document.createElement("button"), meta = document.createElement("small");
    button.type = "button";
    meta.textContent = [formatTime(row.timestamp), row.direction === "inbound" ? "Incoming" : "Outgoing",
                        row.type === "audio" ? "Voice" : row.type].join(" · ");
    button.append(meta);
    const value = row.excerpt, position = needle ? value.toLowerCase().indexOf(needle.toLowerCase()) : -1;
    if (position < 0) button.append(value);
    else {
      const mark = document.createElement("mark");
      mark.textContent = value.slice(position, position + needle.length);
      button.append(value.slice(0, position), mark, value.slice(position + needle.length));
    }
    button.onclick = () => jump(row.id);
    return button;
  }
  async function search(cursor = null) {
    cancelSearch();
    const term = query.value.trim(), cid = selected();
    const feedback = el("feedback");
    if (!term && !type.value) {
      results.replaceChildren();
      feedback.textContent = "Enter a search or choose a media type.";
      more.hidden = true;
      return;
    }
    const controller = searchRequest = new AbortController();
    feedback.textContent = "Searching…";
    more.disabled = true;
    const params = new URLSearchParams({media: type.value});
    if (cursor) params.set("before", cursor);
    try {
      const data = await api(base() + "/history-search?" + params, {
        headers: {"X-History-Query": encodeURIComponent(term)}, signal: controller.signal
      });
      if (controller !== searchRequest || selected() !== cid || !current(data)) return;
      results.replaceChildren(...data.results.map(row => resultButton(row, term)));
      resultCursor = data.before_cursor;
      more.hidden = !resultCursor;
      feedback.textContent = data.results.length ? "Select a message to view it in the chat." : "No matches found.";
      dialog.scrollTop = 0;
    } catch (error) {
      if (controller !== searchRequest || error.name === "AbortError") return;
      if ([403, 404].includes(error.status)) revoked();
      else feedback.textContent = "Search unavailable. Try again.";
    } finally {
      if (searchRequest === controller) {
        more.disabled = false;
        searchRequest = null;
      }
    }
  }
  el("open").onclick = () => {
    dialog.showModal();
    if (!results.children.length) el("feedback").textContent = flags.search ? "Search this conversation." : flags.media ? "Choose a media type." : "Choose a Colombo date.";
    (flags.search ? query : flags.media ? type : el("date")).focus();
  };
  el("close").onclick = () => dialog.close();
  dialog.addEventListener("close", () => {
    cancelSearch();
    if (pageRequest && pageRequest === modalRequest) {
      cancelPage();
      controls();
    }
    modalRequest = null;
  });
  el("form").onsubmit = event => {event.preventDefault(); search();};
  query.oninput = () => {
    cancelSearch();
    more.hidden = true;
    results.replaceChildren();
    timer = setTimeout(search, 300);
  };
  type.onchange = () => search();
  more.onclick = () => search(resultCursor);
  el("calendar").onsubmit = event => {
    event.preventDefault();
    cancelSearch();
    el("feedback").textContent = "Finding date…";
    load("on_date", el("date").value);
  };
  return {poll, jump, reset, controls};
};
