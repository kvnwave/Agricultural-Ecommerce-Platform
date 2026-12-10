// Live chat for one conversation. Plain DOM APIs only: message bodies are
// written with textContent so markup in a message is never parsed.
(function () {
  "use strict";

  var configNode = document.getElementById("chat-config");
  var list = document.getElementById("messages");
  if (!configNode || !list) {
    return;
  }

  var cfg = JSON.parse(configNode.textContent);
  var form = document.getElementById("send");
  var input = document.getElementById("message-body");
  var statusLine = document.getElementById("chat-status");
  var olderButton = document.getElementById("load-older");
  var olderWrap = document.getElementById("load-older-wrap");

  var seen = new Set();
  var lastId = 0;
  var firstId = null;
  var socket = null;
  var attempt = 0;
  var everOpened = false;
  // After a rejected handshake there is nothing to retry, so stop for good.
  var gaveUp = false;

  Array.prototype.forEach.call(
    list.querySelectorAll("li[data-id]"),
    function (item) {
      var id = Number(item.dataset.id);
      seen.add(id);
      if (id > lastId) {
        lastId = id;
      }
      if (firstId === null || id < firstId) {
        firstId = id;
      }
    }
  );

  function setStatus(text) {
    if (statusLine) {
      statusLine.textContent = text;
    }
  }

  // Same bubble as the server-rendered one: own messages sit right in the
  // green tint, the other party's left in white, each with its own time.
  // Same 12-hour time the server renders in each bubble.
  function timeLabel(iso) {
    var date = iso ? new Date(iso) : new Date();
    if (isNaN(date.getTime())) {
      return "";
    }
    var hours = date.getHours() % 12 || 12;
    var minutes = ("0" + date.getMinutes()).slice(-2);
    return hours + ":" + minutes + (date.getHours() < 12 ? " AM" : " PM");
  }

  function messageItem(message) {
    var own = String(message.sender_id) === String(cfg.user_id);
    var item = document.createElement("li");
    item.dataset.id = String(message.id);
    item.dataset.sender = String(message.sender_id);
    item.className =
      "max-w-[85%] rounded-3xl px-4 py-2.5 text-sm text-ink " +
      (own
        ? "ml-auto rounded-br-lg bg-leaf/25"
        : "rounded-bl-lg bg-paper shadow-sm ring-1 ring-black/5");

    var body = document.createElement("p");
    body.className = "whitespace-pre-wrap break-words";
    body.textContent = message.body;

    var meta = document.createElement("p");
    meta.className = "mt-1 text-[10px] text-mute" + (own ? " text-right" : "");
    meta.textContent = timeLabel(message.created_at);

    item.appendChild(body);
    item.appendChild(meta);
    return item;
  }

  function scrollToBottom() {
    list.scrollTop = list.scrollHeight;
  }

  function remember(message) {
    var id = Number(message.id);
    seen.add(id);
    if (id > lastId) {
      lastId = id;
    }
    if (firstId === null || id < firstId) {
      firstId = id;
    }
  }

  function appendMessage(message) {
    if (!message || seen.has(Number(message.id))) {
      return;
    }
    remember(message);
    list.appendChild(messageItem(message));
    scrollToBottom();
  }

  function fillGap() {
    fetch(cfg.history_url + "?after=" + lastId, {
      headers: { "X-Requested-With": "XMLHttpRequest" },
    })
      .then(function (response) {
        return response.ok ? response.json() : null;
      })
      .then(function (data) {
        if (!data || !Array.isArray(data.messages)) {
          return;
        }
        data.messages.forEach(appendMessage);
      })
      .catch(function () {
        setStatus("Could not catch up on missed messages.");
      });
  }

  // The offer panel is rendered by the server, so a decision cannot be
  // reconstructed from the message alone ("leave a review" depends on whether
  // this viewer already reviewed). Fetch the fragment and swap it in.
  function refreshOfferPanel() {
    if (!cfg.offer_panel_url) {
      return;
    }
    fetch(cfg.offer_panel_url, {
      headers: { "X-Requested-With": "XMLHttpRequest" },
    })
      .then(function (response) {
        return response.ok ? response.text() : null;
      })
      .then(function (html) {
        if (!html) {
          return;
        }
        var panel = document.getElementById("offer-panel");
        var holder = document.createElement("template");
        holder.innerHTML = html.trim();
        var fresh = holder.content.firstElementChild;
        if (panel && fresh) {
          panel.replaceWith(fresh);
        }
      })
      .catch(function () {
        // The transcript still shows the decision; a reload fixes the panel.
      });
  }

  function connect() {
    if (gaveUp) {
      return;
    }
    var scheme = location.protocol === "https:" ? "wss" : "ws";
    var url =
      scheme + "://" + location.host + "/ws/chat/" + cfg.conversation_id + "/";
    var opened = false;

    try {
      socket = new WebSocket(url);
    } catch (error) {
      onClose(false);
      return;
    }

    socket.onopen = function () {
      var isReconnect = everOpened;
      opened = true;
      everOpened = true;
      attempt = 0;
      setStatus("");
      if (isReconnect) {
        fillGap();
      }
    };

    socket.onmessage = function (event) {
      var data;
      try {
        data = JSON.parse(event.data);
      } catch (error) {
        return;
      }
      if (data.type === "message") {
        appendMessage(data);
        if (data.kind === "offer") {
          refreshOfferPanel();
        }
      } else if (data.type === "offer") {
        // A new offer carries no message: only the panel changed.
        refreshOfferPanel();
      } else if (data.type === "error") {
        setStatus(
          data.code === "rate_limited" ? "Slow down." : "Message not sent."
        );
      }
    };

    socket.onclose = function () {
      onClose(opened);
    };
  }

  function onClose(opened) {
    if (!everOpened && attempt >= 3) {
      gaveUp = true;
      setStatus("Chat is unavailable.");
      return;
    }
    if (opened) {
      setStatus("Reconnecting...");
    }
    var delay = Math.min(1000 * Math.pow(2, attempt), 15000);
    attempt += 1;
    window.setTimeout(connect, delay);
  }

  if (form && input) {
    form.addEventListener("submit", function (event) {
      event.preventDefault();
      var body = input.value.trim();
      if (!body) {
        return;
      }
      if (!socket || socket.readyState !== WebSocket.OPEN) {
        setStatus("Reconnecting...");
        return;
      }
      socket.send(JSON.stringify({ body: body }));
      input.value = "";
    });
  }

  if (olderButton) {
    olderButton.addEventListener("click", function () {
      if (firstId === null) {
        return;
      }
      var previousHeight = list.scrollHeight;
      var previousTop = list.scrollTop;

      fetch(cfg.history_url + "?before=" + firstId, {
        headers: { "X-Requested-With": "XMLHttpRequest" },
      })
        .then(function (response) {
          return response.ok ? response.json() : null;
        })
        .then(function (data) {
          if (!data || !Array.isArray(data.messages)) {
            return;
          }
          var reference = list.firstElementChild;
          data.messages.forEach(function (message) {
            if (seen.has(Number(message.id))) {
              return;
            }
            remember(message);
            // Ascending order: inserting each before the same node keeps it.
            list.insertBefore(messageItem(message), reference);
          });
          list.scrollTop =
            previousTop + (list.scrollHeight - previousHeight);
          if (!data.has_more && olderWrap) {
            olderWrap.classList.add("hidden");
          }
        })
        .catch(function () {
          setStatus("Could not load older messages.");
        });
    });
  }

  window.addEventListener("pagehide", function () {
    if (socket) {
      socket.close();
    }
  });

  connect();
})();
