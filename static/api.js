// 크루패스 실시간 서버(Cloudflare Workers) 연결 — 검색·게시·지원 접수에 같이 쓴다.
//   연결 방법 3가지
//     1) 주소 뒤에 ?api=https://crewpass-api.xxx.workers.dev
//     2) 페이지 스크립트에서 window.CREWPASS_API_URL = "https://..."
//     3) 화면의 "실시간 서버 연결" 칸에 입력 (localStorage 에 저장)
//   연결하지 않으면 지금처럼 정적 JSON(data/jobs.json)만으로 동작한다.
(function () {
  "use strict";

  var KEY = "crewpass_api_url";
  var $ = function (id) { return document.getElementById(id); };

  function clean(value) {
    var s = String(value == null ? "" : value).trim();
    if (!s) return "";
    if (!/^https?:\/\//i.test(s)) s = "https://" + s;
    s = s.replace(/\/+$/, "");
    if (!/^https?:\/\/[^\s/]+/i.test(s)) return "";
    return s;
  }

  function fromQuery() {
    try {
      var q = new URLSearchParams(location.search).get("api");
      return clean(q);
    } catch (e) { return ""; }
  }

  function url() {
    var q = fromQuery();
    if (q) {
      try { localStorage.setItem(KEY, q); } catch (e) { /* 저장 불가 */ }
      return q;
    }
    if (window.CREWPASS_API_URL) {
      var w = clean(window.CREWPASS_API_URL);
      if (w) return w;
    }
    try { return clean(localStorage.getItem(KEY) || ""); } catch (e) { return ""; }
  }

  function host() {
    var u = url();
    return u ? u.replace(/^https?:\/\//i, "") : "";
  }

  function setUrl(value) {
    var u = clean(value);
    try {
      if (u) localStorage.setItem(KEY, u);
      else localStorage.removeItem(KEY);
    } catch (e) { /* 저장 불가 */ }
    mountBars();
    return u;
  }

  function clear() { return setUrl(""); }

  function enabled() { return !!url(); }

  function request(path, options) {
    var opts = options || {};
    var base = url();
    if (!base) return Promise.reject(new Error("no_api"));
    var init = {
      method: opts.method || "GET",
      headers: { "Content-Type": "application/json" },
      cache: "no-store",
    };
    if (opts.body !== undefined) init.body = JSON.stringify(opts.body);
    var timeout = opts.timeoutMs || 9000;
    var timer = null;
    if (typeof AbortController !== "undefined") {
      var ctrl = new AbortController();
      init.signal = ctrl.signal;
      timer = setTimeout(function () { ctrl.abort(); }, timeout);
    }
    return fetch(base + path, init)
      .then(function (res) {
        return res.text().then(function (raw) {
          var data = null;
          try { data = raw ? JSON.parse(raw) : null; } catch (e) { data = null; }
          if (!res.ok || (data && data.ok === false)) {
            var err = new Error((data && data.message) || ("http_" + res.status));
            err.status = res.status;
            err.data = data;
            throw err;
          }
          return data;
        });
      })
      .finally(function () { if (timer) clearTimeout(timer); });
  }

  function get(path) { return request(path, { method: "GET" }); }
  function post(path, body) { return request(path, { method: "POST", body: body || {} }); }
  function del(path, body) { return request(path, { method: "DELETE", body: body || {} }); }

  // --------------------------------------------------------------- 연결 칸 UI
  function wantsConnect() {
    try {
      if (new URLSearchParams(location.search).get("connect") === "1") return true;
    } catch (e) { /* URLSearchParams 없음 */ }
    return String(location.hash || "").indexOf("connect") >= 0;
  }

  function renderBar(box) {
    if (!box) return;
    // 연결돼 있으면 상태를, 아니면 ?connect=1 로 들어온 사람에게만 입력 칸을 보여준다.
    if (!enabled() && !wantsConnect()) { box.hidden = true; box.innerHTML = ""; return; }
    box.hidden = false;
    var connected = enabled();
    if (connected) {
      box.innerHTML =
        '<span class="api-dot on"></span><b>실시간 연결됨</b>' +
        '<span class="api-host">' + escapeHtml(host()) + '</span>' +
        '<button type="button" class="btn small ghost" id="apiDisconnect">연결 해제</button>';
    } else {
      box.innerHTML =
        '<span class="api-dot"></span><b>실시간 서버 연결</b>' +
        '<input id="apiUrlInput" type="url" inputmode="url" placeholder="https://crewpass-api.계정.workers.dev" autocomplete="off">' +
        '<button type="button" class="btn small" id="apiConnect">연결</button>' +
        '<span class="api-msg" id="apiMsg">주소를 넣으면 소장 공고가 실제 DB에 저장되고, 근로자가 바로 지원할 수 있어요.</span>';
    }
    var connect = $("apiConnect");
    if (connect) {
      connect.addEventListener("click", function () {
        var input = $("apiUrlInput");
        var msg = $("apiMsg");
        var candidate = clean(input && input.value);
        if (!candidate) { if (msg) msg.textContent = "주소를 확인해 주세요. (https://...workers.dev)"; return; }
        connect.disabled = true;
        if (msg) msg.textContent = "확인 중…";
        var probe = fetch(candidate + "/api/v1/health", { cache: "no-store" })
          .then(function (res) { return res.json(); })
          .then(function (data) {
            if (!data || data.ok !== true) throw new Error("서버 응답이 올바르지 않아요");
            setUrl(candidate);
            if (msg) msg.textContent = "연결됐어요. 새로 불러옵니다…";
            location.reload();
          })
          .catch(function () {
            connect.disabled = false;
            if (msg) msg.textContent = "연결하지 못했어요. 주소와 배포 상태를 확인해 주세요.";
          });
        return probe;
      });
    }
    var off = $("apiDisconnect");
    if (off) {
      off.addEventListener("click", function () {
        clear();
        location.reload();
      });
    }
  }

  function escapeHtml(s) {
    return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  }

  function mountBars() {
    var boxes = document.querySelectorAll("[data-api-bar]");
    for (var i = 0; i < boxes.length; i += 1) renderBar(boxes[i]);
  }

  window.CrewPassAPI = {
    url: url, host: host, setUrl: setUrl, clear: clear, enabled: enabled,
    get: get, post: post, del: del, mountBars: mountBars,
  };

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", mountBars);
  else mountBars();
})();
