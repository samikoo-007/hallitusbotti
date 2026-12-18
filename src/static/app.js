/**
 * Hallitusbotti chat UI — POST /chat SSE stream (fetch + ReadableStream)
 * Ei tallenna viestihistoriaa (stateless).
 */

(function () {
  "use strict";

  const form = document.getElementById("chat-form");
  const input = document.getElementById("chat-input");
  const sendBtn = document.getElementById("send-btn");
  const messagesEl = document.getElementById("chat-messages");
  const statusBanner = document.getElementById("status-banner");
  const statusText = document.getElementById("status-text");

  const defaultStatusText = statusText.textContent.trim();

  let isStreaming = false;

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const message = input.value.trim();
    if (!message || isStreaming) return;

    if (examples) examples.classList.add("hidden");
    appendUserMessage(message);
    input.value = "";
    await streamChat(message);
  });

  // Esimerkkikysymykset: painallus lähettää kysymyksen heti
  const examples = document.getElementById("esimerkit");
  document.querySelectorAll("[data-kysymys]").forEach((button) => {
    button.addEventListener("click", () => {
      if (isStreaming) return;
      input.value = button.dataset.kysymys;
      form.requestSubmit();
    });
  });

  input.addEventListener("keydown", (event) => {
    if (event.key !== "Enter" || event.shiftKey) return;
    event.preventDefault();
    if (!isStreaming && input.value.trim()) {
      form.requestSubmit();
    }
  });

  function setStreaming(active) {
    isStreaming = active;
    input.disabled = active;
    sendBtn.disabled = active;
  }

  function showStatus(text) {
    statusText.textContent = text;
    statusBanner.classList.remove("hidden");
  }

  function hideStatus() {
    statusBanner.classList.add("hidden");
  }

  function appendUserMessage(text) {
    const wrapper = createMessage("user");
    const bubble = document.createElement("div");
    bubble.className = "message-bubble";
    bubble.textContent = text;
    wrapper.appendChild(bubble);
    messagesEl.appendChild(wrapper);
    scrollToBottom();
  }

  function createMessage(role) {
    const wrapper = document.createElement("article");
    wrapper.className = `message message--${role}`;
    return wrapper;
  }

  function createAssistantShell(kind) {
    const wrapper = createMessage(kind === "unknown" ? "unknown" : kind === "error" ? "error" : "assistant");
    const bubble = document.createElement("div");
    bubble.className = "message-bubble";
    const content = document.createElement("div");
    content.className = "message-content";
    bubble.appendChild(content);
    wrapper.appendChild(bubble);

    const actions = document.createElement("div");
    actions.className = "message-actions";
    wrapper.appendChild(actions);

    const sources = document.createElement("div");
    sources.className = "message-sources hidden";
    wrapper.appendChild(sources);

    messagesEl.appendChild(wrapper);
    scrollToBottom();
    return { wrapper, content, actions, bubble, sources };
  }

  function renderSources(container, items) {
    if (!items || items.length === 0) return;
    container.innerHTML = "";
    const label = document.createElement("p");
    label.className = "message-sources__label";
    label.textContent = "Lähteet";
    container.appendChild(label);

    const list = document.createElement("ul");
    list.className = "message-sources__list";
    for (const item of items) {
      const li = document.createElement("li");
      li.className = "message-sources__item";

      const badge = document.createElement("span");
      badge.className =
        item.source_type === "law"
          ? "source-badge source-badge--law"
          : "source-badge source-badge--guide";
      badge.textContent = item.source_type === "law" ? "Laki" : "Suositus";
      li.appendChild(badge);

      const link = document.createElement("a");
      link.href = item.url;
      link.textContent = item.label || item.title;
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      li.appendChild(link);
      list.appendChild(li);
    }
    container.appendChild(list);
    container.classList.remove("hidden");
  }

  function scrollToBottom() {
    messagesEl.scrollTop = messagesEl.scrollHeight;
  }

  function formatContent(text) {
    const escaped = escapeHtml(text);
    const blocks = escaped.split(/\n{2,}/);
    const html = blocks
      .map((block) => {
        const lines = block.split("\n");
        const listItems = lines.filter((line) => /^[-•*]\s+/.test(line));
        if (listItems.length > 0 && listItems.length === lines.filter(Boolean).length) {
          const items = listItems
            .map((line) => `<li>${line.replace(/^[-•*]\s+/, "").trim()}</li>`)
            .join("");
          return `<ul>${items}</ul>`;
        }
        const withBold = block.replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>");
        return `<p>${withBold.replace(/\n/g, "<br>")}</p>`;
      })
      .join("");
    return html;
  }

  function escapeHtml(text) {
    return text
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function addCopyButton(actions, text) {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "btn btn-secondary";
    btn.textContent = "Kopioi teksti";
    btn.addEventListener("click", () => copyText(text, btn));
    actions.appendChild(btn);
  }

  async function copyText(text, button) {
    try {
      await navigator.clipboard.writeText(text);
      const original = button.textContent;
      button.textContent = "Kopioitu";
      setTimeout(() => {
        button.textContent = original;
      }, 2000);
    } catch {
      const textarea = document.createElement("textarea");
      textarea.value = text;
      textarea.style.position = "fixed";
      textarea.style.opacity = "0";
      document.body.appendChild(textarea);
      textarea.select();
      document.execCommand("copy");
      document.body.removeChild(textarea);
      button.textContent = "Kopioitu";
      setTimeout(() => {
        button.textContent = "Kopioi teksti";
      }, 2000);
    }
  }

  /**
   * Palaute (taso 2): lähetetään VAIN käyttäjän vahvistuksesta.
   * Ei tunnistetietoja; palvelin poistaa palautteet 30 vrk kuluttua.
   */
  function addFeedbackButton(actions, data) {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "btn btn-secondary btn-feedback";
    btn.textContent = "Huono vastaus";
    btn.setAttribute("aria-label", "Huono vastaus – lähetä palaute kehittäjälle");
    btn.addEventListener("click", () => openFeedbackPanel(actions, btn, data));
    actions.appendChild(btn);
  }

  function openFeedbackPanel(actions, triggerBtn, data) {
    if (actions.parentElement.querySelector(".feedback-panel")) return;
    triggerBtn.disabled = true;

    const panel = document.createElement("div");
    panel.className = "feedback-panel";

    const note = document.createElement("p");
    note.className = "feedback-panel__note";
    note.textContent =
      "Kysymyksesi ja botin vastaus lähetetään kehittäjälle botin parantamiseksi. " +
      "Tunnistetietoja ei tallenneta, ja palaute poistetaan 30 vuorokauden kuluttua. " +
      "Älä kirjoita kommenttiin henkilötietoja.";
    panel.appendChild(note);

    const label = document.createElement("label");
    label.className = "feedback-panel__label";
    const labelText = document.createElement("span");
    labelText.className = "sr-only";
    labelText.textContent = "Kommentti (valinnainen)";
    const comment = document.createElement("textarea");
    comment.className = "feedback-panel__comment";
    comment.rows = 2;
    comment.maxLength = 500;
    comment.placeholder = "Mikä vastauksessa oli vialla? (valinnainen)";
    label.append(labelText, comment);
    panel.appendChild(label);

    const row = document.createElement("div");
    row.className = "feedback-panel__buttons";
    const send = document.createElement("button");
    send.type = "button";
    send.className = "btn btn-secondary";
    send.textContent = "Lähetä palaute";
    const cancel = document.createElement("button");
    cancel.type = "button";
    cancel.className = "btn btn-secondary";
    cancel.textContent = "Peruuta";
    row.append(send, cancel);
    panel.appendChild(row);

    cancel.addEventListener("click", () => {
      panel.remove();
      triggerBtn.disabled = false;
    });

    send.addEventListener("click", async () => {
      send.disabled = true;
      cancel.disabled = true;
      try {
        const response = await fetch("/feedback", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            rating: "down",
            question: data.question.slice(0, 2000),
            answer: data.answer.slice(0, 8000),
            sources: (data.sources || []).slice(0, 10).map((s) => String(s).slice(0, 300)),
            comment: comment.value.trim().slice(0, 500),
          }),
        });
        if (!response.ok) throw new Error(`HTTP ${response.status}`);
        panel.textContent = "";
        const thanks = document.createElement("p");
        thanks.className = "feedback-panel__note";
        thanks.textContent = "Palaute lähetetty. Kiitos.";
        panel.appendChild(thanks);
        triggerBtn.remove();
      } catch {
        note.textContent = "Palautteen lähetys epäonnistui. Yritä myöhemmin uudelleen.";
        send.disabled = false;
        cancel.disabled = false;
      }
    });

    actions.after(panel);
    comment.focus();
  }

  async function streamChat(message) {
    setStreaming(true);
    showStatus(defaultStatusText);

    let assistant = null;
    let fullText = "";
    let pendingSources = null;

    try {
      const response = await fetch("/chat", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ message }),
      });

      if (!response.ok) {
        throw new Error(`HTTP ${response.status}`);
      }

      const reader = response.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";

      while (true) {
        const { done, value } = await reader.read();
        if (done) break;

        buffer += decoder.decode(value, { stream: true });
        const parts = buffer.split("\n\n");
        buffer = parts.pop() || "";

        for (const part of parts) {
          const line = part.trim();
          if (!line.startsWith("data: ")) continue;

          let event;
          try {
            event = JSON.parse(line.slice(6));
          } catch {
            continue;
          }

          switch (event.type) {
            case "status":
              showStatus(event.content || defaultStatusText);
              break;

            case "sources":
              pendingSources = event.items || [];
              break;

            case "token":
              hideStatus();
              if (!assistant) {
                assistant = createAssistantShell("assistant");
              }
              fullText += event.content || "";
              assistant.content.innerHTML = formatContent(fullText);
              scrollToBottom();
              break;

            case "unknown":
              hideStatus();
              assistant = createAssistantShell("unknown");
              fullText = event.content || "En löytänyt oppaista vastausta tähän kysymykseen.";
              assistant.content.innerHTML = formatContent(fullText);
              addCopyButton(assistant.actions, fullText);
              addFeedbackButton(assistant.actions, { question: message, answer: fullText, sources: [] });
              scrollToBottom();
              break;

            case "error":
              hideStatus();
              assistant = createAssistantShell("error");
              fullText = event.content || "Virhe.";
              assistant.content.innerHTML = formatContent(fullText);
              scrollToBottom();
              break;

            case "done":
              hideStatus();
              if (assistant && fullText && !assistant.actions.querySelector("button")) {
                addCopyButton(assistant.actions, fullText);
                addFeedbackButton(assistant.actions, {
                  question: message,
                  answer: fullText,
                  sources: (pendingSources || []).map((item) => item.label || item.title || ""),
                });
              }
              if (assistant && pendingSources && pendingSources.length > 0) {
                renderSources(assistant.sources, pendingSources);
                pendingSources = null;
                scrollToBottom();
              }
              break;
          }
        }
      }
    } catch {
      hideStatus();
      const err = createAssistantShell("error");
      fullText = "Yhteys epäonnistui. Yritä hetken päästä uudelleen.";
      err.content.innerHTML = formatContent(fullText);
    } finally {
      hideStatus();
      setStreaming(false);
      input.focus();
    }
  }
  // Etusivun aineistoruutu: mitä oppaita botin indeksissä on (sisäisistä vain lukumäärä).
  const oppaatEl = document.getElementById("aineisto-oppaat");
  if (oppaatEl) {
    fetch("/aineisto")
      .then((r) => (r.ok ? r.json() : null))
      .then((d) => {
        if (d) oppaatEl.textContent = aineistoTeksti(d);
      })
      .catch(() => {});
  }

  function aineistoTeksti(d) {
    const oppaat = Array.isArray(d.oppaat) ? d.oppaat : [];
    const sisaisia = Number(d.sisaisia) || 0;
    const osat = [];
    if (oppaat.length) {
      osat.push(oppaat[0] + (oppaat.length > 1 ? ` ja ${oppaat.length - 1} muuta` : ""));
    }
    if (sisaisia) {
      osat.push(`${sisaisia} ${sisaisia === 1 ? "oma aineisto" : "omaa aineistoa"}`);
    }
    return osat.length ? osat.join(", ") : "Ei oppaita, vain laki";
  }
})();
